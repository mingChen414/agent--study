"""QueryPlanner 与 SqlGenerator 之间的严格逻辑计划契约。

这些对象只描述查什么、怎样选时间、怎样计算和排序，不允许保存 SQL 片段。
SqlGenerator 必须仅根据这些枚举和结构生成参数化 SQL。
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from backend.nl2sql.models import (
    AggregationFunction,
    ComparisonType,
    FilterOperator,
    OrganizationScope,
)


QUERY_PLAN_SCHEMA_VERSION = "query-plan/v1"
MAX_PLAN_ROWS = 200

MetricCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^ZB\d{3}$"),
]
OrganizationCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^ORG\d{3}$"),
]
NonEmptyText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]


class PlanModel(BaseModel):
    """所有计划对象共享不可变、禁止额外字段的配置。"""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_default=True,
        str_strip_whitespace=True,
    )


class QuerySource(str, Enum):
    V_METRIC_VALUES = "v_metric_values"


class QueryShape(str, Enum):
    POINT_VALUE = "point_value"
    TREND = "trend"
    RANKING = "ranking"
    CHANGE_AMOUNT = "change_amount"
    GROWTH_RATE = "growth_rate"
    AGGREGATION = "aggregation"


class TimeAccessMode(str, Enum):
    EXACT = "exact"
    RANGE = "range"
    LATEST = "latest"
    LATEST_IN_RANGE = "latest_in_range"


class CalculationType(str, Enum):
    VALUE = "value"
    CHANGE_AMOUNT = "change_amount"
    GROWTH_RATE = "growth_rate"
    AGGREGATION = "aggregation"


class ResultField(str, Enum):
    DATA_DATE = "data_date"
    ORGANIZATION_CODE = "organization_code"
    ORGANIZATION_NAME = "organization_name"
    METRIC_CODE = "metric_code"
    METRIC_NAME = "metric_name"
    UNIT = "unit"
    METRIC_VALUE = "metric_value"
    CURRENT_VALUE = "current_value"
    BASELINE_VALUE = "baseline_value"
    CHANGE_AMOUNT = "change_amount"
    GROWTH_RATE = "growth_rate"
    AGGREGATE_VALUE = "aggregate_value"
    RANK = "rank"


class SortDirection(str, Enum):
    ASC = "asc"
    DESC = "desc"


class TimePlan(PlanModel):
    """查询如何从事实表选择当前数据日期。"""

    access_mode: TimeAccessMode
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def dates_match_access_mode(self) -> "TimePlan":
        if self.access_mode is TimeAccessMode.LATEST:
            if self.start_date is not None or self.end_date is not None:
                raise ValueError("latest time plan must not contain dates")
            return self

        if self.start_date is None or self.end_date is None:
            raise ValueError("non-latest time plan requires start and end dates")
        if self.start_date > self.end_date:
            raise ValueError("time plan start_date must not be after end_date")
        if (
            self.access_mode is TimeAccessMode.EXACT
            and self.start_date != self.end_date
        ):
            raise ValueError("exact time plan requires equal dates")
        if (
            self.access_mode is TimeAccessMode.RANGE
            and self.start_date == self.end_date
        ):
            raise ValueError("range time plan requires different dates")
        return self


class CalculationPlan(PlanModel):
    """查询值需要执行的业务计算。"""

    calculation_type: CalculationType
    comparison_type: ComparisonType | None = None
    aggregation: AggregationFunction | None = None

    @model_validator(mode="after")
    def calculation_options_are_consistent(self) -> "CalculationPlan":
        is_comparison = self.calculation_type in {
            CalculationType.CHANGE_AMOUNT,
            CalculationType.GROWTH_RATE,
        }
        if is_comparison:
            if (
                self.comparison_type is None
                or self.comparison_type is ComparisonType.NONE
            ):
                raise ValueError(
                    "change or growth calculation requires comparison_type"
                )
        elif self.comparison_type is not None:
            raise ValueError(
                "comparison_type only belongs to change or growth calculation"
            )

        is_aggregation = (
            self.calculation_type is CalculationType.AGGREGATION
        )
        if is_aggregation != (self.aggregation is not None):
            raise ValueError(
                "aggregation function is required only for aggregation"
            )
        return self


class FilterPlan(PlanModel):
    """可以安全转换成参数化谓词的主指标筛选。"""

    metric_code: MetricCode
    operator: FilterOperator
    value: Decimal
    unit: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=20),
    ] = None

    @field_validator("value")
    @classmethod
    def value_is_finite(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("filter value must be finite")
        return value


class OrderPlan(PlanModel):
    field: ResultField
    direction: SortDirection


class QueryPlan(PlanModel):
    """一次完整、可审计且与 SQL 语法无关的逻辑查询计划。"""

    schema_version: Literal["query-plan/v1"] = QUERY_PLAN_SCHEMA_VERSION
    catalog_version: NonEmptyText
    source: QuerySource = QuerySource.V_METRIC_VALUES
    shape: QueryShape

    metric_codes: tuple[MetricCode, ...] = Field(min_length=1, max_length=10)
    organization_scope: OrganizationScope
    organization_codes: tuple[OrganizationCode, ...] = Field(
        default_factory=tuple,
        max_length=50,
    )
    time: TimePlan
    calculation: CalculationPlan
    filters: tuple[FilterPlan, ...] = Field(default_factory=tuple, max_length=10)

    result_fields: tuple[ResultField, ...] = Field(min_length=1, max_length=20)
    group_by: tuple[ResultField, ...] = Field(default_factory=tuple, max_length=10)
    order_by: tuple[OrderPlan, ...] = Field(default_factory=tuple, max_length=10)
    limit: int = Field(ge=1, le=MAX_PLAN_ROWS)

    @field_validator(
        "metric_codes",
        "organization_codes",
        "filters",
        "result_fields",
        "group_by",
        "order_by",
    )
    @classmethod
    def tuple_values_are_unique(cls, value: tuple):
        if len(value) != len(set(value)):
            raise ValueError("query plan tuples must not contain duplicates")
        return value

    @model_validator(mode="after")
    def plan_state_is_consistent(self) -> "QueryPlan":
        if self.organization_scope is OrganizationScope.EXPLICIT:
            if not self.organization_codes:
                raise ValueError(
                    "explicit organization scope requires organization_codes"
                )
        elif self.organization_scope is OrganizationScope.ALL:
            if self.organization_codes:
                raise ValueError(
                    "all organization scope must not contain organization_codes"
                )
        else:
            raise ValueError(
                "current organization scope must be resolved before planning"
            )

        expected_calculation = {
            QueryShape.POINT_VALUE: CalculationType.VALUE,
            QueryShape.TREND: CalculationType.VALUE,
            QueryShape.RANKING: CalculationType.VALUE,
            QueryShape.CHANGE_AMOUNT: CalculationType.CHANGE_AMOUNT,
            QueryShape.GROWTH_RATE: CalculationType.GROWTH_RATE,
            QueryShape.AGGREGATION: CalculationType.AGGREGATION,
        }[self.shape]
        if self.calculation.calculation_type is not expected_calculation:
            raise ValueError("query shape and calculation type disagree")

        if self.shape is QueryShape.TREND:
            if self.time.access_mode is not TimeAccessMode.RANGE:
                raise ValueError("trend plan requires range time access")
        elif self.time.access_mode is TimeAccessMode.RANGE:
            raise ValueError(
                "range time access is reserved for trend plans"
            )

        if self.shape is QueryShape.RANKING:
            if len(self.metric_codes) != 1:
                raise ValueError("ranking plan requires exactly one metric")
            if not self.order_by or self.order_by[0].field is not ResultField.METRIC_VALUE:
                raise ValueError("ranking plan must order by metric_value")
            if ResultField.RANK not in self.result_fields:
                raise ValueError("ranking plan must return rank")

        order_fields = tuple(item.field for item in self.order_by)
        if len(order_fields) != len(set(order_fields)):
            raise ValueError("order_by must not repeat a result field")

        if not set(self.group_by).issubset(set(self.result_fields)):
            raise ValueError("group_by fields must be returned result fields")
        return self
