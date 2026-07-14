"""SQL Loop 的资源预算与稳定失败处置策略。"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class LoopFailureKind(str, Enum):
    PERMISSION_DENIED = "permission_denied"
    BUSINESS_AMBIGUITY = "business_ambiguity"
    SQL_POLICY_DENIED = "sql_policy_denied"
    CONTROL_PLANE_UNAVAILABLE = "control_plane_unavailable"
    MODEL_SCHEMA_INVALID = "model_schema_invalid"
    TEMPORARY_DATABASE = "temporary_database"
    EMPTY_RESULT = "empty_result"
    BUSINESS_RESULT_INVALID = "business_result_invalid"
    PLAN_STALLED = "plan_stalled"


class FailureAction(str, Enum):
    STOP = "stop"
    CLARIFY = "clarify"
    REPAIR_MODEL = "repair_model"
    RETRY_STEP = "retry_step"
    REPLAN = "replan"


class LoopPolicy(BaseModel):
    """第一版顺序 Loop 的服务端硬限制，客户端和模型不能覆盖。"""

    model_config = ConfigDict(extra="forbid", frozen=True, validate_default=True)

    max_steps: int = Field(default=6, ge=1, le=12)
    # query_steps 是计划中的不同查询；sql_attempts 还包括一次临时故障重试。
    max_query_steps: int = Field(default=2, ge=1, le=4)
    max_sql_attempts: int = Field(default=3, ge=1, le=5)
    max_model_calls: int = Field(default=3, ge=1, le=5)
    max_model_schema_repairs: int = Field(default=1, ge=0, le=1)
    max_replans: int = Field(default=1, ge=0, le=1)
    max_database_retries: int = Field(default=1, ge=0, le=1)
    max_rows_per_query: int = Field(default=200, ge=1, le=200)
    max_total_result_bytes: int = Field(
        default=1_000_000,
        ge=1,
        le=1_000_000,
    )
    deadline_seconds: float = Field(default=10.0, gt=0, le=30.0)

    @staticmethod
    def action_for(failure: LoopFailureKind) -> FailureAction:
        if not isinstance(failure, LoopFailureKind):
            raise TypeError("failure must be a LoopFailureKind")
        return {
            LoopFailureKind.PERMISSION_DENIED: FailureAction.STOP,
            LoopFailureKind.BUSINESS_AMBIGUITY: FailureAction.CLARIFY,
            LoopFailureKind.SQL_POLICY_DENIED: FailureAction.STOP,
            LoopFailureKind.CONTROL_PLANE_UNAVAILABLE: FailureAction.STOP,
            LoopFailureKind.MODEL_SCHEMA_INVALID: FailureAction.REPAIR_MODEL,
            LoopFailureKind.TEMPORARY_DATABASE: FailureAction.RETRY_STEP,
            LoopFailureKind.EMPTY_RESULT: FailureAction.STOP,
            LoopFailureKind.BUSINESS_RESULT_INVALID: FailureAction.STOP,
            LoopFailureKind.PLAN_STALLED: FailureAction.REPLAN,
        }[failure]

    def can_repair_model(self, repairs_used: int) -> bool:
        return self._within_limit(repairs_used, self.max_model_schema_repairs)

    def can_retry_database(self, retries_used: int) -> bool:
        return self._within_limit(retries_used, self.max_database_retries)

    def can_replan(self, replans_used: int) -> bool:
        return self._within_limit(replans_used, self.max_replans)

    @staticmethod
    def _within_limit(used: int, limit: int) -> bool:
        if not isinstance(used, int) or isinstance(used, bool) or used < 0:
            raise ValueError("used counter must be a non-negative integer")
        return used < limit
