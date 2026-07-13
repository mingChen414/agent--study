"""FastAPI 与 Agent 工具共享的服务端依赖组装。"""

from functools import lru_cache

from backend.config import PERMISSION_AUDIT_DB_PATH, SQL_AGENT_DB_PATH
from backend.security import (
    AuditService,
    PermissionGateway,
    RolePolicy,
    SQLiteAuditWriter,
    SqlPolicy,
)
from backend.services import ExecutorConfig, ReadOnlySqlExecutor


@lru_cache(maxsize=1)
def get_permission_gateway() -> PermissionGateway:
    """构建进程级权限网关。

    数据库路径和策略只来自服务端配置；HTTP 请求和模型工具都不能覆盖。
    测试可通过 FastAPI dependency override 或 cache_clear 注入隔离实例。
    """

    return PermissionGateway(
        role_policy=RolePolicy(),
        sql_policy=SqlPolicy(),
        audit_service=AuditService(SQLiteAuditWriter(PERMISSION_AUDIT_DB_PATH)),
        executor=ReadOnlySqlExecutor(
            ExecutorConfig(database_path=SQL_AGENT_DB_PATH)
        ),
    )
