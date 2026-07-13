"""RolePolicy 的完整角色动作矩阵测试。"""

import pytest

from backend.security import (
    Action,
    DecisionCode,
    Principal,
    Role,
    RolePolicy,
)


EXPECTED_ALLOWED_ROLES = {
    Action.SQL_PREVIEW: {Role.ANALYST, Role.ADMIN},
    Action.SQL_EXECUTE: {Role.ANALYST, Role.ADMIN},
    Action.CONVERSATION_READ: set(Role),
    Action.CONVERSATION_WRITE: set(Role),
    Action.CONVERSATION_DELETE: set(Role),
    Action.ADMIN_USERS_READ: {Role.ADMIN},
}


def make_principal(role: Role) -> Principal:
    return Principal(1001, "test-user", role, "ORG_001")


@pytest.mark.parametrize("role", list(Role))
@pytest.mark.parametrize("action", list(Action))
def test_role_permission_matrix(role: Role, action: Action) -> None:
    decision = RolePolicy().decide(make_principal(role), action)
    expected = role in EXPECTED_ALLOWED_ROLES[action]

    assert decision.allowed is expected
    assert decision.code is (
        DecisionCode.ALLOWED if expected else DecisionCode.ROLE_NOT_ALLOWED
    )


def test_unknown_action_is_denied_even_for_admin() -> None:
    decision = RolePolicy().decide(
        make_principal(Role.ADMIN),
        "unknown.action",  # type: ignore[arg-type]
    )
    assert decision.allowed is False
    assert decision.code is DecisionCode.ACTION_NOT_SUPPORTED


def test_principal_must_be_authenticated_type() -> None:
    with pytest.raises(TypeError):
        RolePolicy().decide(
            {"role": "admin"},  # type: ignore[arg-type]
            Action.SQL_EXECUTE,
        )


def test_policy_version_is_propagated() -> None:
    decision = RolePolicy("permission-gateway/test-v2").decide(
        make_principal(Role.ANALYST),
        Action.SQL_EXECUTE,
    )
    assert decision.policy_version == "permission-gateway/test-v2"
