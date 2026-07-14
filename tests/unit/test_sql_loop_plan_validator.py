"""SQL Loop 计划图、类型绑定和业务动作预检测试。"""

from datetime import date

import pytest

from backend.nl2sql import (
    AnalysisSpec,
    AnalysisType,
    ClarificationSpec,
    IntentField,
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
    LoopGoal,
    LoopPlanCode,
    LoopPlanError,
    LoopPlanValidator,
    LoopPolicy,
    LoopStep,
    OutputCardinality,
    PlannerKind,
    PlanProvenance,
    StepInputBinding,
    StepOutputField,
    StepOutputSpec,
    ValueType,
)
from backend.nl2sql.models import FilterOperator, RankingDirection


AS_OF_DATE = date(2026, 7, 14)


def ready_intent(metric_code: str = "ZB013") -> QueryIntent:
    return QueryIntent(
        source_question="查询全省2026年4月底的不良率",
        intent_type=IntentType.DATA_QUERY,
        metrics=(
            MetricRef(
                raw_text="不良率",
                metric_code=metric_code,
                metric_name="不良贷款率",
                resolution=ResolutionType.SYNONYM,
            ),
        ),
        organization_scope="all",
        time=TimeSpec(
            raw_text="2026年4月底",
            resolution=ResolutionType.NORMALIZED,
            mode=TimeMode.RANGE,
            start_date=date(2026, 4, 1),
            end_date=date(2026, 4, 30),
            granularity=TimeGranularity.MONTH,
            as_of_date=AS_OF_DATE,
        ),
        analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
    )


def rows_output() -> StepOutputSpec:
    return StepOutputSpec(
        cardinality=OutputCardinality.ROWS,
        fields=(
            StepOutputField(
                name="organization_code",
                value_type=ValueType.TEXT,
            ),
            StepOutputField(
                name="metric_value",
                value_type=ValueType.DECIMAL,
                unit="%",
            ),
        ),
    )


def scalar_output(name: str, value_type: ValueType, unit: str | None = None):
    return StepOutputSpec(
        cardinality=OutputCardinality.SCALAR,
        fields=(StepOutputField(name=name, value_type=value_type, unit=unit),),
    )


def plan(*steps: LoopStep, final_step_id: str = "answer") -> ExecutionPlan:
    return ExecutionPlan(
        catalog_version="bank_metrics_v1",
        goal=LoopGoal(
            source_question="统计不良率低于全省均值的机构数量",
            expected_answer_type=ExpectedAnswerType.SCALAR,
        ),
        provenance=PlanProvenance(planner_kind=PlannerKind.DETERMINISTIC),
        steps=steps,
        final_step_id=final_step_id,
    )


