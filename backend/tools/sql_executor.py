"""权限网关的 Python 调用包装。

旧版本让调用方传入 ``role`` 和原始 SQL，并且允许 admin 绕过只读限制。
这会让客户端或模型有机会伪造身份。现在本模块只接受后端已经认证得到的
``Principal``，真正的角色策略、SQL AST 校验、审计和执行都由
``PermissionGateway`` 统一完成。
"""

from __future__ import annotations

from typing import Sequence

from backend.dependencies import get_permission_gateway
from backend.security import (
    GatewayExecution,
    GatewayPreview,
    PermissionGateway,
    Principal,
)


class AuthorizedSqlExecutor:
    """把一个可信主体绑定到网关，业务代码不能在每次调用时更换身份。"""

    def __init__(
        self,
        principal: Principal,
        gateway: PermissionGateway | None = None,
    ) -> None:
        if not isinstance(principal, Principal):
            raise TypeError("principal must be an authenticated Principal")

        self._principal = principal
        self._gateway = gateway or get_permission_gateway()

    def preview(
        self,
        sql: str,
        params: Sequence[object] = (),
    ) -> GatewayPreview:
        """只做授权和 SQL 策略检查，不读取业务数据。"""

        return self._gateway.preview_sql(self._principal, sql, params)

    def execute(
        self,
        sql: str,
        params: Sequence[object] = (),
    ) -> GatewayExecution:
        """通过唯一网关执行受控的只读查询。"""

        return self._gateway.execute_sql(self._principal, sql, params)


def safe_execute_sql(
    principal: Principal,
    sql: str,
    params: Sequence[object] = (),
    *,
    gateway: PermissionGateway | None = None,
) -> GatewayExecution:
    """便捷入口；身份仍必须由服务端构造，不能传角色字符串。"""

    return AuthorizedSqlExecutor(principal, gateway).execute(sql, params)
