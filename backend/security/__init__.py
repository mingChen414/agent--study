"""权限网关的安全领域模型与组件。"""

# 对外统一从 security 包导出这些类型。
# 后续业务代码只需要写 `from backend.security import Principal`，
# 不需要知道 Principal 实际定义在哪个文件中。
from .models import (
    POLICY_VERSION,
    Action,
    DecisionCode,
    PermissionDecision,
    Principal,
    Role,
    ValidatedQuery,
)
from .role_policy import RolePolicy
from .audit import (
    AuditEvent,
    AuditEventType,
    AuditOutcome,
    AuditService,
    AuditUnavailable,
    AuditWriter,
    SQLiteAuditWriter,
)
from .permission_gateway import (
    GatewayDenied,
    GatewayExecution,
    GatewayPreview,
    PermissionGateway,
)
from .sql_policy import (
    SqlPolicy,
    SqlPolicyCode,
    SqlPolicyConfig,
    SqlPolicyViolation,
)

__all__ = [
    "POLICY_VERSION",
    "Action",
    "DecisionCode",
    "PermissionDecision",
    "Principal",
    "Role",
    "ValidatedQuery",
    "RolePolicy",
    "AuditEvent",
    "AuditEventType",
    "AuditOutcome",
    "AuditService",
    "AuditUnavailable",
    "AuditWriter",
    "SQLiteAuditWriter",
    "GatewayDenied",
    "GatewayExecution",
    "GatewayPreview",
    "PermissionGateway",
    "SqlPolicy",
    "SqlPolicyCode",
    "SqlPolicyConfig",
    "SqlPolicyViolation",
]
