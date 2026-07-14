"""SQL Loop 计划预检的稳定错误类型。"""

from enum import Enum


class LoopPlanCode(str, Enum):
    CATALOG_MISMATCH = "CATALOG_MISMATCH"
    TOO_MANY_STEPS = "TOO_MANY_STEPS"
    TOO_MANY_QUERIES = "TOO_MANY_QUERIES"
    DUPLICATE_STEP_ID = "DUPLICATE_STEP_ID"
    FINAL_STEP_NOT_FOUND = "FINAL_STEP_NOT_FOUND"
    FINAL_STEP_NOT_ANSWER = "FINAL_STEP_NOT_ANSWER"
    MULTIPLE_ANSWER_STEPS = "MULTIPLE_ANSWER_STEPS"
    UNKNOWN_DEPENDENCY = "UNKNOWN_DEPENDENCY"
    SELF_DEPENDENCY = "SELF_DEPENDENCY"
    CYCLIC_DEPENDENCY = "CYCLIC_DEPENDENCY"
    UNUSED_STEP = "UNUSED_STEP"
    BINDING_SOURCE_NOT_DEPENDENCY = "BINDING_SOURCE_NOT_DEPENDENCY"
    BINDING_FIELD_NOT_FOUND = "BINDING_FIELD_NOT_FOUND"
    INVALID_QUERY_INTENT = "INVALID_QUERY_INTENT"
    INVALID_OPERATION = "INVALID_OPERATION"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    TYPE_MISMATCH = "TYPE_MISMATCH"
    UNIT_MISMATCH = "UNIT_MISMATCH"


class LoopPlanError(RuntimeError):
    def __init__(
        self,
        code: LoopPlanCode,
        safe_message: str,
        *,
        step_id: str | None = None,
    ) -> None:
        if not isinstance(code, LoopPlanCode):
            raise TypeError("code must be a LoopPlanCode")
        if not isinstance(safe_message, str) or not safe_message.strip():
            raise ValueError("safe_message must not be empty")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message
        self.step_id = step_id
