"""QueryPlanner：增强意图到逻辑 QueryPlan 的唯一编排入口。"""

from __future__ import annotations

from dataclasses import dataclass

from backend.nl2sql.models import (
    AggregationFunction,
    AnalysisType,
    ComparisonType,
    OrganizationScope,
    QueryIntent,
    TimeMode,
)
from backend.nl2sql.semantic_catalog import SemanticCatalog

from .contracts import (
    CalculationType,
    FilterPlan,
    MAX_PLAN_ROWS,
    QueryPlan,
    QueryShape,
    QuerySource,
    ResultField,
)
from .errors import QueryPlanningCode, QueryPlanningError
from .strategies import (
    AggregationPlanningStrategy,
    ComparisonCalculationPlanningStrategy,
    PlanningInputs,
    PointValuePlanningStrategy,
    RankingPlanningStrategy,
    TrendPlanningStrategy,
)


@dataclass(frozen=True, slots=True)
class QueryPlannerConfig:
    """Planner 的资源限制和受控数据源。"""

    source: QuerySource = QuerySource.V_METRIC_VALUES
    max_result_rows: int = MAX_PLAN_ROWS

    def __post_init__(self) -> None:
        if not isinstance(self.source, QuerySource):
            raise TypeError("source must be a QuerySource")
        if (
            not isinstance(self.max_result_rows, int)
            or isinstance(self.max_result_rows, bool)
            or not 1 <= self.max_result_rows <= MAX_PLAN_ROWS
        ):
            raise ValueError(
                f"max_result_rows must be between 1 and {MAX_PLAN_ROWS}"
            )


