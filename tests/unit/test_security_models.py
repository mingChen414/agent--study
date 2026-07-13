"""Principal、Action 和 PermissionDecision 的纯单元测试。

这些测试不访问数据库、不启动 FastAPI、不调用大模型，验证的只是安全领域
数据对象自身是否可靠。真正的角色权限矩阵会在 RolePolicy 课程中测试。
"""

from dataclasses import FrozenInstanceError

import pytest

from backend.security.models import (
    POLICY_VERSION,
    Action,
    DecisionCode,
    PermissionDecision,
    Principal,
    Role,
)


def make_principal() -> Principal:
    """测试数据工厂：集中构造一个合法身份，减少测试中的重复代码。"""

    return Principal(
        user_id=1001,
        username="alice",
        role=Role.ANALYST,
        organization_id="ORG_001",
    )


def test_principal_contains_authenticated_identity() -> None:
    """合法 Principal 应完整保存服务端确认的最小身份信息。"""

    principal = make_principal()

    assert principal.user_id == 1001
    assert principal.username == "alice"
    assert principal.role is Role.ANALYST
    assert principal.organization_id == "ORG_001"


def test_principal_is_immutable() -> None:
    """认证完成后，普通业务代码不能把 analyst 改成 admin。"""

    principal = make_principal()

    with pytest.raises(FrozenInstanceError):
        principal.role = Role.ADMIN  # type: ignore[misc]


@pytest.mark.parametrize("user_id", [0, -1, True, "1001", None])
def test_principal_rejects_invalid_user_id(user_id: object) -> None:
    """无效、伪造或空用户 ID 不能进入权限网关。"""

    with pytest.raises(ValueError):
        Principal(
            user_id=user_id,  # type: ignore[arg-type]
            username="alice",
            role=Role.ANALYST,
        )


@pytest.mark.parametrize("username", ["", "   ", None])
def test_principal_rejects_empty_username(username: object) -> None:
    """空用户名代表身份上下文不完整，应在入口立即失败。"""

    with pytest.raises(ValueError):
        Principal(
            user_id=1001,
            username=username,  # type: ignore[arg-type]
            role=Role.ANALYST,
        )


def test_principal_requires_role_enum() -> None:
    """运行时也必须拒绝未经解析的任意角色字符串。"""

    with pytest.raises(TypeError):
        Principal(
            user_id=1001,
            username="alice",
            role="analyst",  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    ("action", "expected_value"),
    [
        (Action.SQL_PREVIEW, "sql_agent.preview"),
        (Action.SQL_EXECUTE, "sql_agent.execute"),
        (Action.CONVERSATION_READ, "conversation.read"),
        (Action.ADMIN_USERS_READ, "admin.users.read"),
    ],
)
def test_action_has_stable_string_value(
    action: Action,
    expected_value: str,
) -> None:
    """动作值是 API 与审计契约，重构时不能无意改变。"""

    assert action.value == expected_value


def test_allow_decision_is_consistent() -> None:
    """allow 工厂应产生字段一致且带策略版本的允许结果。"""

    decision = PermissionDecision.allow(
        reason="analyst role matched sql execute policy"
    )

    assert decision.allowed is True
    assert decision.code is DecisionCode.ALLOWED
    assert decision.policy_version == POLICY_VERSION


def test_deny_decision_contains_machine_readable_code() -> None:
    """拒绝结果必须同时带布尔值和稳定的机器原因码。"""

    decision = PermissionDecision.deny(
        code=DecisionCode.ROLE_NOT_ALLOWED,
        reason="user role cannot execute SQL",
    )

    assert decision.allowed is False
    assert decision.code is DecisionCode.ROLE_NOT_ALLOWED


def test_allowed_decision_cannot_use_denial_code() -> None:
    """禁止创建“允许，但原因码表示拒绝”的矛盾对象。"""

    with pytest.raises(ValueError):
        PermissionDecision(
            allowed=True,
            code=DecisionCode.ROLE_NOT_ALLOWED,
            reason="inconsistent decision",
        )


def test_denied_decision_cannot_use_allowed_code() -> None:
    """禁止创建“拒绝，但原因码是 ALLOWED”的矛盾对象。"""

    with pytest.raises(ValueError):
        PermissionDecision(
            allowed=False,
            code=DecisionCode.ALLOWED,
            reason="inconsistent decision",
        )


def test_deny_factory_rejects_allowed_code() -> None:
    """deny 工厂本身也应阻止调用方误传 ALLOWED。"""

    with pytest.raises(ValueError):
        PermissionDecision.deny(
            code=DecisionCode.ALLOWED,
            reason="invalid deny code",
        )
