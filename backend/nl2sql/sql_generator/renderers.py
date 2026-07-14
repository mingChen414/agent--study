"""QueryShape 对应的受控 SQLite SQL 渲染器。

所有标识符和运算符都来自本文件中的封闭映射；QueryPlan 中的业务值只会
进入 ``params``。唯一直接写入 SQL 的动态数字是已由 QueryPlan 限制在
1..200 的 LIMIT，因为当前 SqlPolicy 要求 LIMIT 使用整数文字量。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Protocol

from backend.nl2sql.models import AggregationFunction, ComparisonType, FilterOperator
from backend.nl2sql.query_planner import (
    QueryPlan,
    QueryShape,
    ResultField,
    SortDirection,
    TimeAccessMode,
)

from .contracts import GeneratedQuery
from .errors import SqlGenerationCode, SqlGenerationError


SOURCE_SQL = {
    "v_metric_values": "v_metric_values",
}

BASE_COLUMNS = (
    "data_date",
    "organization_code",
    "organization_name",
    "metric_code",
    "metric_name",
    "unit",
    "metric_value",
)

BASE_RESULT_FIELDS = frozenset(
    {
        ResultField.DATA_DATE,
        ResultField.ORGANIZATION_CODE,
        ResultField.ORGANIZATION_NAME,
        ResultField.METRIC_CODE,
        ResultField.METRIC_NAME,
        ResultField.UNIT,
        ResultField.METRIC_VALUE,
    }
)

FILTER_OPERATORS = {
    FilterOperator.GT: ">",
    FilterOperator.GTE: ">=",
    FilterOperator.LT: "<",
    FilterOperator.LTE: "<=",
    FilterOperator.EQ: "=",
    FilterOperator.NE: "!=",
}

SORT_DIRECTIONS = {
    SortDirection.ASC: "ASC",
    SortDirection.DESC: "DESC",
}

AGGREGATION_SQL = {
    AggregationFunction.AVG: "AVG",
    AggregationFunction.SUM: "SUM",
    AggregationFunction.MIN: "MIN",
    AggregationFunction.MAX: "MAX",
    AggregationFunction.COUNT: "COUNT",
}

BASELINE_DATE_SQL = {
    ComparisonType.YEAR_START: "date(c.data_date, 'start of year')",
    ComparisonType.PREVIOUS_MONTH: "date(c.data_date, '-1 month')",
    ComparisonType.PREVIOUS_QUARTER: "date(c.data_date, '-3 months')",
    ComparisonType.YEAR_OVER_YEAR: "date(c.data_date, '-1 year')",
}


class SqlRenderer(Protocol):
    def render(self, plan: QueryPlan) -> GeneratedQuery:
        ...


def _column_projection(alias: str) -> str:
    return ",\n            ".join(
        f"{alias}.{column} AS {column}" for column in BASE_COLUMNS
    )


def _placeholders(count: int) -> str:
    if count <= 0:
        raise SqlGenerationError(
            SqlGenerationCode.INVALID_PLAN,
            "query selection requires at least one value",
        )
    return ", ".join("?" for _ in range(count))


def _sqlite_parameter(value: object) -> object:
    # SQLite 的 Python 驱动不直接支持 Decimal；事实表使用 REAL，因此这里
    # 在参数边界显式转换，不把数值拼进 SQL 文本。
    if isinstance(value, Decimal):
        return float(value)
    return value


def _build_common_ctes(
    plan: QueryPlan,
) -> tuple[str, tuple[object, ...]]:
    source = SOURCE_SQL.get(plan.source.value)
    if source is None:
        raise SqlGenerationError(
            SqlGenerationCode.INVALID_PLAN,
            "query plan source is not supported",
        )

    where_parts = [
        f"v.metric_code IN ({_placeholders(len(plan.metric_codes))})"
    ]
    params: list[object] = list(plan.metric_codes)

    if plan.organization_codes:
        where_parts.append(
            "v.organization_code IN "
            f"({_placeholders(len(plan.organization_codes))})"
        )
        params.extend(plan.organization_codes)

    if plan.time.access_mode is TimeAccessMode.EXACT:
        assert plan.time.start_date is not None
        where_parts.append("v.data_date = ?")
        params.append(plan.time.start_date.isoformat())
    elif plan.time.access_mode in {
        TimeAccessMode.RANGE,
        TimeAccessMode.LATEST_IN_RANGE,
    }:
        assert plan.time.start_date is not None
        assert plan.time.end_date is not None
        where_parts.append("v.data_date BETWEEN ? AND ?")
        params.extend(
            (
                plan.time.start_date.isoformat(),
                plan.time.end_date.isoformat(),
            )
        )

    scoped = f"""scoped AS (
        SELECT
            {_column_projection("v")}
        FROM {source} AS v
        WHERE {" AND ".join(where_parts)}
    )"""

    if plan.time.access_mode in {
        TimeAccessMode.LATEST,
        TimeAccessMode.LATEST_IN_RANGE,
    }:
        current_where = (
            "WHERE s.data_date = "
            "(SELECT MAX(m.data_date) FROM scoped AS m)"
        )
    else:
        current_where = ""

    current_rows = f"""current_rows AS (
        SELECT
            {_column_projection("s")}
        FROM scoped AS s
        {current_where}
    )"""

    filter_parts: list[str] = []
    for item in plan.filters:
        operator = FILTER_OPERATORS[item.operator]
        filter_parts.append(f"c.metric_value {operator} ?")
        params.append(_sqlite_parameter(item.value))
    filter_where = (
        "WHERE " + " AND ".join(filter_parts) if filter_parts else ""
    )
    filtered_current = f"""filtered_current AS (
        SELECT
            {_column_projection("c")}
        FROM current_rows AS c
        {filter_where}
    )"""

    return ",\n    ".join((scoped, current_rows, filtered_current)), tuple(params)


def _base_select_fields(
    fields: tuple[ResultField, ...],
    alias: str,
) -> str:
    if not set(fields).issubset(BASE_RESULT_FIELDS):
        raise SqlGenerationError(
            SqlGenerationCode.INVALID_PLAN,
            "query shape contains unsupported result fields",
        )
    return ",\n    ".join(
        f"{alias}.{field.value} AS {field.value}" for field in fields
    )


def _order_sql(plan: QueryPlan, alias: str) -> str:
    if not plan.order_by:
        return ""
    terms = ", ".join(
        f"{alias}.{item.field.value} {SORT_DIRECTIONS[item.direction]}"
        for item in plan.order_by
    )
    return "ORDER BY " + terms


class ValueSqlRenderer:
    """当前值与趋势共享事实行输出模板。"""

    def render(self, plan: QueryPlan) -> GeneratedQuery:
        if plan.shape not in {QueryShape.POINT_VALUE, QueryShape.TREND}:
            raise SqlGenerationError(
                SqlGenerationCode.INVALID_PLAN,
                "value renderer received an incompatible query shape",
            )
        ctes, params = _build_common_ctes(plan)
        sql = f"""WITH
    {ctes}
