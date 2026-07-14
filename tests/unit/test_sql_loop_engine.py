"""SQL Loop 顺序引擎、确定性计算、重试和终止状态测试。"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from backend.nl2sql import (
    AnalysisSpec,
    AnalysisType,
    IntentType,
    MetricRef,
    QueryIntent,
    ResolutionType,
    TimeGranularity,
    TimeMode,
    TimeSpec,
)
from backend.nl2sql.loop import (
    BusinessOperation,
    ExecutionPlan,
    ExpectedAnswerType,
    LoopFailureKind,
    LoopGoal,
    LoopPlanValidator,
    LoopPolicy,
    LoopStatus,
    LoopStep,
    LoopStepExecutor,
    OutputCardinality,
    PlannerKind,
    PlanProvenance,
    ResultStore,
    SqlAgentLoop,
    SqlQueryStepRunner,
    StepExecutionCode,
    StepExecutionError,
    StepExecutionOutput,
    StepInputBinding,
    StepOutputField,
    StepOutputSpec,
    StepResultGuard,
    StepStatus,
    ValueType,
)
from backend.nl2sql.models import FilterOperator, RankingDirection
from backend.nl2sql.sql_generator import GeneratedQuery
from backend.security import Principal, Role
from backend.services import QueryResult


PRINCIPAL = Principal(1001, "loop-analyst", Role.ANALYST, "ORG001")


def ready_intent() -> QueryIntent:
    return QueryIntent(
        source_question="查询全省2026年4月末不良率",
        intent_type=IntentType.DATA_QUERY,
        metrics=(
            MetricRef(
                raw_text="不良率",
                metric_code="ZB013",
                metric_name="不良贷款率",
                resolution=ResolutionType.SYNONYM,
            ),
        ),
        organization_scope="all",
        time=TimeSpec(
            raw_text="2026年4月末",
            resolution=ResolutionType.NORMALIZED,
            mode=TimeMode.RANGE,
            start_date=date(2026, 4, 1),
            end_date=date(2026, 4, 30),
            granularity=TimeGranularity.MONTH,
            as_of_date=date(2026, 7, 14),
        ),
        analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
    )


def scalar_output(name: str, value_type: ValueType, unit: str | None = None):
    return StepOutputSpec(
        cardinality=OutputCardinality.SCALAR,
        fields=(StepOutputField(name=name, value_type=value_type, unit=unit),),
    )


def rows_output() -> StepOutputSpec:
    return StepOutputSpec(
        cardinality=OutputCardinality.ROWS,
        fields=(
            StepOutputField(name="data_date", value_type=ValueType.DATE),
            StepOutputField(name="organization_code", value_type=ValueType.TEXT),
            StepOutputField(
                name="metric_value",
                value_type=ValueType.DECIMAL,
                unit="%",
            ),
        ),
    )


def average_count_plan() -> ExecutionPlan:
    query = LoopStep(
        step_id="query_rates",
        operation=BusinessOperation.QUERY,
        description="查询同日全部机构不良率",
        query_intent=ready_intent(),
        output=rows_output(),
        result_guard=StepResultGuard(
            expected_row_count=3,
            require_single_data_date=True,
        ),
    )
    average = LoopStep(
        step_id="average_rate",
        operation=BusinessOperation.AVERAGE,
        description="计算平均不良率",
        depends_on=(query.step_id,),
        input_bindings=(
            StepInputBinding(
                source_step_id=query.step_id,
                source_field="metric_value",
                target_name="values",
            ),
        ),
        output=scalar_output("average_value", ValueType.DECIMAL, "%"),
    )
    filtered = LoopStep(
        step_id="filter_below_average",
        operation=BusinessOperation.FILTER_BY_THRESHOLD,
        description="筛选低于平均值的机构",
        depends_on=(query.step_id, average.step_id),
        input_bindings=(
            StepInputBinding(source_step_id=query.step_id, target_name="rows"),
            StepInputBinding(
                source_step_id=average.step_id,
                source_field="average_value",
                target_name="threshold",
            ),
        ),
        output=rows_output(),
        operation_field="metric_value",
        filter_operator=FilterOperator.LT,
    )
    count = LoopStep(
        step_id="count_banks",
        operation=BusinessOperation.COUNT,
        description="统计机构数量",
        depends_on=(filtered.step_id,),
        input_bindings=(
            StepInputBinding(
                source_step_id=filtered.step_id,
                target_name="rows",
            ),
        ),
        output=scalar_output("count", ValueType.INTEGER, "家"),
    )
    answer = LoopStep(
        step_id="answer",
        operation=BusinessOperation.ANSWER,
        description="生成最终答案",
        depends_on=(count.step_id,),
        input_bindings=(
            StepInputBinding(
                source_step_id=count.step_id,
                source_field="count",
                target_name="evidence",
            ),
        ),
        output=scalar_output("answer", ValueType.TEXT),
    )
    return ExecutionPlan(
        catalog_version="bank_metrics_v1",
        goal=LoopGoal(
            source_question="不良率低于全省均值的有几家？",
            expected_answer_type=ExpectedAnswerType.SCALAR,
        ),
        provenance=PlanProvenance(planner_kind=PlannerKind.DETERMINISTIC),
        steps=(query, average, filtered, count, answer),
        final_step_id=answer.step_id,
    )


class FakeQueryRunner:
    def __init__(self, *responses) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[Principal, str, str]] = []

    def execute(self, *, principal, step, trace_id):
        self.calls.append((principal, step.step_id, trace_id))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def query_output(*, truncated: bool = False) -> StepExecutionOutput:
    return StepExecutionOutput(
        payload=(
            {
                "data_date": "2026-04-30",
                "organization_code": "ORG001",
                "metric_value": 0.5,
            },
            {
                "data_date": "2026-04-30",
                "organization_code": "ORG002",
                "metric_value": 1.0,
            },
            {
                "data_date": "2026-04-30",
                "organization_code": "ORG003",
                "metric_value": 1.5,
            },
        ),
        truncated=truncated,
    )


def build_loop(runner: FakeQueryRunner, policy: LoopPolicy | None = None):
    policy = policy or LoopPolicy()
    return SqlAgentLoop(
        validator=LoopPlanValidator(
            policy=policy,
            active_catalog_version="bank_metrics_v1",
        ),
        step_executor=LoopStepExecutor(query_runner=runner),
        policy=policy,
        trace_id_factory=lambda: "loop-trace-1",
    )


def test_loop_executes_query_average_filter_count_and_answer() -> None:
    runner = FakeQueryRunner(query_output())

    result = build_loop(runner).run(
        principal=PRINCIPAL,
        plan=average_count_plan(),
    )

    assert result.status is LoopStatus.COMPLETED
    assert result.final_result is not None
    assert "evidence=1家" in result.final_result.scalar["answer"]
    assert result.state.sql_attempts == 1
    assert result.state.database_retries == 0
    assert all(step.status is StepStatus.SUCCEEDED for step in result.state.steps)
    assert runner.calls == [
        (PRINCIPAL, "query_rates", "loop-trace-1:query_rates")
    ]


def test_loop_retries_one_temporary_database_failure() -> None:
    temporary = StepExecutionError(
        StepExecutionCode.QUERY_TIMEOUT,
        "query timed out",
        failure_kind=LoopFailureKind.TEMPORARY_DATABASE,
        retryable=True,
    )
    runner = FakeQueryRunner(temporary, query_output())

    result = build_loop(runner).run(
        principal=PRINCIPAL,
        plan=average_count_plan(),
    )

    assert result.status is LoopStatus.COMPLETED
    assert result.state.sql_attempts == 2
    assert result.state.database_retries == 1
    assert result.state.steps[0].attempts == 2


def test_loop_permission_denial_stops_without_retry_or_partial_answer() -> None:
    denied = StepExecutionError(
        StepExecutionCode.PERMISSION_DENIED,
        "permission denied",
        failure_kind=LoopFailureKind.PERMISSION_DENIED,
    )
    runner = FakeQueryRunner(denied)

    result = build_loop(runner).run(
        principal=PRINCIPAL,
        plan=average_count_plan(),
    )

    assert result.status is LoopStatus.DENIED
    assert result.final_result is None
    assert result.error_code == "PERMISSION_DENIED"
    assert result.state.sql_attempts == 1
    assert result.state.database_retries == 0
    assert result.state.steps[0].status is StepStatus.FAILED
    assert len(runner.calls) == 1


def test_loop_rejects_truncated_intermediate_business_result() -> None:
    runner = FakeQueryRunner(query_output(truncated=True))

    result = build_loop(runner).run(
        principal=PRINCIPAL,
        plan=average_count_plan(),
    )

    assert result.status is LoopStatus.FAILED
    assert result.error_code == "TRUNCATED_RESULT"
    assert result.final_result is None


def test_sql_query_step_runner_reuses_planner_generator_and_gateway() -> None:
    calls: list[tuple] = []

    class Planner:
        def plan(self, intent):
            calls.append(("plan", intent))
            return "logical-plan"

    class Generator:
        def generate(self, logical_plan):
            calls.append(("generate", logical_plan))
            return GeneratedQuery("SELECT metric_value FROM v_metric_values LIMIT 1")

    class Gateway:
        def execute_sql(self, principal, sql, params=(), trace_id=None):
            calls.append(("execute", principal, sql, params, trace_id))
            return SimpleNamespace(
                result=QueryResult(
                    columns=("metric_value",),
                    rows=({"metric_value": 0.92},),
                    row_count=1,
                    truncated=False,
                    result_bytes=22,
                    duration_ms=2,
                    sql_fingerprint="fingerprint",
                )
            )

    query = LoopStep(
        step_id="query_value",
        operation=BusinessOperation.QUERY,
        description="查询指标值",
        query_intent=ready_intent(),
        output=scalar_output("metric_value", ValueType.DECIMAL, "%"),
    )

    output = SqlQueryStepRunner(
        planner=Planner(),
        sql_generator=Generator(),
        permission_gateway=Gateway(),
    ).execute(
        principal=PRINCIPAL,
        step=query,
        trace_id="loop:query_value",
    )

    assert output.payload == ({"metric_value": 0.92},)
    assert output.result_bytes == 22
    assert calls[0] == ("plan", query.query_intent)
    assert calls[1] == ("generate", "logical-plan")
    assert calls[2][-1] == "loop:query_value"


def test_local_rank_uses_business_rank_semantics_for_ties() -> None:
    query = LoopStep(
        step_id="query_rates",
        operation=BusinessOperation.QUERY,
        description="查询机构不良率",
        query_intent=ready_intent(),
        output=rows_output(),
    )
    ranked = LoopStep(
        step_id="rank_rates",
        operation=BusinessOperation.RANK,
        description="对不良率进行升序排名",
        depends_on=(query.step_id,),
        input_bindings=(
            StepInputBinding(source_step_id=query.step_id, target_name="rows"),
        ),
        output=StepOutputSpec(
            cardinality=OutputCardinality.ROWS,
            fields=(
                *query.output.fields,
                StepOutputField(name="rank", value_type=ValueType.INTEGER),
            ),
        ),
        operation_field="metric_value",
        ranking_direction=RankingDirection.LOWEST,
    )
    answer = LoopStep(
        step_id="answer",
        operation=BusinessOperation.ANSWER,
        description="生成答案",
        depends_on=(ranked.step_id,),
        input_bindings=(
            StepInputBinding(source_step_id=ranked.step_id, target_name="evidence"),
        ),
        output=scalar_output("answer", ValueType.TEXT),
    )
    candidate = ExecutionPlan(
        catalog_version="bank_metrics_v1",
        goal=LoopGoal(
            source_question="对机构不良率排名",
            expected_answer_type=ExpectedAnswerType.RANKING,
        ),
        provenance=PlanProvenance(planner_kind=PlannerKind.DETERMINISTIC),
        steps=(query, ranked, answer),
        final_step_id=answer.step_id,
    )
    LoopPlanValidator().validate(candidate)
    store = ResultStore(
        trace_id="loop-rank",
        owner_user_id=PRINCIPAL.user_id,
        plan=candidate,
        policy=LoopPolicy(),
    )
    store.put(
        step=query,
        payload=(
            {"data_date": "2026-04-30", "organization_code": "ORG001", "metric_value": 1.0},
            {"data_date": "2026-04-30", "organization_code": "ORG002", "metric_value": 1.0},
            {"data_date": "2026-04-30", "organization_code": "ORG003", "metric_value": 1.5},
        ),
    )

    output = LoopStepExecutor(query_runner=FakeQueryRunner()).execute(
        principal=PRINCIPAL,
        goal=candidate.goal,
        step=ranked,
        store=store,
        trace_id="loop-rank:rank_rates",
    )

    assert [row["rank"] for row in output.payload] == [1, 1, 3]


def test_local_ratio_is_deterministic_and_rejects_zero_denominator() -> None:
    query = LoopStep(
        step_id="query_values",
        operation=BusinessOperation.QUERY,
        description="查询占比所需两个指标",
        query_intent=ready_intent(),
        output=StepOutputSpec(
            cardinality=OutputCardinality.SCALAR,
            fields=(
                StepOutputField(
                    name="numerator_value",
                    value_type=ValueType.DECIMAL,
                    unit="万元",
                ),
                StepOutputField(
                    name="denominator_value",
                    value_type=ValueType.DECIMAL,
                    unit="万元",
                ),
            ),
        ),
    )
    ratio = LoopStep(
        step_id="calculate_ratio",
        operation=BusinessOperation.RATIO,
        description="计算指标占比",
        depends_on=(query.step_id,),
        input_bindings=(
            StepInputBinding(
                source_step_id=query.step_id,
                source_field="numerator_value",
                target_name="numerator",
            ),
            StepInputBinding(
                source_step_id=query.step_id,
                source_field="denominator_value",
                target_name="denominator",
            ),
        ),
        output=scalar_output("ratio_value", ValueType.DECIMAL, "%"),
    )
    answer = LoopStep(
        step_id="answer",
        operation=BusinessOperation.ANSWER,
        description="生成答案",
        depends_on=(ratio.step_id,),
        input_bindings=(
            StepInputBinding(
                source_step_id=ratio.step_id,
                source_field="ratio_value",
                target_name="evidence",
            ),
        ),
        output=scalar_output("answer", ValueType.TEXT),
    )
    candidate = ExecutionPlan(
        catalog_version="bank_metrics_v1",
        goal=LoopGoal(
            source_question="计算指标占比",
            expected_answer_type=ExpectedAnswerType.SCALAR,
        ),
        provenance=PlanProvenance(planner_kind=PlannerKind.DETERMINISTIC),
        steps=(query, ratio, answer),
        final_step_id=answer.step_id,
    )
    LoopPlanValidator().validate(candidate)

    def execute_ratio(denominator: int):
        store = ResultStore(
            trace_id=f"loop-ratio-{denominator}",
            owner_user_id=PRINCIPAL.user_id,
            plan=candidate,
            policy=LoopPolicy(),
        )
        store.put(
            step=query,
            payload={
                "numerator_value": 25,
                "denominator_value": denominator,
            },
        )
        return LoopStepExecutor(query_runner=FakeQueryRunner()).execute(
            principal=PRINCIPAL,
            goal=candidate.goal,
            step=ratio,
            store=store,
            trace_id="loop-ratio:calculate_ratio",
        )

    assert execute_ratio(50).payload == {"ratio_value": Decimal("50")}
    with pytest.raises(StepExecutionError) as zero:
        execute_ratio(0)
    assert zero.value.code is StepExecutionCode.DIVISION_BY_ZERO
