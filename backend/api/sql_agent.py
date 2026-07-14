"""权限网关保护的 SQL Agent 开发接口。"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.auth import require_principal
from backend.dependencies import (
    get_permission_gateway,
    get_sql_agent_service,
    get_sql_loop_service,
)
from backend.nl2sql import ClarificationSpec, QueryIntent
from backend.nl2sql.intent_parser import ParsedAnalysis
from backend.security import (
    AuditUnavailable,
    GatewayDenied,
    PermissionGateway,
    Principal,
)
from backend.services import (
    ExecutionCode,
    ExecutionError,
    SqlAgentOutcome,
    SqlAgentService,
    SqlAgentStatus,
)
from backend.nl2sql.loop import (
    ExpectedAnswerType,
    LoopGoal,
    LoopPlanError,
    LoopStatus,
    SqlLoopService,
    StepStatus,
    TaskPlanningCode,
    TaskPlanningError,
)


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


class NaturalLanguageQueryRequest(BaseModel):
    """自然语言问数请求；身份、SQL 和数据库路径都由服务端控制。"""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=2_000)


class NaturalLanguageQueryResult(BaseModel):
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool
    duration_ms: int
    sql_fingerprint: str


class NaturalLanguageQueryResponse(BaseModel):
    status: SqlAgentStatus
    trace_id: str
    message: str
    intent: QueryIntent | None = None
    clarification: ClarificationSpec | None = None
    pending_analysis: ParsedAnalysis | None = None
    result: NaturalLanguageQueryResult | None = None
    error_code: str | None = None
    retryable: bool = False


class LoopStepStateResponse(BaseModel):
    step_id: str
    status: StepStatus
    attempts: int
    error_code: str | None = None


class NaturalLanguageLoopResponse(BaseModel):
    """复杂问数只返回最终回答和可观察状态，不暴露中间 SQL 或结果行。"""

    status: LoopStatus
    trace_id: str
    message: str
    answer: str | None = None
    steps: list[LoopStepStateResponse]
    sql_attempts: int
    database_retries: int
    model_calls: int
    total_result_bytes: int
    error_code: str | None = None
    retryable: bool = False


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


def _natural_language_response(
    outcome: SqlAgentOutcome,
) -> NaturalLanguageQueryResponse:
    result = outcome.result
    return NaturalLanguageQueryResponse(
        status=outcome.status,
        trace_id=outcome.trace_id,
        message=outcome.message,
        intent=outcome.intent,
        clarification=outcome.clarification,
        pending_analysis=outcome.pending_analysis,
        result=(
            NaturalLanguageQueryResult(
                columns=list(result.columns),
                rows=list(result.rows),
                row_count=result.row_count,
                truncated=result.truncated,
                duration_ms=result.duration_ms,
                sql_fingerprint=result.sql_fingerprint,
            )
            if result is not None
            else None
        ),
        error_code=outcome.error_code,
        retryable=outcome.retryable,
    )


def _natural_language_failure_status(outcome: SqlAgentOutcome) -> int:
    if outcome.status is SqlAgentStatus.DENIED:
        return 403
    if outcome.status is SqlAgentStatus.TEMPORARY_FAILURE:
        return 503
    status_by_code = {
        "INPUT_INVALID": 422,
        "RESPONSE_INVALID": 502,
        "UPSTREAM_REJECTED": 502,
        ExecutionCode.DATABASE_UNAVAILABLE.value: 503,
        ExecutionCode.QUERY_TIMEOUT.value: 408,
        ExecutionCode.RESULT_TOO_LARGE.value: 413,
        ExecutionCode.DATABASE_POLICY_DENIED.value: 403,
        ExecutionCode.QUERY_FAILED.value: 500,
    }
    return status_by_code.get(outcome.error_code or "", 422)


def _loop_response(outcome) -> NaturalLanguageLoopResponse:
    final = outcome.final_result
    answer = None
    if final is not None and final.scalar is not None:
        raw_answer = final.scalar.get("answer")
        if isinstance(raw_answer, str):
            answer = raw_answer
    state = outcome.state
    return NaturalLanguageLoopResponse(
        status=outcome.status,
        trace_id=outcome.trace_id,
        message=outcome.message,
        answer=answer,
        steps=[
            LoopStepStateResponse(
                step_id=step.step_id,
                status=step.status,
                attempts=step.attempts,
                error_code=step.error_code,
            )
            for step in state.steps
        ],
        sql_attempts=state.sql_attempts,
        database_retries=state.database_retries,
        model_calls=state.model_calls,
        total_result_bytes=state.total_result_bytes,
        error_code=outcome.error_code,
        retryable=outcome.retryable,
    )


def _planning_error_status(error: TaskPlanningError) -> int:
    if error.retryable:
        return 503
    if error.code in {
        TaskPlanningCode.RESPONSE_INVALID,
        TaskPlanningCode.UPSTREAM_REJECTED,
    }:
        return 502
    return 422


@router.post("/query", response_model=NaturalLanguageQueryResponse)
def query_natural_language(
    request: NaturalLanguageQueryRequest,
    principal: Principal = Depends(require_principal),
    service: SqlAgentService = Depends(get_sql_agent_service),
) -> NaturalLanguageQueryResponse:
    """执行一次无内部循环的自然语言银行问数调用。"""

    outcome = service.ask(
        principal=principal,
        question=request.question,
    )
    response = _natural_language_response(outcome)
    if outcome.status in {
        SqlAgentStatus.DENIED,
        SqlAgentStatus.TEMPORARY_FAILURE,
        SqlAgentStatus.FAILED,
    }:
        raise HTTPException(
            status_code=_natural_language_failure_status(outcome),
            detail=response.model_dump(mode="json"),
        )
    return response


@router.post("/loop/query", response_model=NaturalLanguageLoopResponse)
def query_natural_language_loop(
    request: NaturalLanguageQueryRequest,
    principal: Principal = Depends(require_principal),
    service: SqlLoopService = Depends(get_sql_loop_service),
) -> NaturalLanguageLoopResponse:
    """执行受控多步骤银行问数；当前只开放三个已审核复杂模式。"""

    try:
        outcome = service.run(
            principal=principal,
            goal=LoopGoal(
                source_question=request.question,
                expected_answer_type=ExpectedAnswerType.SUMMARY,
            ),
        )
    except TaskPlanningError as error:
        raise HTTPException(
            status_code=_planning_error_status(error),
            detail={
                "status": "planning_failed",
                "code": error.code.value,
                "message": error.safe_message,
                "retryable": error.retryable,
            },
        ) from error
    except LoopPlanError as error:
        raise HTTPException(
            status_code=422,
            detail={
                "status": "plan_rejected",
                "code": error.code.value,
                "message": error.safe_message,
                "retryable": False,
            },
        ) from error

    response = _loop_response(outcome)
    status_by_outcome = {
        LoopStatus.DENIED: 403,
        LoopStatus.FAILED: 422,
        LoopStatus.LIMIT_EXCEEDED: 429,
    }
    http_status = status_by_outcome.get(outcome.status)
    if http_status is not None:
        raise HTTPException(
            status_code=http_status,
            detail=response.model_dump(mode="json"),
        )
    return response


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
