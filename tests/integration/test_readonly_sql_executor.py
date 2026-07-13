"""ReadOnlySqlExecutor 的 SQLite 纵深防御测试。"""

import sqlite3
from pathlib import Path

import pytest

from backend.security import ValidatedQuery
from backend.services import (
    ExecutionCode,
    ExecutionError,
    ExecutorConfig,
    ReadOnlySqlExecutor,
)


@pytest.fixture
def database_path(tmp_path: Path) -> Path:
    """创建同时包含业务表和敏感陷阱表的隔离测试数据库。"""

    path = tmp_path / "executor-test.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE metrics (
            metric_id TEXT PRIMARY KEY,
            metric_name TEXT NOT NULL
        );

        CREATE TABLE users (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL,
            password_hash TEXT NOT NULL
        );
        """
    )
    connection.executemany(
        "INSERT INTO metrics (metric_id, metric_name) VALUES (?, ?)",
        [(f"M{index:03d}", f"指标{index}") for index in range(300)],
    )
    connection.execute(
        "INSERT INTO users (username, password_hash) VALUES (?, ?)",
        ("admin", "secret-hash"),
    )
    connection.commit()
    connection.close()
    return path


def make_query(
    sql: str,
    *,
    tables: tuple[str, ...] = ("metrics",),
    functions: tuple[str, ...] = (),
    parameter_count: int = 0,
) -> ValidatedQuery:
    """构造 SqlPolicy 未来会生产的查询契约。"""

    return ValidatedQuery(
        normalized_sql=sql,
        tables=tables,
        columns=(),
        functions=functions,
        parameter_count=parameter_count,
        effective_limit=200,
        sql_fingerprint="test-fingerprint",
    )


def make_executor(
    database_path: Path,
    **overrides,
) -> ReadOnlySqlExecutor:
    return ReadOnlySqlExecutor(
        ExecutorConfig(database_path=database_path, **overrides)
    )


def test_parameterized_select_returns_rows(database_path: Path) -> None:
    executor = make_executor(database_path)
    query = make_query(
        "SELECT metric_id, metric_name FROM metrics "
        "WHERE metric_id = ? LIMIT 200",
        parameter_count=1,
    )

    result = executor.execute(query, ("M001",))

    assert result.columns == ("metric_id", "metric_name")
    assert result.rows == ({"metric_id": "M001", "metric_name": "指标1"},)
    assert result.row_count == 1
    assert result.truncated is False
    assert result.sql_fingerprint == "test-fingerprint"


def test_parameter_count_must_match_before_database_access(database_path: Path) -> None:
    executor = make_executor(database_path)
    query = make_query(
        "SELECT metric_id FROM metrics WHERE metric_id = ?",
        parameter_count=1,
    )

    with pytest.raises(ExecutionError) as captured:
        executor.execute(query, ())

    assert captured.value.code is ExecutionCode.PARAMETER_MISMATCH


def test_row_count_is_truncated_without_fetchall(database_path: Path) -> None:
    executor = make_executor(database_path, max_rows=2)
    query = make_query("SELECT metric_id FROM metrics ORDER BY metric_id")

    result = executor.execute(query)

    assert result.row_count == 2
    assert result.truncated is True


def test_forged_delete_is_denied_by_database_layer(database_path: Path) -> None:
    executor = make_executor(database_path)
    forged_query = make_query("DELETE FROM metrics")

    with pytest.raises(ExecutionError) as captured:
        executor.execute(forged_query)

    assert captured.value.code is ExecutionCode.DATABASE_POLICY_DENIED

    # 拒绝后原表必须保持不变。
    connection = sqlite3.connect(database_path)
    count = connection.execute("SELECT COUNT(*) FROM metrics").fetchone()[0]
    connection.close()
    assert count == 300


def test_forged_sensitive_table_read_is_denied(database_path: Path) -> None:
    executor = make_executor(database_path)
    # 即使伪造的契约谎称访问 metrics，authorizer 仍以数据库实际读取为准。
    forged_query = make_query(
        "SELECT password_hash FROM users",
        tables=("metrics",),
    )

    with pytest.raises(ExecutionError) as captured:
        executor.execute(forged_query)

    assert captured.value.code is ExecutionCode.DATABASE_POLICY_DENIED


def test_query_timeout_interrupts_expensive_query(database_path: Path) -> None:
    executor = make_executor(
        database_path,
        timeout_seconds=0.001,
        progress_check_steps=1,
    )
    query = make_query(
        "SELECT COUNT(*) FROM metrics AS a "
        "CROSS JOIN metrics AS b CROSS JOIN metrics AS c",
        functions=("COUNT",),
    )

    with pytest.raises(ExecutionError) as captured:
        executor.execute(query)

    assert captured.value.code is ExecutionCode.QUERY_TIMEOUT


def test_readonly_uri_does_not_create_missing_database(tmp_path: Path) -> None:
    missing_path = tmp_path / "missing.db"
    executor = make_executor(missing_path)
    query = make_query("SELECT metric_id FROM metrics")

    with pytest.raises(ExecutionError) as captured:
        executor.execute(query)

    assert captured.value.code is ExecutionCode.DATABASE_UNAVAILABLE
    assert not missing_path.exists()
