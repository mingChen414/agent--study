"""QueryPlanner 的稳定失败类型。"""

from enum import Enum


class QueryPlanningCode(str, Enum):
    INTENT_NOT_READY = "INTENT_NOT_READY"
    CATALOG_MISMATCH = "CATALOG_MISMATCH"
    UNSUPPORTED_ANALYSIS = "UNSUPPORTED_ANALYSIS"
    INVALID_COMBINATION = "INVALID_COMBINATION"
    CROSS_METRIC_FILTER_UNSUPPORTED = "CROSS_METRIC_FILTER_UNSUPPORTED"
    UNIT_MISMATCH = "UNIT_MISMATCH"


class QueryPlanningError(ValueError):
    """不包含 SQL 或数据库内部信息的规划错误。"""

    def __init__(
        self,
        code: QueryPlanningCode,
        safe_message: str,
    ) -> None:
        if not isinstance(code, QueryPlanningCode):
            raise TypeError("code must be a QueryPlanningCode")
        if not isinstance(safe_message, str) or not safe_message.strip():
            raise ValueError("safe_message must not be empty")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message
