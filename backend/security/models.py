"""Permission Gateway 的核心安全数据模型。

本模块只负责定义“安全领域中的数据语言”：

* Principal：经过服务端认证的主体是谁；
* Action：主体想执行什么动作；
* PermissionDecision：权限策略最终允许还是拒绝。

这里刻意不访问数据库、不依赖 FastAPI，也不执行 SQL。这样这些对象可以
被 API、Agent 工具和测试共同复用，并且能用纯单元测试验证。
"""

from dataclasses import dataclass
from enum import Enum
from typing import Final


# 策略版本会进入权限决策和审计日志。
# 当角色矩阵或权限规则变化时，应提升该版本，便于事后还原当时使用的规则。
POLICY_VERSION: Final[str] = "permission-gateway/v1"


class Role(str, Enum):
    """当前项目已有的角色。

    这些角色用于兼容现有教学项目，并不代表最终的银行岗位模型。
    使用枚举而不是散落的字符串，可以避免把 ``analyst`` 拼错后静默失效。

    注意：Role 只描述身份事实，不在这里决定权限。诸如“analyst 能否查询”
    的规则将在下一阶段的 RolePolicy 中实现。
    """

    USER = "user"
    ANALYST = "analyst"
    TRADER = "trader"
    ADMIN = "admin"


class Action(str, Enum):
    """后端能够识别的受控动作。

    Action 是 API、策略和审计日志之间的稳定契约。业务代码应使用枚举成员，
    不要自行创造 ``run_sql``、``execute_query`` 等含义相近但不一致的字符串。
    """

    # 预览 SQL 只展示技术信息，不访问真实数据；它和真正执行是两个动作。
    SQL_PREVIEW = "sql_agent.preview"
    SQL_EXECUTE = "sql_agent.execute"

    # 会话动作分开定义，后续可以独立判断会话所有权。
    CONVERSATION_READ = "conversation.read"
    CONVERSATION_WRITE = "conversation.write"
    CONVERSATION_DELETE = "conversation.delete"

    # 管理面动作与 SQL 数据面动作分离；admin 也不会因此自动获得写 SQL 权限。
    ADMIN_USERS_READ = "admin.users.read"


class DecisionCode(str, Enum):
    """权限决策的机器可读结果码。

    ``allowed`` 适合程序做分支判断，``DecisionCode`` 则说明为什么允许或拒绝。
    稳定的结果码可以被 API、测试、审计和告警共同使用。
    """

    ALLOWED = "ALLOWED"

    ROLE_NOT_ALLOWED = "ROLE_NOT_ALLOWED"
    ACTION_NOT_SUPPORTED = "ACTION_NOT_SUPPORTED"
    RESOURCE_NOT_ALLOWED = "RESOURCE_NOT_ALLOWED"
    SQL_POLICY_DENIED = "SQL_POLICY_DENIED"

    # 关键安全组件不可用时必须拒绝，而不是绕过检查继续运行。
    POLICY_UNAVAILABLE = "POLICY_UNAVAILABLE"
    AUDIT_UNAVAILABLE = "AUDIT_UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class Principal:
    """经过服务端认证的不可变用户身份。

    Principal 相当于权限系统中的“身份证”。它只保存网关做判断所需的最小
    身份信息，不保存密码、Token，也不接受客户端自报的权限列表。

    ``frozen=True`` 防止身份建立后被普通业务代码改成 admin；``slots=True``
    防止运行时随意增加未定义字段。这些约束用于减少编程错误，真正的身份
    可信来源仍然必须是后续接入的服务端认证逻辑。
    """

    user_id: int
    username: str
    role: Role
    organization_id: str | None = None

    def __post_init__(self) -> None:
        """对象创建时立即拒绝不完整或类型错误的身份数据。"""

        # bool 是 Python 中 int 的子类，因此要显式排除 True/False。
        if (
            not isinstance(self.user_id, int)
            or isinstance(self.user_id, bool)
            or self.user_id <= 0
        ):
            raise ValueError("user_id must be a positive integer")

        if not isinstance(self.username, str) or not self.username.strip():
            raise ValueError("username must not be empty")

        # Python 类型注解本身不会在运行时强制检查，所以这里再做一次保护。
        if not isinstance(self.role, Role):
            raise TypeError("role must be a Role enum value")

        if self.organization_id is not None and (
            not isinstance(self.organization_id, str)
            or not self.organization_id.strip()
        ):
            raise ValueError(
                "organization_id must be None or a non-empty string"
            )


