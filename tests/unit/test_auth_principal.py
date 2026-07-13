"""认证信息转换为可信 Principal 的回归测试。"""

import asyncio

import pytest
from fastapi import HTTPException, Request

import backend.auth as auth
from backend.security import Role


class StubUserDatabase:
    def __init__(self, user: dict | None) -> None:
        self.user = user

    def get_user(self, user_id: int) -> dict | None:
        if self.user is None or self.user["id"] != user_id:
            return None
        return self.user


def bearer_request(token: str) -> Request:
    """构造只包含 Authorization Header 的最小 FastAPI 请求。"""

    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(b"authorization", f"Bearer {token}".encode())],
        }
    )


@pytest.fixture(autouse=True)
def clear_tokens() -> None:
    auth._tokens.clear()
    yield
    auth._tokens.clear()


def test_database_role_overrides_stale_token_role(monkeypatch) -> None:
    """用户被降权后，旧 token 不能继续得到 admin Principal。"""

    token = auth.create_token(7, "alice", "admin")
    database = StubUserDatabase(
        {
            "id": 7,
            "username": "alice",
            "role": "analyst",
            "is_active": 1,
        }
    )
    monkeypatch.setattr(auth, "get_db", lambda: database)

    principal = asyncio.run(auth.require_principal(bearer_request(token)))

    assert principal.user_id == 7
    assert principal.role is Role.ANALYST


def test_disabled_user_is_rejected_even_with_valid_token(monkeypatch) -> None:
    token = auth.create_token(7, "alice", "analyst")
    database = StubUserDatabase(
        {
            "id": 7,
            "username": "alice",
            "role": "analyst",
            "is_active": 0,
        }
    )
    monkeypatch.setattr(auth, "get_db", lambda: database)

    with pytest.raises(HTTPException) as captured:
        asyncio.run(auth.require_principal(bearer_request(token)))

    assert captured.value.status_code == 401


def test_unsupported_database_role_is_rejected(monkeypatch) -> None:
    token = auth.create_token(7, "alice", "analyst")
    database = StubUserDatabase(
        {
            "id": 7,
            "username": "alice",
            "role": "superuser",
            "is_active": 1,
        }
    )
    monkeypatch.setattr(auth, "get_db", lambda: database)

    with pytest.raises(HTTPException) as captured:
        asyncio.run(auth.require_principal(bearer_request(token)))

    assert captured.value.status_code == 403
