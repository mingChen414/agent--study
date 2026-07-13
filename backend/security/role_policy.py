"""权限网关的粗粒度 RBAC 角色策略。"""

from types import MappingProxyType
from typing import Final, Mapping

from .models import (
    POLICY_VERSION,
    Action,
    DecisionCode,
    PermissionDecision,
    Principal,
    Role,
)


# 角色必须被明确列入动作规则；没有规则的动作默认拒绝。
_ALLOWED_ROLES: Final[Mapping[Action, frozenset[Role]]] = MappingProxyType(
    {
        Action.SQL_PREVIEW: frozenset({Role.ANALYST, Role.ADMIN}),
        Action.SQL_EXECUTE: frozenset({Role.ANALYST, Role.ADMIN}),
        Action.CONVERSATION_READ: frozenset(Role),
        Action.CONVERSATION_WRITE: frozenset(Role),
        Action.CONVERSATION_DELETE: frozenset(Role),
        Action.ADMIN_USERS_READ: frozenset({Role.ADMIN}),
    }
)


class RolePolicy:
    """根据可信 Principal 的当前角色判断能否发起 Action。

    该类只做粗粒度入口控制，不检查 SQL 内容、数据对象、机构范围或会话
    所有权。角色允许只代表可以进入下一层策略，不代表最终查询一定执行。
    """

    def __init__(self, policy_version: str = POLICY_VERSION) -> None:
        if not isinstance(policy_version, str) or not policy_version.strip():
            raise ValueError("policy_version must not be empty")
        self._policy_version = policy_version

    @property
    def policy_version(self) -> str:
        return self._policy_version

    def decide(
        self,
        principal: Principal,
        action: Action,
    ) -> PermissionDecision:
        """返回稳定、可审计的角色策略决策。"""

        if not isinstance(principal, Principal):
            raise TypeError("principal must be an authenticated Principal")

        if not isinstance(action, Action):
            return PermissionDecision.deny(
                code=DecisionCode.ACTION_NOT_SUPPORTED,
                reason="action is not a supported Action enum value",
                policy_version=self._policy_version,
            )

        allowed_roles = _ALLOWED_ROLES.get(action)
        if allowed_roles is None:
            return PermissionDecision.deny(
                code=DecisionCode.ACTION_NOT_SUPPORTED,
                reason=f"action={action.value} has no role policy",
                policy_version=self._policy_version,
            )

        if principal.role not in allowed_roles:
            return PermissionDecision.deny(
                code=DecisionCode.ROLE_NOT_ALLOWED,
                reason=(
                    f"role={principal.role.value} is not allowed "
                    f"for action={action.value}"
                ),
                policy_version=self._policy_version,
            )

        return PermissionDecision.allow(
            reason=(
                f"role={principal.role.value} is allowed "
                f"for action={action.value}"
            ),
            policy_version=self._policy_version,
        )