@dataclass(frozen=True, slots=True)
class PermissionDecision:
    """一次权限判断的不可变结果。

    ``allowed`` 给程序做快速分支；``code`` 给 API、测试和告警识别原因；
    ``reason`` 给开发者和审计人员理解命中的规则。reason 属于内部信息，
    后续不能未经处理就原样展示给普通用户。
    """

    allowed: bool
    code: DecisionCode
    reason: str
    policy_version: str = POLICY_VERSION

    def __post_init__(self) -> None:
        """维护对象不变量，禁止产生自相矛盾的决策。"""

        if not isinstance(self.allowed, bool):
            raise TypeError("allowed must be bool")

        if not isinstance(self.code, DecisionCode):
            raise TypeError("code must be a DecisionCode enum value")

        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("reason must not be empty")

        if (
            not isinstance(self.policy_version, str)
            or not self.policy_version.strip()
        ):
            raise ValueError("policy_version must not be empty")

        # “允许”只能配 ALLOWED；拒绝必须携带明确的拒绝原因码。
        if self.allowed and self.code is not DecisionCode.ALLOWED:
            raise ValueError(
                "an allowed decision must use DecisionCode.ALLOWED"
            )

        if not self.allowed and self.code is DecisionCode.ALLOWED:
            raise ValueError(
                "a denied decision cannot use DecisionCode.ALLOWED"
            )

    @classmethod
    def allow(
        cls,
        *,
        reason: str,
        policy_version: str = POLICY_VERSION,
    ) -> "PermissionDecision":
        """创建允许决策，避免调用方手工组合出矛盾字段。"""

        return cls(
            allowed=True,
            code=DecisionCode.ALLOWED,
            reason=reason,
            policy_version=policy_version,
        )

    @classmethod
    def deny(
        cls,
        *,
        code: DecisionCode,
        reason: str,
        policy_version: str = POLICY_VERSION,
    ) -> "PermissionDecision":
        """创建拒绝决策，并要求调用方给出具体的拒绝原因码。"""

        if code is DecisionCode.ALLOWED:
            raise ValueError("deny() cannot use DecisionCode.ALLOWED")

        return cls(
            allowed=False,
            code=code,
            reason=reason,
            policy_version=policy_version,
        )


@dataclass(frozen=True, slots=True)
class ValidatedQuery:
    """SqlPolicy 校验成功后交给只读执行器的不可变查询契约。

    这个类型只证明上游声称已经完成策略校验；执行器仍会使用只读连接和
    SQLite authorizer 做第二次防御，不能因为收到该对象就完全信任 SQL。
    """

    normalized_sql: str
    tables: tuple[str, ...]
    columns: tuple[str, ...]
    functions: tuple[str, ...]
    parameter_count: int
    effective_limit: int
    sql_fingerprint: str
    policy_version: str = POLICY_VERSION

    def __post_init__(self) -> None:
        """检查跨组件传递所需的基本结构，不在这里重复解析 SQL。"""

        if not isinstance(self.normalized_sql, str) or not self.normalized_sql.strip():
            raise ValueError("normalized_sql must not be empty")

        if not isinstance(self.parameter_count, int) or self.parameter_count < 0:
            raise ValueError("parameter_count must be a non-negative integer")

        if not isinstance(self.effective_limit, int) or self.effective_limit <= 0:
            raise ValueError("effective_limit must be a positive integer")

        if not isinstance(self.sql_fingerprint, str) or not self.sql_fingerprint.strip():
            raise ValueError("sql_fingerprint must not be empty")

        if not isinstance(self.policy_version, str) or not self.policy_version.strip():
            raise ValueError("policy_version must not be empty")
