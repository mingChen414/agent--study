"""SqlGenerator 的稳定失败类型。"""

from enum import Enum


class SqlGenerationCode(str, Enum):
    INVALID_PLAN = "INVALID_PLAN"
    UNSUPPORTED_SHAPE = "UNSUPPORTED_SHAPE"
    TEMPLATE_ERROR = "TEMPLATE_ERROR"


class SqlGenerationError(ValueError):
    def __init__(
        self,
        code: SqlGenerationCode,
        safe_message: str,
    ) -> None:
        if not isinstance(code, SqlGenerationCode):
            raise TypeError("code must be a SqlGenerationCode")
        if not isinstance(safe_message, str) or not safe_message.strip():
            raise ValueError("safe_message must not be empty")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message
