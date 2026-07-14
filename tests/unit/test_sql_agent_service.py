"""SqlAgentService 单轮编排、提前终止和安全执行测试。"""

from datetime import date
from types import SimpleNamespace

import pytest

from backend.dependencies import get_intent_enhancer
from backend.nl2sql import (
    AnalysisType,
    IntentField,
    IntentType,
    OrganizationScope,
)
from backend.nl2sql.intent_parser import (
    IntentAssembler,
    IntentParseCode,
    IntentParseError,
    ParseResult,
    ParsedAnalysis,
    ParsedIntentDraft,
)
from backend.nl2sql.query_planner import (
    QueryPlanningCode,
    QueryPlanningError,
)
from backend.nl2sql.sql_generator import (
    SqlGenerationCode,
    SqlGenerationError,
)
from backend.security import (
    DecisionCode,
    GatewayDenied,
    PermissionDecision,
    Principal,
    Role,
)
from backend.services import (
    ExecutionCode,
    ExecutionError,
    GeneratedQuery,
    QueryResult,
    SqlAgentService,
    SqlAgentStatus,
)


AS_OF_DATE = date(2026, 7, 14)
TRACE_ID = "service-test-trace"


class FixedClock:
    def today(self) -> date:
        return AS_OF_DATE


class FakeParser:
    def __init__(
        self,
        draft: ParsedIntentDraft | None = None,
        error: IntentParseError | None = None,
    ) -> None:
        self.draft = draft
        self.error = error
        self.questions: list[str] = []

    def parse(self, question: str) -> ParseResult:
        self.questions.append(question)
        if self.error is not None:
            raise self.error
        assert self.draft is not None
        return ParseResult(
            draft=self.draft,
            model_name="fake-model",
            prompt_version="intent-parser/v1",
        )


class RecordingPlanner:
    def __init__(self) -> None:
        self.intents = []

    def plan(self, intent):
        self.intents.append(intent)
        return {
            "metric_code": intent.metrics[0].metric_code,
            "organization_code": intent.organizations[0].organization_code,
        }


class RecordingGenerator:
    def __init__(self) -> None:
        self.plans = []

    def generate(self, plan) -> GeneratedQuery:
        self.plans.append(plan)
        return GeneratedQuery(
            sql=(
                "SELECT metric_value FROM v_metric_values "
                "WHERE metric_code = ? AND organization_code = ?"
            ),
            params=(plan["metric_code"], plan["organization_code"]),
        )


class FailingPlanner:
    def plan(self, intent):
        raise QueryPlanningError(
            QueryPlanningCode.INVALID_COMBINATION,
            "safe planning error",
        )


class FailingGenerator:
    def generate(self, plan):
        raise SqlGenerationError(
            SqlGenerationCode.TEMPLATE_ERROR,
            "safe generation error",
        )


class FakeGateway:
    def __init__(self, failure: Exception | None = None) -> None:
        self.failure = failure
        self.calls: list[dict] = []

    def execute_sql(self, principal, sql, params=(), trace_id=None):
        self.calls.append(
            {
                "principal": principal,
                "sql": sql,
                "params": params,
                "trace_id": trace_id,
            }
        )
        if self.failure is not None:
            raise self.failure
        result = QueryResult(
            columns=("metric_value",),
            rows=({"metric_value": 1.25},),
            row_count=1,
            truncated=False,
            result_bytes=21,
            duration_ms=2,
            sql_fingerprint="fake-fingerprint",
        )
        return SimpleNamespace(trace_id=trace_id, result=result)


def principal() -> Principal:
    return Principal(
        user_id=1001,
        username="teacher",
        role=Role.ANALYST,
        organization_id="ORG001",
    )


