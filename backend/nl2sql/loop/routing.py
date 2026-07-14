"""单条 SQL 与 SQL Loop 之间的确定性能力路由。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class QueryRoute(str, Enum):
    SINGLE_QUERY = "single_query"
    LOOP = "loop"
    NEEDS_CLARIFICATION = "needs_clarification"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class RoutingSignals:
    """由上游解析和单计划探测产生，不能由客户端直接自报。"""

    read_only_supported: bool
    clarification_required: bool
    single_query_plan_available: bool
    requires_cross_step_result: bool

    def __post_init__(self) -> None:
        for value in (
            self.read_only_supported,
            self.clarification_required,
            self.single_query_plan_available,
            self.requires_cross_step_result,
        ):
            if not isinstance(value, bool):
                raise TypeError("routing signals must be bool")


class CapabilityRouter:
    """始终优先单条受控 SQL，只在存在结果依赖时进入 Loop。"""

    def route(self, signals: RoutingSignals) -> QueryRoute:
        if not isinstance(signals, RoutingSignals):
            raise TypeError("signals must be RoutingSignals")
        if not signals.read_only_supported:
            return QueryRoute.UNSUPPORTED
        if signals.clarification_required:
            return QueryRoute.NEEDS_CLARIFICATION
        if signals.single_query_plan_available:
            return QueryRoute.SINGLE_QUERY
        if signals.requires_cross_step_result:
            return QueryRoute.LOOP
        return QueryRoute.UNSUPPORTED
