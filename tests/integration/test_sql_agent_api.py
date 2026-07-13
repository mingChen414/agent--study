"""SQL Agent HTTP 边界与权限网关的集成测试。"""

import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.sql_agent import router
from backend.auth import require_principal
from backend.dependencies import get_permission_gateway
from backend.security import (
    AuditService,
    PermissionGateway,
    Principal,
    Role,
    RolePolicy,
    SQLiteAuditWriter,
    SqlPolicy,
)
from backend.services import ExecutorConfig, ReadOnlySqlExecutor


@pytest.fixture
def database_path(tmp_path: Path) -> Path:
    path = tmp_path / "sql-agent.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE metrics (
            metric_code TEXT PRIMARY KEY,
            metric_name TEXT NOT NULL,
            metric_definition TEXT,
            unit TEXT,
            is_ratio INTEGER,
            ranking_direction TEXT,
            supports_growth_rate INTEGER
        );
        INSERT INTO metrics (metric_code, metric_name, unit)
        VALUES ('M001', '各项存款余额', '万元');
        """
    )
    connection.commit()
    connection.close()
    return path


def make_client(
    database_path: Path,
    tmp_path: Path,
    principal: Principal,
) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    gateway = PermissionGateway(
        role_policy=RolePolicy(),
        sql_policy=SqlPolicy(),
        audit_service=AuditService(
            SQLiteAuditWriter(tmp_path / "permission-audit.db")
        ),
        executor=ReadOnlySqlExecutor(
            ExecutorConfig(database_path=database_path)
        ),
    )
    app.dependency_overrides[require_principal] = lambda: principal
    app.dependency_overrides[get_permission_gateway] = lambda: gateway
    return TestClient(app)


def test_execute_uses_bound_principal_and_returns_limited_result(
    database_path: Path,
    tmp_path: Path,
) -> None:
    client = make_client(
        database_path,
        tmp_path,
        Principal(1001, "alice", Role.ANALYST),
    )

    response = client.post(
        "/api/sql-agent/execute",
        json={
            "sql": (
                "SELECT metric_code, metric_name FROM metrics "
                "WHERE metric_code = ?"
            ),
            "params": ["M001"],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["rows"] == [
        {"metric_code": "M001", "metric_name": "各项存款余额"}
    ]
    assert body["row_count"] == 1
    assert body["policy_version"] == "permission-gateway/v1"


@pytest.mark.parametrize("forged_field", ["role", "user_id", "database_path"])
def test_request_rejects_forged_security_fields(
    database_path: Path,
    tmp_path: Path,
    forged_field: str,
) -> None:
    client = make_client(
        database_path,
        tmp_path,
        Principal(1001, "alice", Role.ANALYST),
    )

    response = client.post(
        "/api/sql-agent/execute",
        json={
            "sql": "SELECT metric_code FROM metrics",
            forged_field: "admin",
        },
    )

    assert response.status_code == 422


def test_user_role_is_denied_before_database_execution(
    database_path: Path,
    tmp_path: Path,
) -> None:
    client = make_client(
        database_path,
        tmp_path,
        Principal(1002, "bob", Role.USER),
    )

    response = client.post(
        "/api/sql-agent/execute",
        json={"sql": "SELECT metric_code FROM metrics"},
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ROLE_NOT_ALLOWED"
