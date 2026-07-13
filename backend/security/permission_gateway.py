"""权限、SQL 策略、审计与只读执行的唯一编排入口。"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from typing import Sequence

from backend.services import ExecutionError, QueryResult, ReadOnlySqlExecutor

from .audit import AuditService
from .models import (
    Action,
    DecisionCode,
    PermissionDecision,
    Principal,
    ValidatedQuery,
)
from .role_policy import RolePolicy
from .sql_policy import SqlPolicy, SqlPolicyViolation


class GatewayDenied(PermissionError):
    """权限网关确定性拒绝，不应进入重试或自纠错。"""

    def __init__(
        self,
        *,
        trace_id: str,
        decision: PermissionDecision,
        detail_code: str | None = None,
    ) -> None:
        super().__init__(decision.reason)
        self.trace_id = trace_id
        self.decision = decision
        self.detail_code = detail_code or decision.code.value


@dataclass(frozen=True, slots=True)
class GatewayPreview:
    trace_id: str
    query: ValidatedQuery


@dataclass(frozen=True, slots=True)
class GatewayExecution:
    trace_id: str
    query: ValidatedQuery
    result: QueryResult


class PermissionGateway:
    """所有 SQL preview/execute 必须调用的不可绕过服务。"""

    def __init__(
        self,
        *,
        role_policy: RolePolicy,
        sql_policy: SqlPolicy,
        audit_service: AuditService,
        executor: ReadOnlySqlExecutor,
    ) -> None:
        self._role_policy = role_policy
        self._sql_policy = sql_policy
        self._audit = audit_service
        self._executor = executor

    def preview_sql(
        self,
        principal: Principal,
        sql: str,
        params: Sequence[object] = (),
        trace_id: str | None = None,
    ) -> GatewayPreview:
        request_trace = self._trace_id(trace_id)
        query = self._authorize_sql(
            principal=principal,
            action=Action.SQL_PREVIEW,
            sql=sql,
            params=params,
            trace_id=request_trace,
        )
        return GatewayPreview(request_trace, query)

    def execute_sql(
        self,
        principal: Principal,
        sql: str,
        params: Sequence[object] = (),
        trace_id: str | None = None,
    ) -> GatewayExecution:
        request_trace = self._trace_id(trace_id)
        query = self._authorize_sql(
            principal=principal,
            action=Action.SQL_EXECUTE,
            sql=sql,
            params=params,
            trace_id=request_trace,
        )

        try:
            result = self._executor.execute(query, params)
        except ExecutionError as error:
            # 执行失败也必须成功留痕；审计异常会覆盖普通执行错误并 fail closed。
            self._audit.record_failure(
                trace_id=request_trace,
                principal=principal,
                action=Action.SQL_EXECUTE,
                query=query,
                error=error,
            )
            raise

        # 结果审计成功之前不把数据交给调用方。
        self._audit.record_success(
            trace_id=request_trace,
            principal=principal,
            action=Action.SQL_EXECUTE,
            query=query,
            result=result,
        )
        return GatewayExecution(request_trace, query, result)

    def _authorize_sql(
        self,
        *,
        principal: Principal,
        action: Action,
        sql: str,
        params: Sequence[object],
        trace_id: str,
    ) -> ValidatedQuery:
        if not isinstance(principal, Principal):
            raise TypeError("principal must be an authenticated Principal")

        role_decision = self._role_policy.decide(principal, action)
        if not role_decision.allowed:
            self._audit.record_decision(
                trace_id=trace_id,
                principal=principal,
                action=action,
                decision=role_decision,
            )
            raise GatewayDenied(trace_id=trace_id, decision=role_decision)

        try:
            query = self._sql_policy.validate(sql, params)
        except SqlPolicyViolation as violation:
            decision = PermissionDecision.deny(
                code=DecisionCode.SQL_POLICY_DENIED,
                reason=f"{violation.code.value}: {violation.safe_message}",
                policy_version=self._sql_policy.config.policy_version,
            )
            # 只保存指纹，不保存未通过策略的完整 SQL。
            sql_fingerprint = hashlib.sha256(
                sql.strip().encode("utf-8")
            ).hexdigest()
            self._audit.record_decision(
                trace_id=trace_id,
                principal=principal,
                action=action,
                decision=decision,
                sql_fingerprint=sql_fingerprint,
            )
            raise GatewayDenied(
                trace_id=trace_id,
                decision=decision,
                detail_code=violation.code.value,
            ) from violation

        final_decision = PermissionDecision.allow(
            reason="role and SQL policies passed",
            policy_version=query.policy_version,
        )
        # allow 审计必须先于数据库访问；写入失败将直接抛 AuditUnavailable。
        self._audit.record_decision(
            trace_id=trace_id,
            principal=principal,
            action=action,
            decision=final_decision,
            query=query,
        )
        return query

    @staticmethod
    def _trace_id(trace_id: str | None) -> str:
        if trace_id is None:
            return f"fq_{uuid.uuid4().hex}"
        if not isinstance(trace_id, str) or not trace_id.strip():
            raise ValueError("trace_id must not be empty")
        if len(trace_id) > 128:
            raise ValueError("trace_id is too long")
        return trace_id
