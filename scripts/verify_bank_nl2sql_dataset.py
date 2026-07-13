"""Verify the normalized files and generated SQL Agent development database."""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
from collections import Counter
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_DIR / "data" / "bank_nl2sql"
DATABASE_PATH = PROJECT_DIR / "backend" / "data" / "sql_agent_dev.db"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def scalar(connection: sqlite3.Connection, sql: str, parameters: tuple = ()):
    row = connection.execute(sql, parameters).fetchone()
    if row is None:
        raise AssertionError(f"query returned no row: {sql}")
    return row[0]


def main() -> None:
    manifest = json.loads((DATASET_DIR / "manifest.json").read_text(encoding="utf-8"))
    for file_name, expected_hash in manifest["files"].items():
        assert sha256(DATASET_DIR / file_name) == expected_hash, file_name
    uri = f"file:{DATABASE_PATH.as_posix()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        table_names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        required_tables = {
            "organizations",
            "metrics",
            "derived_dimensions",
            "metric_values",
            "dataset_metadata",
        }
        assert required_tables.issubset(table_names)
        assert "stocks" not in table_names
        assert "stock_prices" not in table_names
        assert "questions" not in table_names
        assert "nl2sql_questions" not in table_names

        for table_name in ("organizations", "metrics", "derived_dimensions", "metric_values"):
            actual = scalar(connection, f"SELECT COUNT(*) FROM {table_name}")
            assert actual == manifest["counts"][table_name], (table_name, actual)

        assert scalar(connection, "SELECT MIN(data_date) FROM metric_values") == "2024-12-31"
        assert scalar(connection, "SELECT MAX(data_date) FROM metric_values") == "2026-04-30"

        sample_cases = [
            ("ORG001", "ZB001", "2025-06-15", 42.02),
            ("ORG005", "ZB013", "2026-03-31", 1.02),
            ("ORG009", "ZB018", "2025-12-31", 211.0),
        ]
        for organization_code, metric_code, data_date, expected in sample_cases:
            actual = scalar(
                connection,
                """
                SELECT metric_value
                FROM metric_values
                WHERE organization_code = ? AND metric_code = ? AND data_date = ?
                """,
                (organization_code, metric_code, data_date),
            )
            assert abs(actual - expected) < 1e-9, (
                organization_code,
                metric_code,
                data_date,
                actual,
            )

        corporate_loan = scalar(
            connection,
            """
            SELECT metric_value FROM metric_values
            WHERE organization_code = 'ORG003' AND metric_code = 'ZB005'
              AND data_date = '2025-09-30'
            """,
        )
        total_loan = scalar(
            connection,
            """
            SELECT metric_value FROM metric_values
            WHERE organization_code = 'ORG003' AND metric_code = 'ZB002'
              AND data_date = '2025-09-30'
            """,
        )
        assert round(corporate_loan / total_loan * 100, 2) == 51.15

        try:
            connection.execute("CREATE TABLE forbidden_write (id INTEGER)")
        except sqlite3.OperationalError as error:
            assert "readonly" in str(error).lower()
        else:
            raise AssertionError("read-only database unexpectedly accepted a write")
    finally:
        connection.close()

    with (DATASET_DIR / "questions.csv").open(
        "r", encoding="utf-8", newline=""
    ) as handle:
        questions = list(csv.DictReader(handle))
    split_counts = Counter(row["split"] for row in questions)
    difficulty_counts = Counter(row["difficulty"] for row in questions)
    assert len(questions) == 200
    assert split_counts == {"训练集": 120, "验证集": 40, "测试集": 40}
    assert difficulty_counts == {"简单": 40, "普通": 100, "复杂": 60}

    print(
        json.dumps(
            {
                "status": "ok",
                "database": str(DATABASE_PATH),
                "metric_values": manifest["counts"]["metric_values"],
                "question_splits": dict(split_counts),
                "question_difficulties": dict(difficulty_counts),
                "evaluation_answers_in_query_database": False,
                "legacy_stock_tables_in_query_database": False,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
