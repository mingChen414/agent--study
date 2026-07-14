"""自然语言 SQL Agent API 的状态映射与身份绑定测试。"""

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.sql_agent import router
from backend.auth import require_principal
from backend.dependencies import get_sql_agent_service
from backend.nl2sql import (
    AnalysisSpec,
    AnalysisType,
    ClarificationSpec,
    IntentField,
    IntentType,
    MetricRef,
    OrganizationRef,
    QueryIntent,
    ResolutionType,
    TimeGranularity,
    TimeMode,
    TimeSpec,
)
from backend.security import Principal, Role
from backend.services import QueryResult, SqlAgentOutcome, SqlAgentStatus


AS_OF_DATE = date(2026, 7, 14)


def ready_intent() -> QueryIntent:
    return QueryIntent(
        source_question="查询A市农商行最新不良率",
        intent_type=IntentType.DATA_QUERY,
        metrics=(
            MetricRef(
                raw_text="不良率",
                metric_code="ZB013",
                metric_name="不良贷款率",
                resolution=ResolutionType.SYNONYM,
            ),
        ),
        organizations=(
            OrganizationRef(
                raw_text="A市农商行",
                organization_code="ORG001",
                organization_name="江苏省A市农商行",
                resolution=ResolutionType.SYNONYM,
            ),
        ),
        time=TimeSpec(
            raw_text="最新",
            resolution=ResolutionType.NORMALIZED,
            mode=TimeMode.LATEST,
            granularity=TimeGranularity.DAY,
            as_of_date=AS_OF_DATE,
        ),
        analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
    )


def incomplete_intent() -> QueryIntent:
    return QueryIntent(
        source_question="查询贷款",
        intent_type=IntentType.DATA_QUERY,
        clarification=ClarificationSpec(
            required=True,
            missing_fields=(
                IntentField.METRIC,
                IntentField.ORGANIZATION,
                IntentField.TIME,
                IntentField.ANALYSIS,
            ),
            question="请补充查询条件。",
        ),
    )


class FakeSqlAgentService:
    def __init__(self, outcome: SqlAgentOutcome) -> None:
        self.outcome = outcome
        self.calls: list[tuple[Principal, str]] = []

    def ask(self, *, principal, question, previous_intent=None):
        assert previous_intent is None
        self.calls.append((principal, question))
        return self.outcome


def make_client(outcome: SqlAgentOutcome):
    app = FastAPI()
    app.include_router(router)
    principal = Principal(1001, "alice", Role.ANALYST, "ORG001")
    service = FakeSqlAgentService(outcome)
    app.dependency_overrides[require_principal] = lambda: principal
    app.dependency_overrides[get_sql_agent_service] = lambda: service
    return TestClient(app), principal, service


def test_success_response_contains_data_but_not_sql() -> None:
    outcome = SqlAgentOutcome(
        status=SqlAgentStatus.SUCCESS,
        trace_id="trace-success",
        message="query executed successfully",
        intent=ready_intent(),
        result=QueryResult(
            columns=("metric_value",),
            rows=({"metric_value": 1.25},),
            row_count=1,
            truncated=False,
            result_bytes=21,
            duration_ms=3,
            sql_fingerprint="fingerprint",
        ),
    )
    client, principal, service = make_client(outcome)

    response = client.post(
        "/api/sql-agent/query",
        json={"question": "查询A市农商行最新不良率"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert body["result"]["rows"] == [{"metric_value": 1.25}]
    assert "sql" not in body
    assert service.calls == [
        (principal, "查询A市农商行最新不良率")
    ]


def test_clarification_is_a_normal_200_business_response() -> None:
    intent = incomplete_intent()
    outcome = SqlAgentOutcome(
        status=SqlAgentStatus.NEEDS_CLARIFICATION,
        trace_id="trace-clarification",
        message="请补充查询条件。",
        intent=intent,
        clarification=intent.clarification,
    )
    client, _, _ = make_client(outcome)

    response = client.post(
        "/api/sql-agent/query",
        json={"question": "查询贷款"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "needs_clarification"
    assert response.json()["clarification"]["required"] is True


def test_denied_and_temporary_failure_use_http_error_status() -> None:
    denied = SqlAgentOutcome(
        status=SqlAgentStatus.DENIED,
        trace_id="trace-denied",
        message="request was denied by permission policy",
        intent=ready_intent(),
        error_code="ROLE_NOT_ALLOWED",
    )
    client, _, _ = make_client(denied)
    response = client.post(
        "/api/sql-agent/query",
        json={"question": "查询不良率"},
    )
    assert response.status_code == 403
    assert response.json()["detail"]["status"] == "denied"

    temporary = SqlAgentOutcome(
        status=SqlAgentStatus.TEMPORARY_FAILURE,
        trace_id="trace-timeout",
        message="intent model request timed out",
        error_code="UPSTREAM_TIMEOUT",
        retryable=True,
    )
    client, _, _ = make_client(temporary)
    response = client.post(
        "/api/sql-agent/query",
        json={"question": "查询不良率"},
    )
    assert response.status_code == 503
    assert response.json()["detail"]["retryable"] is True


@pytest.mark.parametrize("forged_field", ["sql", "role", "database_path"])
def test_natural_language_request_rejects_forged_fields(
    forged_field: str,
) -> None:
    outcome = SqlAgentOutcome(
        status=SqlAgentStatus.UNSUPPORTED,
        trace_id="trace-unused",
        message="unsupported",
        intent=QueryIntent(
            source_question="删除数据",
            intent_type=IntentType.UNSUPPORTED,
            unsupported_reason="unsupported",
        ),
    )
    client, _, service = make_client(outcome)

    response = client.post(
        "/api/sql-agent/query",
        json={"question": "查询不良率", forged_field: "forged"},
    )

    assert response.status_code == 422
    assert service.calls == []