class QueryPlanner:
    """校验公共前置条件并选择确定性规划策略。"""

    def __init__(
        self,
        catalog: SemanticCatalog,
        config: QueryPlannerConfig | None = None,
    ) -> None:
        if not isinstance(catalog, SemanticCatalog):
            raise TypeError("catalog must be a SemanticCatalog")
        self._catalog = catalog
        self._config = config or QueryPlannerConfig()
        self._strategies = {
            AnalysisType.POINT_VALUE: PointValuePlanningStrategy(),
            AnalysisType.TREND: TrendPlanningStrategy(),
            AnalysisType.RANKING: RankingPlanningStrategy(),
            AnalysisType.CHANGE_AMOUNT: ComparisonCalculationPlanningStrategy(
                shape=QueryShape.CHANGE_AMOUNT,
                calculation_type=CalculationType.CHANGE_AMOUNT,
                output_field=ResultField.CHANGE_AMOUNT,
            ),
            AnalysisType.GROWTH_RATE: ComparisonCalculationPlanningStrategy(
                shape=QueryShape.GROWTH_RATE,
                calculation_type=CalculationType.GROWTH_RATE,
                output_field=ResultField.GROWTH_RATE,
            ),
            AnalysisType.AGGREGATION: AggregationPlanningStrategy(),
        }

    @property
    def catalog(self) -> SemanticCatalog:
        return self._catalog

    @property
    def config(self) -> QueryPlannerConfig:
        return self._config

    def plan(self, intent: QueryIntent) -> QueryPlan:
        if not isinstance(intent, QueryIntent):
            raise TypeError("intent must be a QueryIntent")
        if not intent.is_ready or intent.time is None or intent.analysis is None:
            raise QueryPlanningError(
                QueryPlanningCode.INTENT_NOT_READY,
                "query intent is not ready for planning",
            )
        if self._config.source.value not in self._catalog.allowed_objects:
            raise QueryPlanningError(
                QueryPlanningCode.CATALOG_MISMATCH,
                "planned source is not allowed by the semantic catalog",
            )

        metric_codes = self._resolved_metric_codes(intent)
        organization_codes = self._resolved_organization_codes(intent)
        self._validate_analysis_combination(
            intent,
            metric_codes=metric_codes,
            organization_codes=organization_codes,
        )
        filter_plans = self._plan_filters(intent, metric_codes)

        strategy = self._strategies.get(intent.analysis.analysis_type)
        if strategy is None:
            raise QueryPlanningError(
                QueryPlanningCode.UNSUPPORTED_ANALYSIS,
                "analysis type is not supported by query planner v1",
            )

        return strategy.build(
            PlanningInputs(
                catalog=self._catalog,
                source=self._config.source,
                metric_codes=metric_codes,
                organization_scope=intent.organization_scope,
                organization_codes=organization_codes,
                time=intent.time,
                analysis=intent.analysis,
                filters=filter_plans,
                max_result_rows=self._config.max_result_rows,
            )
        )

    def _resolved_metric_codes(self, intent: QueryIntent) -> tuple[str, ...]:
        codes: list[str] = []
        for reference in intent.metrics:
            if reference.metric_code is None:
                raise QueryPlanningError(
                    QueryPlanningCode.INTENT_NOT_READY,
                    "all metrics must be resolved before planning",
                )
            if self._catalog.get_metric(reference.metric_code) is None:
                raise QueryPlanningError(
                    QueryPlanningCode.CATALOG_MISMATCH,
                    "metric does not exist in the active semantic catalog",
                )
            codes.append(reference.metric_code)
        if not codes:
            raise QueryPlanningError(
                QueryPlanningCode.INTENT_NOT_READY,
                "query plan requires at least one metric",
            )
        return tuple(codes)

    def _resolved_organization_codes(
        self,
        intent: QueryIntent,
    ) -> tuple[str, ...]:
        if intent.organization_scope is OrganizationScope.ALL:
            return ()
        if intent.organization_scope is not OrganizationScope.EXPLICIT:
            raise QueryPlanningError(
                QueryPlanningCode.INTENT_NOT_READY,
                "current organization must be resolved before planning",
            )

        codes: list[str] = []
        for reference in intent.organizations:
            if reference.organization_code is None:
                raise QueryPlanningError(
                    QueryPlanningCode.INTENT_NOT_READY,
                    "all organizations must be resolved before planning",
                )
            if self._catalog.get_organization(reference.organization_code) is None:
                raise QueryPlanningError(
                    QueryPlanningCode.CATALOG_MISMATCH,
                    "organization does not exist in the active semantic catalog",
                )
            codes.append(reference.organization_code)
        if not codes:
            raise QueryPlanningError(
                QueryPlanningCode.INTENT_NOT_READY,
                "explicit query requires at least one organization",
            )
        return tuple(codes)

    def _validate_analysis_combination(
        self,
        intent: QueryIntent,
        *,
        metric_codes: tuple[str, ...],
        organization_codes: tuple[str, ...],
    ) -> None:
        assert intent.analysis is not None
        assert intent.time is not None
        analysis = intent.analysis

        if analysis.analysis_type is AnalysisType.COMPARISON:
            raise QueryPlanningError(
                QueryPlanningCode.UNSUPPORTED_ANALYSIS,
                "generic comparison must specify time, organization, or metric target",
            )
        if (
            analysis.analysis_type is AnalysisType.TREND
            and intent.time.mode is not TimeMode.RANGE
        ):
            raise QueryPlanningError(
                QueryPlanningCode.INVALID_COMBINATION,
                "trend analysis requires a time range",
            )
        if analysis.analysis_type is AnalysisType.RANKING:
            if len(metric_codes) != 1:
                raise QueryPlanningError(
                    QueryPlanningCode.INVALID_COMBINATION,
                    "ranking requires exactly one metric",
                )
            if analysis.top_n is None:
                raise QueryPlanningError(
                    QueryPlanningCode.INTENT_NOT_READY,
                    "ranking limit must be enhanced before planning",
                )
            if (
                intent.organization_scope is OrganizationScope.EXPLICIT
                and len(organization_codes) < 2
            ):
                raise QueryPlanningError(
                    QueryPlanningCode.INVALID_COMBINATION,
                    "ranking requires all organizations or at least two organizations",
                )

        if analysis.analysis_type in {
            AnalysisType.CHANGE_AMOUNT,
            AnalysisType.GROWTH_RATE,
        } and analysis.comparison_type is ComparisonType.CUSTOM_PERIOD:
            raise QueryPlanningError(
                QueryPlanningCode.UNSUPPORTED_ANALYSIS,
                "custom comparison period needs an explicit baseline period",
            )

        if analysis.analysis_type is AnalysisType.GROWTH_RATE:
            unsupported = tuple(
                code
                for code in metric_codes
                if not self._catalog.supports_growth_rate(code)
            )
            if unsupported:
                raise QueryPlanningError(
                    QueryPlanningCode.INVALID_COMBINATION,
                    "one or more metrics do not support growth rate",
                )

        if (
            analysis.analysis_type is AnalysisType.AGGREGATION
            and analysis.aggregation is AggregationFunction.SUM
            and any(
                self._catalog.require_metric(code).is_ratio
                for code in metric_codes
            )
        ):
            raise QueryPlanningError(
                QueryPlanningCode.INVALID_COMBINATION,
                "ratio metrics cannot be summed directly",
            )

    def _plan_filters(
        self,
        intent: QueryIntent,
        metric_codes: tuple[str, ...],
    ) -> tuple[FilterPlan, ...]:
        if intent.filters and (
            len(metric_codes) != 1
            or any(item.metric_code != metric_codes[0] for item in intent.filters)
        ):
            raise QueryPlanningError(
                QueryPlanningCode.CROSS_METRIC_FILTER_UNSUPPORTED,
                "planner v1 only supports filters on the single selected metric",
            )

        plans: list[FilterPlan] = []
        for item in intent.filters:
            definition = self._catalog.require_metric(item.metric_code)
            if item.unit is not None and item.unit != definition.unit:
                raise QueryPlanningError(
                    QueryPlanningCode.UNIT_MISMATCH,
                    "filter unit does not match the metric catalog unit",
                )
            plans.append(
                FilterPlan(
                    metric_code=item.metric_code,
                    operator=item.operator,
                    value=item.value,
                    unit=item.unit,
                )
            )
        return tuple(plans)