def average_count_plan() -> ExecutionPlan:
    query = LoopStep(
        step_id="query_rates",
        operation=BusinessOperation.QUERY,
        description="查询全省机构不良率",
        query_intent=ready_intent(),
        output=rows_output(),
    )
    average = LoopStep(
        step_id="average_rate",
        operation=BusinessOperation.AVERAGE,
        description="计算全省不良率平均值",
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
        description="筛选低于全省均值的机构",
        depends_on=(query.step_id, average.step_id),
        input_bindings=(
            StepInputBinding(
                source_step_id=query.step_id,
                target_name="rows",
            ),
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
        description="生成最终回答",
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
    return plan(query, average, filtered, count, answer)


def assert_plan_error(
    candidate: ExecutionPlan,
    code: LoopPlanCode,
    *,
    validator: LoopPlanValidator | None = None,
) -> LoopPlanError:
    with pytest.raises(LoopPlanError) as captured:
        (validator or LoopPlanValidator()).validate(candidate)
    assert captured.value.code is code
    return captured.value


def test_valid_average_filter_count_plan_gets_deterministic_order() -> None:
    result = LoopPlanValidator(
        active_catalog_version="bank_metrics_v1"
    ).validate(average_count_plan())

    assert result.execution_order == (
        "query_rates",
        "average_rate",
        "filter_below_average",
        "count_banks",
        "answer",
    )


def test_plan_rejects_catalog_drift() -> None:
    assert_plan_error(
        average_count_plan(),
        LoopPlanCode.CATALOG_MISMATCH,
        validator=LoopPlanValidator(active_catalog_version="bank_metrics_v2"),
    )


def test_plan_rejects_unknown_and_cyclic_dependencies() -> None:
    candidate = average_count_plan()
    answer = candidate.steps[-1].model_copy(update={"depends_on": ("missing",)})
    assert_plan_error(
        candidate.model_copy(update={"steps": (*candidate.steps[:-1], answer)}),
        LoopPlanCode.UNKNOWN_DEPENDENCY,
    )

    query, average, filtered, count, answer = candidate.steps
    average = average.model_copy(update={"depends_on": (answer.step_id,)})
    answer = answer.model_copy(update={"depends_on": (average.step_id,)})
    assert_plan_error(
        candidate.model_copy(
            update={"steps": (query, average, filtered, count, answer)}
        ),
        LoopPlanCode.CYCLIC_DEPENDENCY,
    )


def test_plan_rejects_duplicate_step_ids_and_self_dependency() -> None:
    candidate = average_count_plan()
    query, average, filtered, count, answer = candidate.steps
    duplicate = average.model_copy(update={"step_id": query.step_id})
    assert_plan_error(
        candidate.model_copy(
            update={"steps": (query, duplicate, filtered, count, answer)}
        ),
        LoopPlanCode.DUPLICATE_STEP_ID,
    )

    self_dependent = query.model_copy(update={"depends_on": (query.step_id,)})
    assert_plan_error(
        candidate.model_copy(
            update={"steps": (self_dependent, average, filtered, count, answer)}
        ),
        LoopPlanCode.SELF_DEPENDENCY,
    )


def test_plan_rejects_unused_steps_and_non_answer_final_step() -> None:
    candidate = average_count_plan()
    extra = LoopStep(
        step_id="unused_query",
        operation=BusinessOperation.QUERY,
        description="不会贡献最终答案",
        query_intent=ready_intent(),
        output=rows_output(),
    )
    assert_plan_error(
        candidate.model_copy(update={"steps": (*candidate.steps, extra)}),
        LoopPlanCode.UNUSED_STEP,
    )
    assert_plan_error(
        candidate.model_copy(update={"final_step_id": "count_banks"}),
        LoopPlanCode.FINAL_STEP_NOT_ANSWER,
    )


def test_plan_enforces_step_and_sql_budgets() -> None:
    candidate = average_count_plan()
    assert_plan_error(
        candidate,
        LoopPlanCode.TOO_MANY_STEPS,
        validator=LoopPlanValidator(policy=LoopPolicy(max_steps=4)),
    )

    query_one = candidate.steps[0]
    query_two = query_one.model_copy(update={"step_id": "query_second"})
    answer = candidate.steps[-1].model_copy(
        update={
            "depends_on": (query_one.step_id, query_two.step_id),
            "input_bindings": (
                StepInputBinding(
                    source_step_id=query_one.step_id,
                    source_field="metric_value",
                    target_name="first",
                ),
                StepInputBinding(
                    source_step_id=query_two.step_id,
                    source_field="metric_value",
                    target_name="second",
                ),
            ),
        }
    )
    assert_plan_error(
        plan(query_one, query_two, answer),
        LoopPlanCode.TOO_MANY_QUERIES,
        validator=LoopPlanValidator(
            policy=LoopPolicy(max_query_steps=1)
        ),
    )


def test_binding_must_reference_direct_dependency_and_known_field() -> None:
    candidate = average_count_plan()
    query, average, filtered, count, answer = candidate.steps
    broken_average = average.model_copy(update={"depends_on": ()})
    assert_plan_error(
        candidate.model_copy(
            update={"steps": (query, broken_average, filtered, count, answer)}
        ),
        LoopPlanCode.BINDING_SOURCE_NOT_DEPENDENCY,
    )

    broken_average = average.model_copy(
        update={
            "input_bindings": (
                StepInputBinding(
                    source_step_id=query.step_id,
                    source_field="missing_value",
                    target_name="values",
                ),
            )
        }
    )
    assert_plan_error(
        candidate.model_copy(
            update={"steps": (query, broken_average, filtered, count, answer)}
        ),
        LoopPlanCode.BINDING_FIELD_NOT_FOUND,
    )


def test_query_step_requires_ready_data_query_intent() -> None:
    candidate = average_count_plan()
    query = candidate.steps[0]
    incomplete = QueryIntent(
        source_question="查询不良率",
        intent_type=IntentType.DATA_QUERY,
        clarification=ClarificationSpec(
            required=True,
            missing_fields=(
                IntentField.METRIC,
                IntentField.ORGANIZATION,
                IntentField.TIME,
                IntentField.ANALYSIS,
            ),
            question="请补充查询条件。",
        ),
    )
    query = query.model_copy(update={"query_intent": incomplete})

    assert_plan_error(
        candidate.model_copy(update={"steps": (query, *candidate.steps[1:])}),
        LoopPlanCode.INVALID_QUERY_INTENT,
    )


def test_ratio_rejects_mismatched_business_units() -> None:
    numerator = LoopStep(
        step_id="query_income",
        operation=BusinessOperation.QUERY,
        description="查询收入",
        query_intent=ready_intent(),
        output=scalar_output("value", ValueType.DECIMAL, "万元"),
    )
    denominator = LoopStep(
        step_id="query_customers",
        operation=BusinessOperation.QUERY,
        description="查询客户数",
        query_intent=ready_intent(),
        output=scalar_output("value", ValueType.DECIMAL, "户"),
    )
    ratio = LoopStep(
        step_id="calculate_ratio",
        operation=BusinessOperation.RATIO,
        description="计算占比",
        depends_on=(numerator.step_id, denominator.step_id),
        input_bindings=(
            StepInputBinding(
                source_step_id=numerator.step_id,
                source_field="value",
                target_name="numerator",
            ),
            StepInputBinding(
                source_step_id=denominator.step_id,
                source_field="value",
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

    assert_plan_error(
        plan(numerator, denominator, ratio, answer),
        LoopPlanCode.UNIT_MISMATCH,
    )


@pytest.mark.parametrize(
    ("operation", "left_target", "right_target", "output_name", "output_unit"),
    [
        (BusinessOperation.RATIO, "numerator", "denominator", "ratio_value", "%"),
        (BusinessOperation.DIFFERENCE, "left", "right", "difference_value", "万元"),
    ],
)
def test_scalar_business_calculations_accept_typed_same_unit_inputs(
    operation,
    left_target,
    right_target,
    output_name,
    output_unit,
) -> None:
    query = LoopStep(
        step_id="query_values",
        operation=BusinessOperation.QUERY,
        description="查询计算所需数值",
        query_intent=ready_intent(),
        output=StepOutputSpec(
            cardinality=OutputCardinality.SCALAR,
            fields=(
                StepOutputField(
                    name="first_value",
                    value_type=ValueType.DECIMAL,
                    unit="万元",
                ),
                StepOutputField(
                    name="second_value",
                    value_type=ValueType.DECIMAL,
                    unit="万元",
                ),
            ),
        ),
    )
    calculation = LoopStep(
        step_id="calculate",
        operation=operation,
        description="执行确定性业务计算",
        depends_on=(query.step_id,),
        input_bindings=(
            StepInputBinding(
                source_step_id=query.step_id,
                source_field="first_value",
                target_name=left_target,
            ),
            StepInputBinding(
                source_step_id=query.step_id,
                source_field="second_value",
                target_name=right_target,
            ),
        ),
        output=scalar_output(output_name, ValueType.DECIMAL, output_unit),
    )
    answer = LoopStep(
        step_id="answer",
        operation=BusinessOperation.ANSWER,
        description="生成答案",
        depends_on=(calculation.step_id,),
        input_bindings=(
            StepInputBinding(
                source_step_id=calculation.step_id,
                source_field=output_name,
                target_name="evidence",
            ),
        ),
        output=scalar_output("answer", ValueType.TEXT),
    )

    validated = LoopPlanValidator().validate(plan(query, calculation, answer))

    assert validated.execution_order == ("query_values", "calculate", "answer")


def test_rank_step_requires_controlled_direction_field_and_rank_output() -> None:
    query = LoopStep(
        step_id="query_rates",
        operation=BusinessOperation.QUERY,
        description="查询全省不良率",
        query_intent=ready_intent(),
        output=rows_output(),
    )
    ranked_output = StepOutputSpec(
        cardinality=OutputCardinality.ROWS,
        fields=(
            *query.output.fields,
            StepOutputField(name="rank", value_type=ValueType.INTEGER),
        ),
    )
    ranked = LoopStep(
        step_id="rank_rates",
        operation=BusinessOperation.RANK,
        description="按不良率从低到高排名",
        depends_on=(query.step_id,),
        input_bindings=(
            StepInputBinding(
                source_step_id=query.step_id,
                target_name="rows",
            ),
        ),
        output=ranked_output,
        operation_field="metric_value",
        ranking_direction=RankingDirection.LOWEST,
    )
    answer = LoopStep(
        step_id="answer",
        operation=BusinessOperation.ANSWER,
        description="生成排名答案",
        depends_on=(ranked.step_id,),
        input_bindings=(
            StepInputBinding(
                source_step_id=ranked.step_id,
                target_name="evidence",
            ),
        ),
        output=scalar_output("answer", ValueType.TEXT),
    )

    validated = LoopPlanValidator().validate(plan(query, ranked, answer))

    assert validated.execution_order == ("query_rates", "rank_rates", "answer")


def test_query_step_cannot_smuggle_local_operation_metadata() -> None:
    candidate = average_count_plan()
    query = candidate.steps[0].model_copy(
        update={"filter_operator": FilterOperator.LT}
    )

    assert_plan_error(
        candidate.model_copy(update={"steps": (query, *candidate.steps[1:])}),
        LoopPlanCode.INVALID_OPERATION,
    )
