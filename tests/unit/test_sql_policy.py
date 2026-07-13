"""SqlPolicy 的只读、对象白名单和攻击语句测试。"""

import pytest

from backend.security import SqlPolicy, SqlPolicyCode, SqlPolicyViolation


def assert_denied(
    sql: str,
    expected_code: SqlPolicyCode,
    params=(),
) -> None:
    with pytest.raises(SqlPolicyViolation) as captured:
        SqlPolicy().validate(sql, params)
    assert captured.value.code is expected_code


def test_parameterized_select_is_normalized_and_limited() -> None:
    query = SqlPolicy().validate(
        "SELECT metric_code, metric_name FROM metrics WHERE metric_code = ?",
        ("M001",),
    )

    assert query.tables == ("metrics",)
    assert query.parameter_count == 1
    assert query.effective_limit == 200
    assert "LIMIT 200" in query.normalized_sql.upper()
    assert len(query.sql_fingerprint) == 64


def test_allowed_join_extracts_physical_tables() -> None:
    query = SqlPolicy().validate(
        """
        SELECT mv.metric_value, o.organization_name
        FROM metric_values AS mv
        JOIN organizations AS o
          ON o.organization_code = mv.organization_code
        LIMIT 50
        """
    )

    assert query.tables == ("metric_values", "organizations")
    assert query.effective_limit == 50


def test_readonly_cte_does_not_treat_alias_as_physical_table() -> None:
    query = SqlPolicy().validate(
        """
        WITH latest AS (
            SELECT metric_code, metric_value
            FROM metric_values
            WHERE data_date = ?
        )
        SELECT latest.metric_code, latest.metric_value
        FROM latest
        """,
        ("2026-04-30",),
    )

    assert query.tables == ("metric_values",)


def test_count_star_is_allowed() -> None:
    query = SqlPolicy().validate("SELECT COUNT(*) AS total FROM metrics")
    assert "count" in query.functions


def test_oversized_limit_is_clamped() -> None:
    query = SqlPolicy().validate(
        "SELECT metric_code FROM metrics LIMIT 10000"
    )
    assert query.effective_limit == 200
    assert "LIMIT 200" in query.normalized_sql.upper()


@pytest.mark.parametrize(
    ("sql", "code"),
    [
        ("", SqlPolicyCode.EMPTY_SQL),
        ("SELECT (", SqlPolicyCode.PARSE_ERROR),
        (
            "SELECT metric_code FROM metrics; DELETE FROM metrics",
            SqlPolicyCode.MULTIPLE_STATEMENTS,
        ),
        ("DELETE FROM metrics", SqlPolicyCode.READ_ONLY_QUERY_REQUIRED),
        ("DROP TABLE metrics", SqlPolicyCode.READ_ONLY_QUERY_REQUIRED),
        ("PRAGMA table_info(metrics)", SqlPolicyCode.READ_ONLY_QUERY_REQUIRED),
        ("SELECT password_hash FROM users", SqlPolicyCode.TABLE_NOT_ALLOWED),
        ("SELECT name FROM sqlite_master", SqlPolicyCode.TABLE_NOT_ALLOWED),
        (
            "SELECT metric_code FROM main.metrics",
            SqlPolicyCode.QUALIFIED_TABLE_FORBIDDEN,
        ),
        ("SELECT * FROM metrics", SqlPolicyCode.SELECT_STAR_FORBIDDEN),
        (
            "SELECT unknown_column FROM metrics",
            SqlPolicyCode.COLUMN_NOT_ALLOWED,
        ),
        (
            "SELECT load_extension('x') FROM metrics",
            SqlPolicyCode.FUNCTION_NOT_ALLOWED,
        ),
        (
            "WITH RECURSIVE x AS (SELECT metric_code FROM metrics) "
            "SELECT metric_code FROM x",
            SqlPolicyCode.RECURSIVE_CTE_FORBIDDEN,
        ),
        (
            "SELECT a.metric_code FROM metrics a CROSS JOIN metrics b",
            SqlPolicyCode.CROSS_JOIN_FORBIDDEN,
        ),
        ("SELECT 1", SqlPolicyCode.TABLE_NOT_ALLOWED),
        (
            "/* harmless-looking prefix */ DROP TABLE metrics",
            SqlPolicyCode.READ_ONLY_QUERY_REQUIRED,
        ),
    ],
)
def test_unsafe_or_out_of_scope_sql_is_denied(
    sql: str,
    code: SqlPolicyCode,
) -> None:
    assert_denied(sql, code)


def test_parameter_count_must_match() -> None:
    assert_denied(
        "SELECT metric_code FROM metrics WHERE metric_code = ?",
        SqlPolicyCode.PARAMETER_MISMATCH,
    )


def test_multiple_parameterized_filters_are_not_treated_as_functions() -> None:
    """SQLGlot 的 AND 节点继承 Func，但策略不能把它当数据库函数。"""

    query = SqlPolicy().validate(
        """
        SELECT organization_name, metric_name, metric_value
        FROM v_metric_values
        WHERE organization_name = ?
          AND metric_name = ?
          AND data_date = ?
        """,
        ("江苏省A市农商行", "各项存款余额", "2025-06-15"),
    )

    assert query.parameter_count == 3
    assert "and" not in query.functions
    assert query.effective_limit == 200


def test_negative_limit_is_denied() -> None:
    assert_denied(
        "SELECT metric_code FROM metrics LIMIT -1",
        SqlPolicyCode.INVALID_LIMIT,
    )