SELECT
    {_base_select_fields(plan.result_fields, "c")}
FROM filtered_current AS c
{_order_sql(plan, "c")}
LIMIT {plan.limit}"""
        return GeneratedQuery(sql=sql, params=params)


class RankingSqlRenderer:
    def render(self, plan: QueryPlan) -> GeneratedQuery:
        if plan.shape is not QueryShape.RANKING:
            raise SqlGenerationError(
                SqlGenerationCode.INVALID_PLAN,
                "ranking renderer received an incompatible query shape",
            )
        ctes, params = _build_common_ctes(plan)
        rank_order = ", ".join(
            f"c.{item.field.value} {SORT_DIRECTIONS[item.direction]}"
            for item in plan.order_by
        )
        fields: list[str] = []
        for field in plan.result_fields:
            if field is ResultField.RANK:
                fields.append(
                    f"RANK() OVER (ORDER BY {rank_order}) AS rank"
                )
            elif field in BASE_RESULT_FIELDS:
                fields.append(f"c.{field.value} AS {field.value}")
            else:
                raise SqlGenerationError(
                    SqlGenerationCode.INVALID_PLAN,
                    "ranking plan contains unsupported result fields",
                )
        sql = f"""WITH
    {ctes}
SELECT
    {",\n    ".join(fields)}
