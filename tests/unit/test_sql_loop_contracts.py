"""SQL Loop 契约、状态快照和资源策略测试。"""

from datetime import date

import pytest
from pydantic import ValidationError

from backend.nl2sql import (
    AnalysisSpec,
    AnalysisType,
    IntentType,
    MetricRef,
    OrganizationRef,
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
    FailureAction,
    LoopFailureKind,
    LoopGoal,
    LoopPolicy,
    LoopStateSnapshot,
    LoopStatus,
    LoopStep,
    OutputCardinality,
    PlannerKind,
    PlanProvenance,
    StepInputBinding,
    StepOutputField,
    StepOutputSpec,
    StepRuntimeState,
    StepStatus,
    ValueType,
)


AS_OF_DATE = date(2026, 7, 14)


def ready_intent() -> QueryIntent:
    return QueryIntent(
        source_question="查询A市农商行2026年1月底的中间业务收入",
        intent_type=IntentType.DATA_QUERY,
        metrics=(
            MetricRef(
                raw_text="中间业务收入",
                metric_code="ZB007",
                metric_name="中间业务收入",
                resolution=ResolutionType.EXACT,
            ),
        ),
        organizations=(
            OrganizationRef(
                raw_text="A市农商行",
                organization_code="ORG001",
                organization_name="江苏省A市农商行",
                resolution=ResolutionType.SYNONYM,
            ),
        ),
        time=TimeSpec(
            raw_text="2026年1月底",
            resolution=ResolutionType.NORMALIZED,
            mode=TimeMode.RANGE,
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 31),
            granularity=TimeGranularity.MONTH,
            as_of_date=AS_OF_DATE,
        ),
        analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
    )


def scalar_output(name: str, value_type: ValueType, unit: str | None = None):
    return StepOutputSpec(
        cardinality=OutputCardinality.SCALAR,
        fields=(
            StepOutputField(name=name, value_type=value_type, unit=unit),
        ),
    )


def simple_plan() -> ExecutionPlan:
    query = LoopStep(
        step_id="query_income",
        operation=BusinessOperation.QUERY,
        description="查询中间业务收入",
        query_intent=ready_intent(),
        output=scalar_output("metric_value", ValueType.DECIMAL, "万元"),
    )
    answer = LoopStep(
        step_id="answer",
        operation=BusinessOperation.ANSWER,
        description="生成最终回答",
        depends_on=(query.step_id,),
        input_bindings=(
            StepInputBinding(
                source_step_id=query.step_id,
                source_field="metric_value",
                target_name="evidence",
            ),
        ),
        output=scalar_output("answer", ValueType.TEXT),
    )
    return ExecutionPlan(
        catalog_version="bank_metrics_v1",
        goal=LoopGoal(
            source_question="查询A市农商行的中间业务收入",
            expected_answer_type=ExpectedAnswerType.SCALAR,
        ),
        provenance=PlanProvenance(planner_kind=PlannerKind.DETERMINISTIC),
        steps=(query, answer),
        final_step_id=answer.step_id,
    )


def test_model_plan_requires_complete_audit_provenance() -> None:
    with pytest.raises(ValidationError, match="model and prompt"):
        PlanProvenance(
            planner_kind=PlannerKind.MODEL,
            model_name="qwen-plus",
        )

    provenance = PlanProvenance(
        planner_kind=PlannerKind.MODEL,
        model_name="qwen-plus",
        prompt_version="sql-loop-planner/v1",
    )

    assert provenance.prompt_version == "sql-loop-planner/v1"


def test_loop_state_factory_creates_a_clean_planned_snapshot() -> None:
    plan = simple_plan()

    state = LoopStateSnapshot.create(trace_id="trace-loop-1", plan=plan)

    assert state.status is LoopStatus.PLANNED
    assert tuple(item.step_id for item in state.steps) == (
        "query_income",
        "answer",
    )
    assert all(item.status is StepStatus.PENDING for item in state.steps)


def test_completed_loop_requires_every_step_to_have_succeeded() -> None:
    plan = simple_plan()

    with pytest.raises(ValidationError, match="all steps succeeded"):
        LoopStateSnapshot(
            trace_id="trace-loop-2",
            plan=plan,
            status=LoopStatus.COMPLETED,
            steps=(
                StepRuntimeState(
                    step_id="query_income",
                    status=StepStatus.SUCCEEDED,
                    attempts=1,
                ),
                StepRuntimeState(step_id="answer"),
            ),
            sql_attempts=1,
        )


def test_failed_step_requires_stable_error_code() -> None:
    with pytest.raises(ValidationError, match="error_code"):
        StepRuntimeState(
            step_id="query_income",
            status=StepStatus.FAILED,
            attempts=1,
        )


def test_loop_policy_has_bounded_failure_actions() -> None:
    policy = LoopPolicy()

    assert policy.action_for(LoopFailureKind.PERMISSION_DENIED) is FailureAction.STOP
    assert policy.action_for(LoopFailureKind.SQL_POLICY_DENIED) is FailureAction.STOP
    assert policy.action_for(LoopFailureKind.BUSINESS_AMBIGUITY) is FailureAction.CLARIFY
    assert policy.action_for(LoopFailureKind.MODEL_SCHEMA_INVALID) is FailureAction.REPAIR_MODEL
    assert policy.action_for(LoopFailureKind.TEMPORARY_DATABASE) is FailureAction.RETRY_STEP
    assert policy.can_retry_database(0) is True
    assert policy.can_retry_database(1) is False
    assert policy.can_replan(0) is True
    assert policy.can_replan(1) is False


def test_loop_policy_cannot_exceed_existing_result_safety_limits() -> None:
    with pytest.raises(ValidationError):
        LoopPolicy(max_rows_per_query=201)
    with pytest.raises(ValidationError):
        LoopPolicy(max_total_result_bytes=1_000_001)
    with pytest.raises(ValueError, match="non-negative"):
        LoopPolicy().can_retry_database(-1)
