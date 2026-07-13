"""权限网关的结构化、最小化审计服务。"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Protocol

from backend.services.readonly_sql_executor import ExecutionError, QueryResult

from .models import Action, PermissionDecision, Principal, ValidatedQuery


class AuditEventType(str, Enum):
    AUTHORIZATION_DECISION = "AUTHORIZATION_DECISION"
    QUERY_EXECUTION = "QUERY_EXECUTION"


class AuditOutcome(str, Enum):
    ALLOW = "ALLOW"
    DENY = "DENY"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class AuditUnavailable(RuntimeError):
    """审计事件无法可靠持久化；数据操作必须 fail closed。"""


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """不包含 Token、参数值、完整 SQL 或结果正文的最小审计事件。"""

    trace_id: str
    event_type: AuditEventType
    occurred_at: datetime
    user_id: int
    role: str
    action: str
    outcome: AuditOutcome
    reason_code: str
    policy_version: str
    tables: tuple[str, ...] = ()
    sql_fingerprint: str | None = None
    parameter_count: int | None = None
    duration_ms: int | None = None
    row_count: int | None = None
    truncated: bool | None = None
    error_code: str | None = None


class AuditWriter(Protocol):
    """可替换的审计持久化接口。"""

    def append(self, event: AuditEvent) -> None:
        ...


class SQLiteAuditWriter:
    """MVP 使用的独立 SQLite 追加式审计存储。"""

    def __init__(self, database_path: Path | str) -> None:
        self._database_path = Path(database_path).resolve()
        try:
            self._database_path.parent.mkdir(parents=True, exist_ok=True)
            self._initialize_schema()
        except (OSError, sqlite3.Error) as error:
            raise AuditUnavailable("audit store initialization failed") from error

    @property
    def database_path(self) -> Path:
        return self._database_path

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._database_path, timeout=2.0)

    def _initialize_schema(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS permission_audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trace_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    action TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    reason_code TEXT NOT NULL,
                    policy_version TEXT NOT NULL,
                    tables_json TEXT NOT NULL,
                    sql_fingerprint TEXT,
                    parameter_count INTEGER,
                    duration_ms INTEGER,
                    row_count INTEGER,
                    truncated INTEGER,
                    error_code TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_permission_audit_trace
                ON permission_audit_events(trace_id, id);

                CREATE INDEX IF NOT EXISTS idx_permission_audit_subject_time
                ON permission_audit_events(user_id, occurred_at);
                """
            )

    def append(self, event: AuditEvent) -> None:
        if not isinstance(event, AuditEvent):
            raise TypeError("event must be AuditEvent")
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO permission_audit_events (
                        trace_id, event_type, occurred_at, user_id, role,
                        action, outcome, reason_code, policy_version,
                        tables_json, sql_fingerprint, parameter_count,
                        duration_ms, row_count, truncated, error_code
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.trace_id,
                        event.event_type.value,
                        event.occurred_at.isoformat(),
                        event.user_id,
                        event.role,
                        event.action,
                        event.outcome.value,
                        event.reason_code,
                        event.policy_version,
                        json.dumps(event.tables, ensure_ascii=False),
                        event.sql_fingerprint,
                        event.parameter_count,
                        event.duration_ms,
                        event.row_count,
                        None if event.truncated is None else int(event.truncated),
                        event.error_code,
                    ),
                )
        except sqlite3.Error as error:
            raise AuditUnavailable("audit event could not be persisted") from error


class AuditService:
    """构造并持久化授权与执行审计事件。"""

    def __init__(self, writer: AuditWriter) -> None:
        if not hasattr(writer, "append"):
            raise TypeError("writer must implement append(event)")
        self._writer = writer

    def record_decision(
        self,
        *,
        trace_id: str,
        principal: Principal,
        action: Action,
        decision: PermissionDecision,
        query: ValidatedQuery | None = None,
        sql_fingerprint: str | None = None,
    ) -> None:
        event = AuditEvent(
            trace_id=trace_id,
            event_type=AuditEventType.AUTHORIZATION_DECISION,
            occurred_at=datetime.now(timezone.utc),
            user_id=principal.user_id,
            role=principal.role.value,
            action=action.value,
            outcome=AuditOutcome.ALLOW if decision.allowed else AuditOutcome.DENY,
            reason_code=decision.code.value,
            policy_version=decision.policy_version,
            tables=query.tables if query else (),
            sql_fingerprint=(
                query.sql_fingerprint if query else sql_fingerprint
            ),
            parameter_count=query.parameter_count if query else None,
        )
        self._writer.append(event)

    def record_success(
        self,
        *,
        trace_id: str,
        principal: Principal,
        action: Action,
        query: ValidatedQuery,
        result: QueryResult,
    ) -> None:
        self._writer.append(
            AuditEvent(
                trace_id=trace_id,
                event_type=AuditEventType.QUERY_EXECUTION,
                occurred_at=datetime.now(timezone.utc),
                user_id=principal.user_id,
                role=principal.role.value,
                action=action.value,
                outcome=AuditOutcome.SUCCESS,
                reason_code="QUERY_SUCCEEDED",
                policy_version=query.policy_version,
                tables=query.tables,
                sql_fingerprint=query.sql_fingerprint,
                parameter_count=query.parameter_count,
                duration_ms=result.duration_ms,
                row_count=result.row_count,
                truncated=result.truncated,
            )
        )

    def record_failure(
        self,
        *,
        trace_id: str,
        principal: Principal,
        action: Action,
        query: ValidatedQuery,
        error: ExecutionError,
    ) -> None:
        self._writer.append(
            AuditEvent(
                trace_id=trace_id,
                event_type=AuditEventType.QUERY_EXECUTION,
                occurred_at=datetime.now(timezone.utc),
                user_id=principal.user_id,
                role=principal.role.value,
                action=action.value,
                outcome=AuditOutcome.FAILED,
                reason_code="QUERY_FAILED",
                policy_version=query.policy_version,
                tables=query.tables,
                sql_fingerprint=query.sql_fingerprint,
                parameter_count=query.parameter_count,
                error_code=error.code.value,
            )
        )
