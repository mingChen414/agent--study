"""主应用能够启动，并正确挂载权限网关接口。"""

import pytest
from pydantic import ValidationError

from backend.main import RegisterRequest, app


def test_sql_agent_routes_are_in_openapi_schema() -> None:
    paths = app.openapi()["paths"]

    assert "/api/sql-agent/preview" in paths
    assert "/api/sql-agent/execute" in paths
    assert "/api/sql-agent/query" in paths
    assert "/api/sql-agent/loop/query" in paths


def test_public_registration_rejects_client_supplied_role() -> None:
    with pytest.raises(ValidationError):
        RegisterRequest.model_validate(
            {
                "username": "alice",
                "password": "password-1",
                "role": "admin",
            }
        )
