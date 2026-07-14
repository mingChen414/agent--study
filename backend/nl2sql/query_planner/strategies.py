"""不同 AnalysisType 对应的确定性 QueryPlan 构建策略。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from backend.nl2sql.models import (
    AnalysisSpec,
    OrganizationScope,
    TimeMode,
    TimeSpec,
)
from backend.nl2sql.semantic_catalog import (
    CatalogRankingDirection,
    SemanticCatalog,
)

from .contracts import (
    CalculationPlan,
    CalculationType,
    FilterPlan,
    OrderPlan,
    QueryPlan,
    QueryShape,
    QuerySource,
    ResultField,
    SortDirection,
    TimeAccessMode,
    TimePlan,
)
from .errors import QueryPlanningCode, QueryPlanningError


@dataclass(frozen=True, slots=True)
class PlanningInputs:
    """总 Planner 完成公共校验后交给策略的标准输入。"""

    catalog: SemanticCatalog
    source: QuerySource
    metric_codes: tuple[str, ...]
    organization_scope: OrganizationScope
    organization_codes: tuple[str, ...]
    time: TimeSpec
    analysis: AnalysisSpec
    filters: tuple[FilterPlan, ...]
    max_result_rows: int


class PlanningStrategy(Protocol):
    def build(self, inputs: PlanningInputs) -> QueryPlan:
        ...


BASE_VALUE_FIELDS = (
    ResultField.DATA_DATE,
    ResultField.ORGANIZATION_CODE,
    ResultField.ORGANIZATION_NAME,
    ResultField.METRIC_CODE,
    ResultField.METRIC_NAME,
    ResultField.UNIT,
    ResultField.METRIC_VALUE,
)


def _single_value_time(time: TimeSpec) -> TimePlan:
    """单点、排名、聚合和对比都只选择一个当前数据日期。"""

    if time.mode is TimeMode.LATEST:
        return TimePlan(access_mode=TimeAccessMode.LATEST)
    if time.mode is TimeMode.POINT:
        assert time.start_date is not None and time.end_date is not None
        return TimePlan(
            access_mode=TimeAccessMode.EXACT,
            start_date=time.start_date,
            end_date=time.end_date,
        )
    if time.mode is TimeMode.RANGE:
        assert time.start_date is not None and time.end_date is not None
        return TimePlan(
            access_mode=TimeAccessMode.LATEST_IN_RANGE,
            start_date=time.start_date,
            end_date=time.end_date,
        )
    raise QueryPlanningError(
        QueryPlanningCode.INVALID_COMBINATION,
        "query requires a resolved time selection",
    )


def _organization_order() -> tuple[OrderPlan, ...]:
    return (
        OrderPlan(
            field=ResultField.ORGANIZATION_NAME,
            direction=SortDirection.ASC,
        ),
        OrderPlan(
            field=ResultField.METRIC_CODE,
            direction=SortDirection.ASC,
        ),
    )


class PointValuePlanningStrategy:
    def build(self, inputs: PlanningInputs) -> QueryPlan:
        return QueryPlan(
            catalog_version=inputs.catalog.version,
            source=inputs.source,
            shape=QueryShape.POINT_VALUE,
            metric_codes=inputs.metric_codes,
            organization_scope=inputs.organization_scope,
            organization_codes=inputs.organization_codes,
            time=_single_value_time(inputs.time),
            calculation=CalculationPlan(
                calculation_type=CalculationType.VALUE
            ),
            filters=inputs.filters,
            result_fields=BASE_VALUE_FIELDS,
            order_by=_organization_order(),
            limit=inputs.max_result_rows,
        )


class TrendPlanningStrategy:
    def build(self, inputs: PlanningInputs) -> QueryPlan:
        if inputs.time.mode is not TimeMode.RANGE:
            raise QueryPlanningError(
                QueryPlanningCode.INVALID_COMBINATION,
                "trend analysis requires a time range",
            )
        assert inputs.time.start_date is not None
        assert inputs.time.end_date is not None
        return QueryPlan(
            catalog_version=inputs.catalog.version,
            source=inputs.source,
            shape=QueryShape.TREND,
            metric_codes=inputs.metric_codes,
            organization_scope=inputs.organization_scope,
            organization_codes=inputs.organization_codes,
            time=TimePlan(
                access_mode=TimeAccessMode.RANGE,
                start_date=inputs.time.start_date,
                end_date=inputs.time.end_date,
            ),
            calculation=CalculationPlan(
                calculation_type=CalculationType.VALUE
            ),
            filters=inputs.filters,
            result_fields=BASE_VALUE_FIELDS,
            order_by=(
                OrderPlan(
                    field=ResultField.DATA_DATE,
                    direction=SortDirection.ASC,
                ),
                *_organization_order(),
            ),
            limit=inputs.max_result_rows,
        )

class RankingPlanningStrategy:
    def build(self, inputs: PlanningInputs) -> QueryPlan:
        direction = inputs.catalog.ranking_order(
            inputs.metric_codes[0],
            inputs.analysis.ranking_direction,
        )
        sql_direction = (
            SortDirection.ASC
            if direction is CatalogRankingDirection.ASC
            else SortDirection.DESC
        )
        assert inputs.analysis.top_n is not None
        return QueryPlan(
            catalog_version=inputs.catalog.version,
            source=inputs.source,
            shape=QueryShape.RANKING,
            metric_codes=inputs.metric_codes,
            organization_scope=inputs.organization_scope,
            organization_codes=inputs.organization_codes,
            time=_single_value_time(inputs.time),
            calculation=CalculationPlan(
                calculation_type=CalculationType.VALUE
            ),
            filters=inputs.filters,
            result_fields=(*BASE_VALUE_FIELDS, ResultField.RANK),
            order_by=(
                OrderPlan(
                    field=ResultField.METRIC_VALUE,
                    direction=sql_direction,
                ),
                OrderPlan(
                    field=ResultField.ORGANIZATION_CODE,
                    direction=SortDirection.ASC,
                ),
            ),
            limit=inputs.analysis.top_n,
        )


class ComparisonCalculationPlanningStrategy:
    """较基准期增量和增长率共享两期数据选择结构。"""

    def __init__(
        self,
        *,
        shape: QueryShape,
        calculation_type: CalculationType,
        output_field: ResultField,
    ) -> None:
        self._shape = shape
        self._calculation_type = calculation_type
        self._output_field = output_field

    def build(self, inputs: PlanningInputs) -> QueryPlan:
        return QueryPlan(
            catalog_version=inputs.catalog.version,
            source=inputs.source,
            shape=self._shape,
            metric_codes=inputs.metric_codes,
            organization_scope=inputs.organization_scope,
            organization_codes=inputs.organization_codes,
            time=_single_value_time(inputs.time),
            calculation=CalculationPlan(
                calculation_type=self._calculation_type,
                comparison_type=inputs.analysis.comparison_type,
            ),
            filters=inputs.filters,
            result_fields=(
                ResultField.DATA_DATE,
                ResultField.ORGANIZATION_CODE,
                ResultField.ORGANIZATION_NAME,
                ResultField.METRIC_CODE,
                ResultField.METRIC_NAME,
                ResultField.UNIT,
                ResultField.CURRENT_VALUE,
                ResultField.BASELINE_VALUE,
                self._output_field,
            ),
            order_by=_organization_order(),
            limit=inputs.max_result_rows,
        )


class AggregationPlanningStrategy:
    """第一版把选中机构集合聚合为每个指标、每个当前日期一行。"""

    def build(self, inputs: PlanningInputs) -> QueryPlan:
        return QueryPlan(
            catalog_version=inputs.catalog.version,
            source=inputs.source,
            shape=QueryShape.AGGREGATION,
            metric_codes=inputs.metric_codes,
            organization_scope=inputs.organization_scope,
            organization_codes=inputs.organization_codes,
            time=_single_value_time(inputs.time),
            calculation=CalculationPlan(
                calculation_type=CalculationType.AGGREGATION,
                aggregation=inputs.analysis.aggregation,
            ),
            filters=inputs.filters,
            result_fields=(
                ResultField.DATA_DATE,
                ResultField.METRIC_CODE,
                ResultField.METRIC_NAME,
                ResultField.UNIT,
                ResultField.AGGREGATE_VALUE,
            ),
            group_by=(
                ResultField.DATA_DATE,
                ResultField.METRIC_CODE,
                ResultField.METRIC_NAME,
                ResultField.UNIT,
            ),
            order_by=(
                OrderPlan(
                    field=ResultField.METRIC_CODE,
                    direction=SortDirection.ASC,
                ),
            ),
            limit=inputs.max_result_rows,
        )
