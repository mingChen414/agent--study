"""把权限网关包装成绑定服务端 Principal 的 Agent 工具。"""

import asyncio
import json
from typing import Any, Dict

from picoagents.tools._base import BaseTool
from picoagents.types import ToolResult

from backend.security import (
    AuditUnavailable,
    GatewayDenied,
    PermissionGateway,
    Principal,
)
from backend.services import ExecutionError


class AuthorizedSqlQueryTool(BaseTool):
    """模型只能提供 SQL 与参数，主体和网关由服务端构造时绑定。"""

    def __init__(self, principal: Principal, gateway: PermissionGateway) -> None:
        super().__init__(
            name="query_bank_data",
            description=(
                "执行一条参数化、只读、已受权限网关保护的银行指标 SQL 查询"
            ),
        )
        self._principal = principal
        self._gateway = gateway

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "sql": {
                    "type": "string",
                    "description": "单条参数化 SELECT 或只读 CTE",
                },
                "params": {
                    "type": "array",
                    "description": "与 SQL 占位符一一对应的参数值",
                    "items": {},
                },
            },
            "required": ["sql"],
            "additionalProperties": False,
        }

    async def execute(self, parameters: Dict[str, Any]) -> ToolResult:
        sql = parameters.get("sql", "")
        params = parameters.get("params", [])
        try:
            execution = await asyncio.to_thread(
                self._gateway.execute_sql,
                self._principal,
                sql,
                params,
            )
        except GatewayDenied as error:
            return ToolResult(
                success=False,
                result=None,
                error=f"POLICY_DENIED:{error.detail_code}",
                metadata={"tool_name": self.name, "trace_id": error.trace_id},
            )
        except AuditUnavailable:
            return ToolResult(
                success=False,
                result=None,
                error="AUDIT_UNAVAILABLE",
                metadata={"tool_name": self.name},
            )
        except ExecutionError as error:
            return ToolResult(
                success=False,
                result=None,
                error=error.code.value,
                metadata={"tool_name": self.name},
            )

        return ToolResult(
            success=True,
            result=json.dumps(
                {
                    "columns": execution.result.columns,
                    "rows": execution.result.rows,
                    "row_count": execution.result.row_count,
                    "truncated": execution.result.truncated,
                },
                ensure_ascii=False,
                default=str,
            ),
            error=None,
            metadata={
                "tool_name": self.name,
                "trace_id": execution.trace_id,
                "sql_fingerprint": execution.result.sql_fingerprint,
            },
        )


def create_sql_query_tool(
    principal: Principal,
    gateway: PermissionGateway,
) -> AuthorizedSqlQueryTool:
    return AuthorizedSqlQueryTool(principal, gateway)
