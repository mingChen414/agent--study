"""AuditService 与 SQLiteAuditWriter 的最小化、持久化测试。"""

import sqlite3
from pathlib import Path

from backend.security import (
    Action,
    AuditEvent,
    AuditOutcome,
    AuditService,
    DecisionCode,
    PermissionDecision,
    Principal,
    Role,
    SQLiteAuditWriter,
    ValidatedQuery,
)


class RecordingWriter:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    def append(self, event: AuditEvent) -> None:
        self.events.append(event)


def principal() -> Principal:
    return Principal(1001, "alice", Role.ANALYST, "ORG_001")


def query() -> ValidatedQuery:
    return ValidatedQuery(
        normalized_sql="SELECT metric_code FROM metrics LIMIT 200",
        tables=("metrics",),
        columns=("metric_code",),
        functions=(),
        parameter_count=0,
        effective_limit=200,
        sql_fingerprint="fingerprint-001",
    )


def test_decision_event_contains_metadata_but_not_sensitive_values() -> None:
    writer = RecordingWriter()
    service = AuditService(writer)

    service.record_decision(
        trace_id="trace-001",
        principal=principal(),
        action=Action.SQL_EXECUTE,
        decision=PermissionDecision.allow(reason="policies passed"),
        query=query(),
    )

    event = writer.events[0]
    assert event.outcome is AuditOutcome.ALLOW
    assert event.tables == ("metrics",)
    assert event.sql_fingerprint == "fingerprint-001"
    assert not hasattr(event, "sql")
    assert not hasattr(event, "params")
    assert not hasattr(event, "token")
    assert not hasattr(event, "rows")


def test_sqlite_writer_persists_append_only_event(tmp_path: Path) -> None:
    audit_path = tmp_path / "permission-audit.db"
    writer = SQLiteAuditWriter(audit_path)
    service = AuditService(writer)

    service.record_decision(
        trace_id="trace-persisted",
        principal=principal(),
        action=Action.SQL_PREVIEW,
        decision=PermissionDecision.deny(
            code=DecisionCode.ROLE_NOT_ALLOWED,
            reason="role denied",
        ),
    )

    connection = sqlite3.connect(audit_path)
    row = connection.execute(
        """
        SELECT trace_id, outcome, reason_code, tables_json
        FROM permission_audit_events
        """
    ).fetchone()
    connection.close()

    assert row == (
        "trace-persisted",
        "DENY",
        "ROLE_NOT_ALLOWED",
        "[]",
    )
