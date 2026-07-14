"""QueryPlan 契约和银行问数规划策略测试。"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.nl2sql import (
    AggregationFunction,
    AnalysisSpec,
    AnalysisType,
    ClarificationSpec,
    ComparisonType,
    FilterOperator,
    IntentField,
    IntentType,
    MetricRef,
    NumericFilter,
    OrganizationRef,
    OrganizationScope,
    QueryIntent,
    RankingDirection,
    ResolutionType,
    TimeGranularity,
    TimeMode,
    TimeSpec,
)
from backend.nl2sql.query_planner import (
    CalculationType,
    QueryPlanner,
    QueryPlanningCode,
    QueryPlanningError,
    QueryShape,
    QuerySource,
    ResultField,
    SortDirection,
    TimeAccessMode,
)
from backend.nl2sql.semantic_catalog import (
    SemanticCatalog,
    SemanticCatalogLoader,
)


PROJECT_ROOT = Path(__file__).parents[2]
CATALOG_PATH = (
    PROJECT_ROOT / "data" / "bank_nl2sql" / "semantic_catalog.json"
)
AS_OF_DATE = date(2026, 7, 14)


@pytest.fixture(scope="module")
def catalog() -> SemanticCatalog:
    return SemanticCatalogLoader().load(CATALOG_PATH)


@pytest.fixture(scope="module")
def planner(catalog: SemanticCatalog) -> QueryPlanner:
    return QueryPlanner(catalog)


def metric(
    code: str = "ZB001",
    name: str = "各项存款余额",
) -> MetricRef:
    return MetricRef(
        raw_text=name,
        metric_code=code,
        metric_name=name,
        resolution=ResolutionType.EXACT,
    )


def organization(
    code: str = "ORG001",
    name: str = "江苏省A市农商行",
) -> OrganizationRef:
    return OrganizationRef(
        raw_text=name,
        organization_code=code,
        organization_name=name,
        resolution=ResolutionType.EXACT,
    )


def latest_time() -> TimeSpec:
    return TimeSpec(
        raw_text="最新一期",
        resolution=ResolutionType.NORMALIZED,
        mode=TimeMode.LATEST,
        granularity=TimeGranularity.DAY,
        as_of_date=AS_OF_DATE,
    )


def range_time() -> TimeSpec:
    return TimeSpec(
        raw_text="今年",
        resolution=ResolutionType.NORMALIZED,
        mode=TimeMode.RANGE,
        start_date=date(2026, 1, 1),
        end_date=AS_OF_DATE,
        granularity=TimeGranularity.YEAR,
        as_of_date=AS_OF_DATE,
    )


def ready_intent(
    *,
    metrics: tuple[MetricRef, ...] | None = None,
    organization_scope: OrganizationScope = OrganizationScope.EXPLICIT,
    organizations: tuple[OrganizationRef, ...] | None = None,
    time: TimeSpec | None = None,
    analysis: AnalysisSpec | None = None,
    filters: tuple[NumericFilter, ...] = (),
) -> QueryIntent:
    return QueryIntent(
        source_question="规划测试",
        intent_type=IntentType.DATA_QUERY,
        metrics=metrics if metrics is not None else (metric(),),
        organization_scope=organization_scope,
        organizations=(
            organizations if organizations is not None else (organization(),)
        ),
        time=time if time is not None else latest_time(),
        analysis=(
            analysis
            if analysis is not None
            else AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE)
        ),
        filters=filters,
    )


def test_point_value_plan_uses_controlled_view_and_latest_time(
    planner: QueryPlanner,
) -> None:
    plan = planner.plan(ready_intent())

    assert plan.schema_version == "query-plan/v1"
    assert plan.source is QuerySource.V_METRIC_VALUES
    assert plan.shape is QueryShape.POINT_VALUE
    assert plan.metric_codes == ("ZB001",)
    assert plan.organization_codes == ("ORG001",)
    assert plan.time.access_mode is TimeAccessMode.LATEST
    assert plan.calculation.calculation_type is CalculationType.VALUE
    assert ResultField.METRIC_VALUE in plan.result_fields
    assert plan.limit == 200


def test_point_value_over_range_selects_latest_date_inside_range(
    planner: QueryPlanner,
) -> None:
    plan = planner.plan(ready_intent(time=range_time()))

    assert plan.time.access_mode is TimeAccessMode.LATEST_IN_RANGE
    assert plan.time.start_date == date(2026, 1, 1)
    assert plan.time.end_date == AS_OF_DATE


def test_trend_plan_preserves_range_and_orders_dates_ascending(
    planner: QueryPlanner,
) -> None:
    plan = planner.plan(
        ready_intent(
            time=range_time(),
            analysis=AnalysisSpec(analysis_type=AnalysisType.TREND),
        )
    )

    assert plan.shape is QueryShape.TREND
    assert plan.time.access_mode is TimeAccessMode.RANGE
    assert plan.order_by[0].field is ResultField.DATA_DATE
    assert plan.order_by[0].direction is SortDirection.ASC


@pytest.mark.parametrize(
    ("metric_ref", "expected_direction"),
    [
        (metric("ZB013", "不良贷款率"), SortDirection.ASC),
        (metric("ZB001", "各项存款余额"), SortDirection.DESC),
    ],
)
def test_best_ranking_uses_catalog_metric_direction(
    planner: QueryPlanner,
    metric_ref: MetricRef,
    expected_direction: SortDirection,
) -> None:
    plan = planner.plan(
        ready_intent(
            metrics=(metric_ref,),
            organization_scope=OrganizationScope.ALL,
            organizations=(),
            time=range_time(),
            analysis=AnalysisSpec(
                analysis_type=AnalysisType.RANKING,
                ranking_direction=RankingDirection.BEST,
                top_n=3,
            ),
        )
    )

    assert plan.shape is QueryShape.RANKING
    assert plan.time.access_mode is TimeAccessMode.LATEST_IN_RANGE
    assert plan.order_by[0].field is ResultField.METRIC_VALUE
    assert plan.order_by[0].direction is expected_direction
    assert ResultField.RANK in plan.result_fields
    assert plan.limit == 3


@pytest.mark.parametrize(
    ("analysis_type", "calculation_type", "output_field"),
    [
        (
            AnalysisType.CHANGE_AMOUNT,
            CalculationType.CHANGE_AMOUNT,
            ResultField.CHANGE_AMOUNT,
        ),
        (
            AnalysisType.GROWTH_RATE,
            CalculationType.GROWTH_RATE,
            ResultField.GROWTH_RATE,
        ),
    ],
)
def test_comparison_calculation_plan_keeps_baseline_semantics(
    planner: QueryPlanner,
    analysis_type: AnalysisType,
    calculation_type: CalculationType,
    output_field: ResultField,
) -> None:
    plan = planner.plan(
        ready_intent(
            analysis=AnalysisSpec(
                analysis_type=analysis_type,
                comparison_type=ComparisonType.YEAR_OVER_YEAR,
            )
        )
    )

    assert plan.calculation.calculation_type is calculation_type
    assert (
        plan.calculation.comparison_type
        is ComparisonType.YEAR_OVER_YEAR
    )
    assert ResultField.CURRENT_VALUE in plan.result_fields
    assert ResultField.BASELINE_VALUE in plan.result_fields
    assert output_field in plan.result_fields


def test_aggregation_plan_groups_selected_organization_set(
    planner: QueryPlanner,
) -> None:
    plan = planner.plan(
        ready_intent(
            organization_scope=OrganizationScope.ALL,
            organizations=(),
            analysis=AnalysisSpec(
                analysis_type=AnalysisType.AGGREGATION,
                aggregation=AggregationFunction.AVG,
            ),
        )
    )

    assert plan.shape is QueryShape.AGGREGATION
    assert plan.calculation.aggregation is AggregationFunction.AVG
    assert ResultField.AGGREGATE_VALUE in plan.result_fields
    assert ResultField.ORGANIZATION_CODE not in plan.group_by
    assert set(plan.group_by).issubset(set(plan.result_fields))


@pytest.mark.parametrize(
    ("intent", "expected_code"),
    [
        (
            ready_intent(
                analysis=AnalysisSpec(
                    analysis_type=AnalysisType.COMPARISON
                )
            ),
            QueryPlanningCode.UNSUPPORTED_ANALYSIS,
        ),
        (
            ready_intent(
                analysis=AnalysisSpec(analysis_type=AnalysisType.TREND)
            ),
            QueryPlanningCode.INVALID_COMBINATION,
        ),
        (
            ready_intent(
                analysis=AnalysisSpec(
                    analysis_type=AnalysisType.RANKING,
                    ranking_direction=RankingDirection.BEST,
                    top_n=3,
                )
            ),
            QueryPlanningCode.INVALID_COMBINATION,
        ),
        (
            ready_intent(
                analysis=AnalysisSpec(
                    analysis_type=AnalysisType.GROWTH_RATE,
                    comparison_type=ComparisonType.CUSTOM_PERIOD,
                )
            ),
            QueryPlanningCode.UNSUPPORTED_ANALYSIS,
        ),
    ],
)
def test_unsupported_analysis_combinations_fail_before_sql_generation(
    planner: QueryPlanner,
    intent: QueryIntent,
    expected_code: QueryPlanningCode,
) -> None:
    with pytest.raises(QueryPlanningError) as captured:
        planner.plan(intent)

    assert captured.value.code is expected_code


def test_filter_on_selected_metric_becomes_typed_filter_plan(
    planner: QueryPlanner,
) -> None:
    plan = planner.plan(
        ready_intent(
            filters=(
                NumericFilter(
                    metric_code="ZB001",
                    operator=FilterOperator.GT,
                    value=Decimal("100"),
                    unit="亿元",
                ),
            )
        )
    )

    assert plan.filters[0].metric_code == "ZB001"
    assert plan.filters[0].operator is FilterOperator.GT
    assert plan.filters[0].value == Decimal("100")
    assert plan.filters[0].unit == "亿元"


@pytest.mark.parametrize(
    ("filters", "expected_code"),
    [
        (
            (
                NumericFilter(
                    metric_code="ZB013",
                    operator=FilterOperator.GT,
                    value=Decimal("2"),
                    unit="%",
                ),
            ),
            QueryPlanningCode.CROSS_METRIC_FILTER_UNSUPPORTED,
        ),
        (
            (
                NumericFilter(
                    metric_code="ZB001",
                    operator=FilterOperator.GT,
                    value=Decimal("2"),
                    unit="万元",
                ),
            ),
            QueryPlanningCode.UNIT_MISMATCH,
        ),
    ],
)
def test_unsupported_filter_semantics_are_not_guessed(
    planner: QueryPlanner,
    filters: tuple[NumericFilter, ...],
    expected_code: QueryPlanningCode,
) -> None:
    with pytest.raises(QueryPlanningError) as captured:
        planner.plan(ready_intent(filters=filters))

    assert captured.value.code is expected_code


def test_plan_is_immutable_and_rejects_sql_injection_fields(
    planner: QueryPlanner,
) -> None:
    plan = planner.plan(ready_intent())

    with pytest.raises(ValidationError):
        plan.limit = 999  # type: ignore[misc]

    payload = plan.model_dump(mode="python")
    payload["sql"] = "SELECT * FROM forbidden"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        type(plan).model_validate(payload)


def test_not_ready_intent_is_rejected_defensively(
    planner: QueryPlanner,
) -> None:
    intent = QueryIntent(
        source_question="缺少信息",
        intent_type=IntentType.DATA_QUERY,
        clarification=ClarificationSpec(
            required=True,
            missing_fields=(
                IntentField.METRIC,
                IntentField.ORGANIZATION,
                IntentField.TIME,
                IntentField.ANALYSIS,
            ),
            question="请补全查询信息。",
        ),
    )

    with pytest.raises(QueryPlanningError) as captured:
        planner.plan(intent)

    assert captured.value.code is QueryPlanningCode.INTENT_NOT_READY


def test_dependency_factory_reuses_query_planner() -> None:
    from backend.dependencies import get_query_planner

    get_query_planner.cache_clear()
    assert get_query_planner() is get_query_planner()
