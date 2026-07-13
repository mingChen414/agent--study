"""PermissionGateway 调用顺序、默认拒绝和审计故障测试。"""

import pytest

from backend.security import (
    AuditEvent,
    AuditOutcome,
    AuditService,
    AuditUnavailable,
    GatewayDenied,
    PermissionGateway,
    Principal,
    Role,
    RolePolicy,
    SqlPolicy,
)
from backend.services import ExecutionCode, ExecutionError, QueryResult


class RecordingWriter:
    def __init__(
        self,
        call_order: list[str] | None = None,
        fail_on_call: int | None = None,
    ) -> None:
        self.events: list[AuditEvent] = []
        self.call_order = call_order
        self.fail_on_call = fail_on_call
        self.calls = 0

    def append(self, event: AuditEvent) -> None:
        self.calls += 1
        if self.call_order is not None:
            self.call_order.append(f"audit:{event.event_type.value}")
        if self.fail_on_call == self.calls:
            raise AuditUnavailable("audit failed")
        self.events.append(event)


class StubExecutor:
    def __init__(
        self,
        call_order: list[str] | None = None,
        error: ExecutionError | None = None,
    ) -> None:
        self.call_order = call_order
        self.error = error
        self.calls = 0

    def execute(self, query, params):
        self.calls += 1
        if self.call_order is not None:
            self.call_order.append("execute")
        if self.error is not None:
            raise self.error
        return QueryResult(
            columns=("metric_code",),
            rows=({"metric_code": "M001"},),
            row_count=1,
            truncated=False,
            result_bytes=24,
            duration_ms=2,
            sql_fingerprint=query.sql_fingerprint,
        )


def make_principal(role: Role = Role.ANALYST) -> Principal:
    return Principal(1001, "alice", role, "ORG_001")


def make_gateway(writer: RecordingWriter, executor: StubExecutor) -> PermissionGateway:
    return PermissionGateway(
        role_policy=RolePolicy(),
        sql_policy=SqlPolicy(),
        audit_service=AuditService(writer),
        executor=executor,  # type: ignore[arg-type]
    )


VALID_SQL = "SELECT metric_code FROM metrics WHERE metric_code = ?"


def test_allow_audit_happens_before_execution_and_success_audit() -> None:
    order: list[str] = []
    writer = RecordingWriter(order)
    executor = StubExecutor(order)

    execution = make_gateway(writer, executor).execute_sql(
        make_principal(), VALID_SQL, ("M001",), trace_id="trace-order"
    )

    assert execution.result.row_count == 1
    assert order == [
        "audit:AUTHORIZATION_DECISION",
        "execute",
        "audit:QUERY_EXECUTION",
    ]
    assert [event.outcome for event in writer.events] == [
        AuditOutcome.ALLOW,
        AuditOutcome.SUCCESS,
    ]


def test_role_denial_is_audited_and_never_executes() -> None:
    writer = RecordingWriter()
    executor = StubExecutor()

    with pytest.raises(GatewayDenied) as captured:
        make_gateway(writer, executor).execute_sql(
            make_principal(Role.USER), VALID_SQL, ("M001",)
        )

    assert captured.value.detail_code == "ROLE_NOT_ALLOWED"
    assert executor.calls == 0
    assert writer.events[0].outcome is AuditOutcome.DENY


def test_sql_policy_denial_is_audited_and_never_executes() -> None:
    writer = RecordingWriter()
    executor = StubExecutor()

    with pytest.raises(GatewayDenied) as captured:
        make_gateway(writer, executor).execute_sql(
            make_principal(Role.ADMIN), "DELETE FROM metrics"
        )

    assert captured.value.detail_code == "READ_ONLY_QUERY_REQUIRED"
    assert executor.calls == 0
    assert writer.events[0].sql_fingerprint is not None


def test_pre_execution_audit_failure_is_fail_closed() -> None:
    writer = RecordingWriter(fail_on_call=1)
    executor = StubExecutor()

    with pytest.raises(AuditUnavailable):
        make_gateway(writer, executor).execute_sql(
            make_principal(), VALID_SQL, ("M001",)
        )

    assert executor.calls == 0


def test_success_audit_failure_does_not_return_result() -> None:
    writer = RecordingWriter(fail_on_call=2)
    executor = StubExecutor()

    with pytest.raises(AuditUnavailable):
        make_gateway(writer, executor).execute_sql(
            make_principal(), VALID_SQL, ("M001",)
        )

    assert executor.calls == 1


def test_execution_failure_is_audited() -> None:
    writer = RecordingWriter()
    executor = StubExecutor(
        error=ExecutionError(ExecutionCode.QUERY_TIMEOUT, "query timed out")
    )

    with pytest.raises(ExecutionError):
        make_gateway(writer, executor).execute_sql(
            make_principal(), VALID_SQL, ("M001",)
        )

    assert writer.events[-1].outcome is AuditOutcome.FAILED
    assert writer.events[-1].error_code == "QUERY_TIMEOUT"


def test_preview_is_audited_but_does_not_execute() -> None:
    writer = RecordingWriter()
    executor = StubExecutor()

    preview = make_gateway(writer, executor).preview_sql(
        make_principal(), VALID_SQL, ("M001",)
    )

    assert preview.query.tables == ("metrics",)
    assert executor.calls == 0
    assert len(writer.events) == 1
    assert writer.events[0].outcome is AuditOutcome.ALLOW
