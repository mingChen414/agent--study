"""QueryPlan 到参数化 SQLite SQL 的总分派入口。"""

from backend.nl2sql.query_planner import QueryPlan, QueryShape

from .contracts import GeneratedQuery
from .errors import SqlGenerationCode, SqlGenerationError
from .renderers import (
    AggregationSqlRenderer,
    ComparisonSqlRenderer,
    RankingSqlRenderer,
    ValueSqlRenderer,
)


class SqlGenerator:
    """按 QueryShape 选择固定渲染器，不进行新的业务语义判断。"""

    def __init__(self) -> None:
        value_renderer = ValueSqlRenderer()
        comparison_renderer = ComparisonSqlRenderer()
        self._renderers = {
            QueryShape.POINT_VALUE: value_renderer,
            QueryShape.TREND: value_renderer,
            QueryShape.RANKING: RankingSqlRenderer(),
            QueryShape.CHANGE_AMOUNT: comparison_renderer,
            QueryShape.GROWTH_RATE: comparison_renderer,
            QueryShape.AGGREGATION: AggregationSqlRenderer(),
        }

    def generate(self, plan: QueryPlan) -> GeneratedQuery:
        if not isinstance(plan, QueryPlan):
            raise TypeError("plan must be a QueryPlan")
        renderer = self._renderers.get(plan.shape)
        if renderer is None:
            raise SqlGenerationError(
                SqlGenerationCode.UNSUPPORTED_SHAPE,
                "query shape is not supported by SQL generator v1",
            )
        return renderer.render(plan)
