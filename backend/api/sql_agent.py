"""权限网关保护的 SQL Agent 开发接口。"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.auth import require_principal
from backend.dependencies import get_permission_gateway
from backend.security import (
    AuditUnavailable,
    GatewayDenied,
    PermissionGateway,
    Principal,
)
from backend.services import ExecutionCode, ExecutionError


router = APIRouter(prefix="/api/sql-agent", tags=["sql-agent"])


class SqlQueryRequest(BaseModel):
    """客户端只能提交 SQL 模板和参数，不能自报主体或资源权限。"""

    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=1, max_length=20_000)
    params: list[Any] = Field(default_factory=list, max_length=100)


class SqlPreviewResponse(BaseModel):
    trace_id: str
    normalized_sql: str
    tables: list[str]
    columns: list[str]
    functions: list[str]
    parameter_count: int
    effective_limit: int
    sql_fingerprint: str
    policy_version: str


class SqlExecutionResponse(BaseModel):
    trace_id: str
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool
    duration_ms: int
    sql_fingerprint: str
    policy_version: str


def _policy_denied(error: GatewayDenied) -> HTTPException:
    return HTTPException(
        status_code=403,
        detail={
            "status": "POLICY_DENIED",
            "trace_id": error.trace_id,
            "code": error.detail_code,
        },
    )


def _execution_error(error: ExecutionError) -> HTTPException:
    status_by_code = {
        ExecutionCode.PARAMETER_MISMATCH: 422,
        ExecutionCode.DATABASE_POLICY_DENIED: 403,
        ExecutionCode.DATABASE_UNAVAILABLE: 503,
        ExecutionCode.QUERY_TIMEOUT: 408,
        ExecutionCode.RESULT_TOO_LARGE: 413,
        ExecutionCode.QUERY_FAILED: 500,
    }
    return HTTPException(
        status_code=status_by_code[error.code],
        detail={"status": "FAILED_DIAGNOSTIC", "code": error.code.value},
    )


@router.post("/preview", response_model=SqlPreviewResponse)
def preview_sql(
    request: SqlQueryRequest,
    principal: Principal = Depends(require_principal),
    gateway: PermissionGateway = Depends(get_permission_gateway),
) -> SqlPreviewResponse:
    try:
        preview = gateway.preview_sql(principal, request.sql, request.params)
    except GatewayDenied as error:
        raise _policy_denied(error) from error
    except AuditUnavailable as error:
        raise HTTPException(
            status_code=503,
            detail={"status": "FAILED_DIAGNOSTIC", "code": "AUDIT_UNAVAILABLE"},
        ) from error

    query = preview.query
    return SqlPreviewResponse(
        trace_id=preview.trace_id,
        normalized_sql=query.normalized_sql,
        tables=list(query.tables),
        columns=list(query.columns),
        functions=list(query.functions),
        parameter_count=query.parameter_count,
        effective_limit=query.effective_limit,
        sql_fingerprint=query.sql_fingerprint,
        policy_version=query.policy_version,
    )


@router.post("/execute", response_model=SqlExecutionResponse)
def execute_sql(
    request: SqlQueryRequest,
    principal: Principal = Depends(require_principal),
    gateway: PermissionGateway = Depends(get_permission_gateway),
) -> SqlExecutionResponse:
    try:
        execution = gateway.execute_sql(principal, request.sql, request.params)
    except GatewayDenied as error:
        raise _policy_denied(error) from error
    except AuditUnavailable as error:
        raise HTTPException(
            status_code=503,
            detail={"status": "FAILED_DIAGNOSTIC", "code": "AUDIT_UNAVAILABLE"},
        ) from error
    except ExecutionError as error:
        raise _execution_error(error) from error

    result = execution.result
    return SqlExecutionResponse(
        trace_id=execution.trace_id,
        columns=list(result.columns),
        rows=list(result.rows),
        row_count=result.row_count,
        truncated=result.truncated,
        duration_ms=result.duration_ms,
        sql_fingerprint=result.sql_fingerprint,
        policy_version=execution.query.policy_version,
    )