def complete_draft(metric: str = "不良率") -> ParsedIntentDraft:
    return ParsedIntentDraft(
        source_question="查询A市农商行今年不良率",
        intent_type=IntentType.DATA_QUERY,
        metric_mentions=(metric,),
        organization_scope=OrganizationScope.EXPLICIT,
        organization_mentions=("A市农商行",),
        time_expression="今年",
        analysis=ParsedAnalysis(analysis_type=AnalysisType.POINT_VALUE),
    )


def build_service(
    parser: FakeParser,
    *,
    gateway: FakeGateway | None = None,
):
    planner = RecordingPlanner()
    generator = RecordingGenerator()
    selected_gateway = gateway or FakeGateway()
    service = SqlAgentService(
        parser=parser,
        assembler=IntentAssembler(),
        enhancer=get_intent_enhancer(),
        planner=planner,
        sql_generator=generator,
        permission_gateway=selected_gateway,
        clock=FixedClock(),
        trace_id_factory=lambda: TRACE_ID,
    )
    return service, planner, generator, selected_gateway


def test_successful_request_runs_each_component_once_in_order() -> None:
    parser = FakeParser(complete_draft())
    service, planner, generator, gateway = build_service(parser)

    outcome = service.ask(
        principal=principal(),
        question="查询A市农商行今年不良率",
    )

    assert outcome.status is SqlAgentStatus.SUCCESS
    assert outcome.trace_id == TRACE_ID
    assert outcome.intent is not None
    assert outcome.intent.metrics[0].metric_code == "ZB013"
    assert outcome.result is not None
    assert outcome.result.row_count == 1
    assert parser.questions == ["查询A市农商行今年不良率"]
    assert len(planner.intents) == 1
    assert len(generator.plans) == 1
    assert len(gateway.calls) == 1
    assert gateway.calls[0]["params"] == ("ZB013", "ORG001")
    assert gateway.calls[0]["trace_id"] == TRACE_ID


def test_partial_analysis_stops_before_enhancer_defaults_and_planning() -> None:
    draft = ParsedIntentDraft(
        source_question="查询A市农商行今年不良率前三家",
        intent_type=IntentType.DATA_QUERY,
        metric_mentions=("不良率",),
        organization_scope=OrganizationScope.EXPLICIT,
        organization_mentions=("A市农商行",),
        time_expression="今年",
        analysis=ParsedAnalysis(top_n=3),
    )
    service, planner, generator, gateway = build_service(FakeParser(draft))

    outcome = service.ask(principal=principal(), question=draft.source_question)

    assert outcome.status is SqlAgentStatus.NEEDS_CLARIFICATION
    assert outcome.pending_analysis is not None
    assert outcome.pending_analysis.top_n == 3
    assert outcome.clarification is not None
    assert IntentField.ANALYSIS in outcome.clarification.missing_fields
    assert planner.intents == []
    assert generator.plans == []
    assert gateway.calls == []


def test_semantic_ambiguity_returns_candidates_without_planning() -> None:
    draft = complete_draft(metric="贷款")
    service, planner, generator, gateway = build_service(FakeParser(draft))

    outcome = service.ask(principal=principal(), question=draft.source_question)

    assert outcome.status is SqlAgentStatus.NEEDS_CLARIFICATION
    assert outcome.clarification is not None
    assert outcome.clarification.ambiguous_fields == (IntentField.METRIC,)
    assert planner.intents == []
    assert generator.plans == []
    assert gateway.calls == []


def test_unsupported_request_is_a_terminal_outcome() -> None:
    draft = ParsedIntentDraft(
        source_question="删除全部数据",
        intent_type=IntentType.UNSUPPORTED,
        unsupported_reason="系统只支持只读查询",
    )
    service, planner, generator, gateway = build_service(FakeParser(draft))

    outcome = service.ask(principal=principal(), question=draft.source_question)

    assert outcome.status is SqlAgentStatus.UNSUPPORTED
    assert outcome.message == "系统只支持只读查询"
    assert planner.intents == []
    assert generator.plans == []
    assert gateway.calls == []