FROM filtered_current AS c
ORDER BY {rank_order}
LIMIT {plan.limit}"""
        return GeneratedQuery(sql=sql, params=params)


class AggregationSqlRenderer:
    def render(self, plan: QueryPlan) -> GeneratedQuery:
        if plan.shape is not QueryShape.AGGREGATION:
            raise SqlGenerationError(
                SqlGenerationCode.INVALID_PLAN,
                "aggregation renderer received an incompatible query shape",
            )
        aggregation = plan.calculation.aggregation
        if aggregation is None:
            raise SqlGenerationError(
                SqlGenerationCode.INVALID_PLAN,
                "aggregation plan is missing its function",
            )
        function = AGGREGATION_SQL[aggregation]
        fields: list[str] = []
        for field in plan.result_fields:
            if field is ResultField.AGGREGATE_VALUE:
                fields.append(
                    f"{function}(c.metric_value) AS aggregate_value"
                )
            elif field in BASE_RESULT_FIELDS:
                fields.append(f"c.{field.value} AS {field.value}")
            else:
                raise SqlGenerationError(
                    SqlGenerationCode.INVALID_PLAN,
                    "aggregation plan contains unsupported result fields",
                )
        group_by = ", ".join(
            f"c.{field.value}" for field in plan.group_by
        )
        ctes, params = _build_common_ctes(plan)
        sql = f"""WITH
    {ctes}
SELECT
    {",\n    ".join(fields)}
FROM filtered_current AS c
GROUP BY {group_by}
{_order_sql(plan, "c")}
LIMIT {plan.limit}"""
        return GeneratedQuery(sql=sql, params=params)


class ComparisonSqlRenderer:
    """增量和增长率使用当前行与相对基准日期事实行连接。"""

    _FIELDS = frozenset(
        {
            ResultField.DATA_DATE,
            ResultField.ORGANIZATION_CODE,
            ResultField.ORGANIZATION_NAME,
            ResultField.METRIC_CODE,
            ResultField.METRIC_NAME,
            ResultField.UNIT,
            ResultField.CURRENT_VALUE,
            ResultField.BASELINE_VALUE,
            ResultField.CHANGE_AMOUNT,
            ResultField.GROWTH_RATE,
        }
    )

    def render(self, plan: QueryPlan) -> GeneratedQuery:
        if plan.shape not in {
            QueryShape.CHANGE_AMOUNT,
            QueryShape.GROWTH_RATE,
        }:
            raise SqlGenerationError(
                SqlGenerationCode.INVALID_PLAN,
                "comparison renderer received an incompatible query shape",
            )
        comparison_type = plan.calculation.comparison_type
        baseline_date = BASELINE_DATE_SQL.get(comparison_type)
        if baseline_date is None:
            raise SqlGenerationError(
                SqlGenerationCode.INVALID_PLAN,
                "comparison plan has no supported baseline date rule",
            )
        if not set(plan.result_fields).issubset(self._FIELDS):
            raise SqlGenerationError(
                SqlGenerationCode.INVALID_PLAN,
                "comparison plan contains unsupported result fields",
            )

        common_ctes, params = _build_common_ctes(plan)
        comparison_rows = f"""comparison_rows AS (
        SELECT
            c.data_date AS data_date,
            c.organization_code AS organization_code,
            c.organization_name AS organization_name,
            c.metric_code AS metric_code,
            c.metric_name AS metric_name,
            c.unit AS unit,
            c.metric_value AS current_value,
            b.metric_value AS baseline_value
        FROM filtered_current AS c
        LEFT JOIN v_metric_values AS b
            ON b.metric_code = c.metric_code
            AND b.organization_code = c.organization_code
            AND b.data_date = {baseline_date}
    )"""

        fields: list[str] = []
        for field in plan.result_fields:
            if field is ResultField.CHANGE_AMOUNT:
                fields.append(
                    "x.current_value - x.baseline_value AS change_amount"
                )
            elif field is ResultField.GROWTH_RATE:
                fields.append(
                    "(x.current_value - x.baseline_value) * 100.0 "
                    "/ NULLIF(x.baseline_value, 0) AS growth_rate"
                )
            else:
                fields.append(f"x.{field.value} AS {field.value}")

        sql = f"""WITH
    {common_ctes},
    {comparison_rows}
SELECT
    {",\n    ".join(fields)}
FROM comparison_rows AS x
{_order_sql(plan, "x")}
LIMIT {plan.limit}"""
        return GeneratedQuery(sql=sql, params=params)
