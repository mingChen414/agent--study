"""SQL Loop 能力路由、规划边界和服务组装测试。"""

from datetime import date

import pytest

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
    CapabilityRouter,
    ExecutionPlan,
    ExpectedAnswerType,
    LoopGoal,
    LoopPlanValidator,
    LoopPlanningContext,
    LoopPolicy,
    LoopStatus,
    LoopStep,
    LoopStepExecutor,
    OutputCardinality,
    PlannerKind,
    PlanProvenance,
    QueryRoute,
    RoutingSignals,
    SqlAgentLoop,
    SqlLoopService,
    StepExecutionOutput,
    StepInputBinding,
    StepOutputField,
    StepOutputSpec,
    TaskPlanningCode,
    TaskPlanningError,
    TaskPlanningResult,
    ValueType,
)
from backend.security import Principal, Role


PRINCIPAL = Principal(1001, "planner-user", Role.ANALYST, "ORG001")


def ready_intent() -> QueryIntent:
    return QueryIntent(
        source_question="查询A市农商行2026年4月30日不良率",
        intent_type=IntentType.DATA_QUERY,
        metrics=(
            MetricRef(
                raw_text="不良率",
                metric_code="ZB013",
                metric_name="不良贷款率",
                resolution=ResolutionType.SYNONYM,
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
            raw_text="2026年4月30日",
            resolution=ResolutionType.NORMALIZED,
            mode=TimeMode.POINT,
            start_date=date(2026, 4, 30),
            end_date=date(2026, 4, 30),
            granularity=TimeGranularity.DAY,
            as_of_date=date(2026, 7, 14),
        ),
        analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
    )


def scalar_output(name: str, value_type: ValueType, unit: str | None = None):
    return StepOutputSpec(
        cardinality=OutputCardinality.SCALAR,
        fields=(StepOutputField(name=name, value_type=value_type, unit=unit),),
    )


def simple_plan(goal: LoopGoal) -> ExecutionPlan:
    query = LoopStep(
        step_id="query_rate",
        operation=BusinessOperation.QUERY,
        description="查询不良率",
        query_intent=ready_intent(),
        output=scalar_output("metric_value", ValueType.DECIMAL, "%"),
    )
    answer = LoopStep(
        step_id="answer",
        operation=BusinessOperation.ANSWER,
        description="生成答案",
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
        goal=goal,
        provenance=PlanProvenance(planner_kind=PlannerKind.DETERMINISTIC),
        steps=(query, answer),
        final_step_id=answer.step_id,
    )


@pytest.mark.parametrize(
    ("signals", "expected"),
    [
        (
            RoutingSignals(False, False, True, True),
            QueryRoute.UNSUPPORTED,
        ),
        (
            RoutingSignals(True, True, True, True),
            QueryRoute.NEEDS_CLARIFICATION,
        ),
        (
            RoutingSignals(True, False, True, True),
            QueryRoute.SINGLE_QUERY,
        ),
        (
            RoutingSignals(True, False, False, True),
            QueryRoute.LOOP,
        ),
        (
            RoutingSignals(True, False, False, False),
            QueryRoute.UNSUPPORTED,
        ),
    ],
)
def test_capability_router_prefers_safety_and_single_query(signals, expected) -> None:
    assert CapabilityRouter().route(signals) is expected


class RecordingPlanner:
    def __init__(
        self,
        plan: ExecutionPlan,
        *,
        model_calls: int = 0,
        schema_repairs: int = 0,
    ) -> None:
        self.plan_value = plan
        self.model_calls = model_calls
        self.schema_repairs = schema_repairs
        self.calls = []

    def plan(self, *, goal, context):
        self.calls.append((goal, context))
        return TaskPlanningResult(
            plan=self.plan_value,
            model_calls=self.model_calls,
            schema_repairs=self.schema_repairs,
        )


class ScalarQueryRunner:
    def execute(self, *, principal, step, trace_id):
        return StepExecutionOutput(payload={"metric_value": 0.92})


def build_service(planner, policy: LoopPolicy):
    engine = SqlAgentLoop(
        validator=LoopPlanValidator(
            policy=policy,
            active_catalog_version="bank_metrics_v1",
        ),
        step_executor=LoopStepExecutor(query_runner=ScalarQueryRunner()),
        policy=policy,
        trace_id_factory=lambda: "loop-planning-trace",
    )
    return SqlLoopService(
        task_planner=planner,
        engine=engine,
        planning_context=LoopPlanningContext(
            catalog_version="bank_metrics_v1",
            policy=policy,
        ),
    )


def test_sql_loop_service_plans_and_executes_without_exposing_principal_to_planner() -> None:
    goal = LoopGoal(
        source_question="查询A市农商行不良率",
        expected_answer_type=ExpectedAnswerType.SCALAR,
    )
    planner = RecordingPlanner(simple_plan(goal), model_calls=1)

    result = build_service(planner, LoopPolicy()).run(
        principal=PRINCIPAL,
        goal=goal,
    )

    assert result.status is LoopStatus.COMPLETED
    assert result.state.model_calls == 1
    assert planner.calls[0][0] == goal
    assert planner.calls[0][1].catalog_version == "bank_metrics_v1"
    assert all(PRINCIPAL is not value for value in planner.calls[0])


def test_sql_loop_service_rejects_planner_that_changes_goal() -> None:
    requested_goal = LoopGoal(
        source_question="查询A市农商行不良率",
        expected_answer_type=ExpectedAnswerType.SCALAR,
    )
    forged_goal = LoopGoal(
        source_question="查询其他未授权目标",
        expected_answer_type=ExpectedAnswerType.SCALAR,
    )
    planner = RecordingPlanner(simple_plan(forged_goal))

    with pytest.raises(TaskPlanningError) as captured:
        build_service(planner, LoopPolicy()).run(
            principal=PRINCIPAL,
            goal=requested_goal,
        )

    assert captured.value.code is TaskPlanningCode.GOAL_MISMATCH


def test_sql_loop_service_rejects_planner_model_budget_overrun() -> None:
    goal = LoopGoal(
        source_question="查询A市农商行不良率",
        expected_answer_type=ExpectedAnswerType.SCALAR,
    )
    planner = RecordingPlanner(
        simple_plan(goal),
        model_calls=4,
        schema_repairs=1,
    )

    with pytest.raises(TaskPlanningError) as captured:
        build_service(planner, LoopPolicy()).run(
            principal=PRINCIPAL,
            goal=goal,
        )

    assert captured.value.code is TaskPlanningCode.MODEL_BUDGET_EXCEEDED
