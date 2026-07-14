"""SQL Loop 请求级结果存储、本地计算和结果守卫测试。"""

from datetime import date
from decimal import Decimal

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
    BusinessResultVerifier,
    ExecutionPlan,
    ExpectedAnswerType,
    LoopGoal,
    LoopPolicy,
    LoopStep,
    OutputCardinality,
    PlannerKind,
    PlanProvenance,
    ResultStore,
    ResultStoreCode,
    ResultStoreError,
    ResultVerificationCode,
    ResultVerificationError,
    StepInputBinding,
    StepOutputField,
    StepOutputSpec,
    StepResultGuard,
    ValueType,
)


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


def rows_output(*, include_rank: bool = False) -> StepOutputSpec:
    fields = [
        StepOutputField(name="data_date", value_type=ValueType.DATE),
        StepOutputField(name="organization_code", value_type=ValueType.TEXT),
        StepOutputField(
            name="metric_value",
            value_type=ValueType.DECIMAL,
            unit="%",
        ),
    ]
    if include_rank:
        fields.append(StepOutputField(name="rank", value_type=ValueType.INTEGER))
    return StepOutputSpec(
        cardinality=OutputCardinality.ROWS,
        fields=tuple(fields),
    )


def query_answer_plan(query: LoopStep) -> ExecutionPlan:
    answer = LoopStep(
        step_id="answer",
        operation=BusinessOperation.ANSWER,
        description="生成最终答案",
        depends_on=(query.step_id,),
        input_bindings=(
            StepInputBinding(
                source_step_id=query.step_id,
                target_name="evidence",
            ),
        ),
        output=StepOutputSpec(
            cardinality=OutputCardinality.SCALAR,
            fields=(StepOutputField(name="answer", value_type=ValueType.TEXT),),
        ),
    )
    return ExecutionPlan(
        catalog_version="bank_metrics_v1",
        goal=LoopGoal(
            source_question="查询全省不良率",
            expected_answer_type=ExpectedAnswerType.TABLE,
        ),
        provenance=PlanProvenance(planner_kind=PlannerKind.DETERMINISTIC),
        steps=(query, answer),
        final_step_id=answer.step_id,
    )


def test_result_store_normalizes_query_values_and_resolves_bindings() -> None:
    query = LoopStep(
        step_id="query_rates",
        operation=BusinessOperation.QUERY,
        description="查询全省不良率",
        query_intent=ready_intent(),
        output=rows_output(),
    )
    store = ResultStore(
        trace_id="loop-store-1",
        owner_user_id=1001,
        plan=query_answer_plan(query),
        policy=LoopPolicy(),
    )

    result = store.put(
        step=query,
        payload=(
            {
                "data_date": "2026-04-30",
                "organization_code": "ORG001",
                "metric_value": 0.92,
            },
        ),
    )
    values = store.resolve(
        StepInputBinding(
            source_step_id=query.step_id,
            source_field="metric_value",
            target_name="values",
        )
    )

    assert result.rows[0]["data_date"] == date(2026, 4, 30)
    assert result.rows[0]["metric_value"] == Decimal("0.92")
    assert values.value == (Decimal("0.92"),)
    assert values.unit == "%"
    assert store.owner_user_id == 1001
    assert store.catalog_version == "bank_metrics_v1"


def test_result_store_rejects_unknown_fields_overwrite_and_byte_overflow() -> None:
    query = LoopStep(
        step_id="query_rates",
        operation=BusinessOperation.QUERY,
        description="查询全省不良率",
        query_intent=ready_intent(),
        output=rows_output(),
    )
    plan = query_answer_plan(query)
    store = ResultStore(
        trace_id="loop-store-2",
        owner_user_id=1001,
        plan=plan,
        policy=LoopPolicy(),
    )
    payload = (
        {
            "data_date": "2026-04-30",
            "organization_code": "ORG001",
            "metric_value": 0.92,
        },
    )
    store.put(step=query, payload=payload)

    with pytest.raises(ResultStoreError) as duplicate:
        store.put(step=query, payload=payload)
    assert duplicate.value.code is ResultStoreCode.DUPLICATE_RESULT

    fresh = ResultStore(
        trace_id="loop-store-3",
        owner_user_id=1001,
        plan=plan,
        policy=LoopPolicy(),
    )
    with pytest.raises(ResultStoreError) as shape:
        fresh.put(
            step=query,
            payload=({**payload[0], "unexpected": "value"},),
        )
    assert shape.value.code is ResultStoreCode.RESULT_SHAPE_MISMATCH

    tiny = ResultStore(
        trace_id="loop-store-4",
        owner_user_id=1001,
        plan=plan,
        policy=LoopPolicy(max_total_result_bytes=10),
    )
    with pytest.raises(ResultStoreError) as too_large:
        tiny.put(step=query, payload=payload)
    assert too_large.value.code is ResultStoreCode.RESULT_TOO_LARGE


def test_business_result_verifier_checks_population_date_and_truncation() -> None:
    query = LoopStep(
        step_id="query_rates",
        operation=BusinessOperation.QUERY,
        description="查询完整全省不良率",
        query_intent=ready_intent(),
        output=rows_output(),
        result_guard=StepResultGuard(
            expected_row_count=2,
            require_single_data_date=True,
        ),
    )
    store = ResultStore(
        trace_id="loop-store-5",
        owner_user_id=1001,
        plan=query_answer_plan(query),
        policy=LoopPolicy(),
    )
    result = store.put(
        step=query,
        payload=(
            {
                "data_date": "2026-04-30",
                "organization_code": "ORG001",
                "metric_value": 0.92,
            },
            {
                "data_date": "2026-04-29",
                "organization_code": "ORG002",
                "metric_value": 1.02,
            },
        ),
    )

    with pytest.raises(ResultVerificationError) as mismatch:
        BusinessResultVerifier().verify(query, result)
    assert mismatch.value.code is ResultVerificationCode.DATA_DATE_MISMATCH

    truncated_store = ResultStore(
        trace_id="loop-store-6",
        owner_user_id=1001,
        plan=query_answer_plan(query),
        policy=LoopPolicy(),
    )
    truncated = truncated_store.put(
        step=query,
        payload=(
            {
                "data_date": "2026-04-30",
                "organization_code": "ORG001",
                "metric_value": 0.92,
            },
            {
                "data_date": "2026-04-30",
                "organization_code": "ORG002",
                "metric_value": 1.02,
            },
        ),
        truncated=True,
    )
    with pytest.raises(ResultVerificationError) as truncated_error:
        BusinessResultVerifier().verify(query, truncated)
    assert truncated_error.value.code is ResultVerificationCode.TRUNCATED_RESULT