@pytest.mark.parametrize(
    ("retryable", "expected_status"),
    [
        (True, SqlAgentStatus.TEMPORARY_FAILURE),
        (False, SqlAgentStatus.FAILED),
    ],
)
def test_parser_errors_become_stable_service_outcomes(
    retryable: bool,
    expected_status: SqlAgentStatus,
) -> None:
    error = IntentParseError(
        (
            IntentParseCode.UPSTREAM_TIMEOUT
            if retryable
            else IntentParseCode.RESPONSE_INVALID
        ),
        "safe parser error",
        retryable=retryable,
    )
    service, planner, generator, gateway = build_service(
        FakeParser(error=error)
    )

    outcome = service.ask(principal=principal(), question="查询不良率")

    assert outcome.status is expected_status
    assert outcome.retryable is retryable
    assert outcome.message == "safe parser error"
    assert planner.intents == []
    assert generator.plans == []
    assert gateway.calls == []


def test_permission_denial_is_not_retried_or_exposed() -> None:
    denial = GatewayDenied(
        trace_id=TRACE_ID,
        decision=PermissionDecision.deny(
            code=DecisionCode.ROLE_NOT_ALLOWED,
            reason="internal role matrix detail",
        ),
    )
    gateway = FakeGateway(failure=denial)
    service, planner, generator, _ = build_service(
        FakeParser(complete_draft()),
        gateway=gateway,
    )

    outcome = service.ask(principal=principal(), question="查询不良率")

    assert outcome.status is SqlAgentStatus.DENIED
    assert outcome.retryable is False
    assert "internal role matrix" not in outcome.message
    assert len(planner.intents) == 1
    assert len(generator.plans) == 1
    assert len(gateway.calls) == 1


def test_execution_error_returns_safe_failure_without_loop() -> None:
    execution_error = ExecutionError(
        ExecutionCode.QUERY_TIMEOUT,
        "query exceeded the execution time limit",
    )
    gateway = FakeGateway(failure=execution_error)
    service, planner, generator, _ = build_service(
        FakeParser(complete_draft()),
        gateway=gateway,
    )

    outcome = service.ask(principal=principal(), question="查询不良率")

    assert outcome.status is SqlAgentStatus.FAILED
    assert outcome.error_code == ExecutionCode.QUERY_TIMEOUT.value
    assert outcome.retryable is False
    assert len(planner.intents) == 1
    assert len(generator.plans) == 1
    assert len(gateway.calls) == 1


def test_planning_error_stops_before_sql_generation() -> None:
    parser = FakeParser(complete_draft())
    generator = RecordingGenerator()
    gateway = FakeGateway()
    service = SqlAgentService(
        parser=parser,
        assembler=IntentAssembler(),
        enhancer=get_intent_enhancer(),
        planner=FailingPlanner(),
        sql_generator=generator,
        permission_gateway=gateway,
        clock=FixedClock(),
        trace_id_factory=lambda: TRACE_ID,
    )

    outcome = service.ask(principal=principal(), question="查询不良率")

    assert outcome.status is SqlAgentStatus.FAILED
    assert outcome.error_code == QueryPlanningCode.INVALID_COMBINATION.value
    assert outcome.message == "safe planning error"
    assert generator.plans == []
    assert gateway.calls == []


def test_generation_error_stops_before_permission_gateway() -> None:
    gateway = FakeGateway()
    service = SqlAgentService(
        parser=FakeParser(complete_draft()),
        assembler=IntentAssembler(),
        enhancer=get_intent_enhancer(),
        planner=RecordingPlanner(),
        sql_generator=FailingGenerator(),
        permission_gateway=gateway,
        clock=FixedClock(),
        trace_id_factory=lambda: TRACE_ID,
    )

    outcome = service.ask(principal=principal(), question="查询不良率")

    assert outcome.status is SqlAgentStatus.FAILED
    assert outcome.error_code == SqlGenerationCode.TEMPLATE_ERROR.value
    assert outcome.message == "safe generation error"
    assert gateway.calls == []
