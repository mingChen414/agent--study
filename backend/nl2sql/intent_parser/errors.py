"""IntentParser 对上层暴露的稳定错误类型。"""

from enum import Enum


class IntentParseCode(str, Enum):
    """调用方可以安全分支处理的解析错误码。"""

    INPUT_INVALID = "INPUT_INVALID"
    CONFIGURATION_ERROR = "CONFIGURATION_ERROR"
    UPSTREAM_TIMEOUT = "UPSTREAM_TIMEOUT"
    UPSTREAM_UNAVAILABLE = "UPSTREAM_UNAVAILABLE"
    UPSTREAM_REJECTED = "UPSTREAM_REJECTED"
    RESPONSE_INVALID = "RESPONSE_INVALID"


class IntentParseError(RuntimeError):
    """不向普通调用者泄漏模型原始响应的安全异常。"""

    def __init__(
        self,
        code: IntentParseCode,
        safe_message: str,
        *,
        retryable: bool = False,
    ) -> None:
        if not isinstance(code, IntentParseCode):
            raise TypeError("code must be an IntentParseCode")
        if not isinstance(safe_message, str) or not safe_message.strip():
            raise ValueError("safe_message must not be empty")
        if not isinstance(retryable, bool):
            raise TypeError("retryable must be bool")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message
        self.retryable = retryable
