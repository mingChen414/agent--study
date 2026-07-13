"""会话数据访问必须同时满足动作权限与资源所有权。"""

from pathlib import Path

import pytest

from backend.database.sql_db import SQLDatabase


def make_database(path: Path) -> tuple[SQLDatabase, int, int]:
    database = SQLDatabase(str(path))
    assert database.create_user("alice", "password-1", "user", "Alice")
    assert database.create_user("bob", "password-2", "user", "Bob")
    alice = database.get_user_by_username("alice")
    bob = database.get_user_by_username("bob")
    assert alice is not None and bob is not None
    return database, alice["id"], bob["id"]


def test_other_user_cannot_read_write_or_delete_conversation(
    tmp_path: Path,
) -> None:
    database, alice_id, bob_id = make_database(tmp_path / "users.db")
    conversation_id = database.create_conversation(alice_id, "Alice 的对话")
    database.add_message(conversation_id, "user", "我的问题", alice_id)

    assert database.conversation_belongs_to_user(conversation_id, alice_id)
    assert not database.conversation_belongs_to_user(conversation_id, bob_id)
    assert database.get_conversation_messages(conversation_id, bob_id) == []

    with pytest.raises(ValueError, match="current user"):
        database.add_message(conversation_id, "user", "越权消息", bob_id)

    assert not database.update_conversation_title(
        conversation_id,
        "被篡改",
        bob_id,
    )
    assert not database.delete_conversation(conversation_id, bob_id)
    assert database.conversation_belongs_to_user(conversation_id, alice_id)

    messages = database.get_conversation_messages(conversation_id, alice_id)
    assert [message["content"] for message in messages] == ["我的问题"]


def test_owner_can_delete_conversation_and_messages(tmp_path: Path) -> None:
    database, alice_id, _ = make_database(tmp_path / "users.db")
    conversation_id = database.create_conversation(alice_id)
    database.add_message(conversation_id, "user", "待删除", alice_id)

    assert database.delete_conversation(conversation_id, alice_id)
    assert not database.conversation_belongs_to_user(conversation_id, alice_id)
    assert database.get_conversation_messages(conversation_id, alice_id) == []
