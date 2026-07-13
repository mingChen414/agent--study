"""Create the read-only SQL Agent development database from normalized files."""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Iterable, Iterator, Mapping


PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATASET_DIR = PROJECT_DIR / "data" / "bank_nl2sql"
DEFAULT_DATABASE_PATH = PROJECT_DIR / "backend" / "data" / "sql_agent_dev.db"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET_DIR)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE_PATH)
    return parser.parse_args()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_files(dataset_dir: Path, manifest: Mapping[str, object]) -> None:
    file_hashes = manifest.get("files")
    if not isinstance(file_hashes, dict):
        raise ValueError("manifest.files must be an object")
    for file_name, expected_hash in file_hashes.items():
        path = dataset_dir / file_name
        if not path.is_file():
            raise FileNotFoundError(path)
        actual_hash = sha256(path)
        if actual_hash != expected_hash:
            raise ValueError(f"checksum mismatch: {file_name}")


def read_csv(path: Path) -> Iterator[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        yield from csv.DictReader(handle)


def read_gzip_csv(path: Path) -> Iterator[dict[str, str]]:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as handle:
        yield from csv.DictReader(handle)


def batched(rows: Iterable[tuple], size: int = 5000) -> Iterator[list[tuple]]:
    batch = []
    for row in rows:
        batch.append(row)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE organizations (
    organization_code TEXT PRIMARY KEY,
    organization_name TEXT NOT NULL UNIQUE
);

CREATE TABLE metrics (
    metric_code TEXT PRIMARY KEY,
    metric_name TEXT NOT NULL UNIQUE,
    metric_definition TEXT NOT NULL,
    unit TEXT NOT NULL,
    is_ratio INTEGER NOT NULL CHECK (is_ratio IN (0, 1)),
    ranking_direction TEXT NOT NULL CHECK (ranking_direction IN ('asc', 'desc')),
    supports_growth_rate INTEGER NOT NULL CHECK (supports_growth_rate IN (0, 1))
);

CREATE TABLE derived_dimensions (
    dimension_name TEXT PRIMARY KEY,
    definition TEXT NOT NULL
);

CREATE TABLE metric_values (
    data_date TEXT NOT NULL,
    metric_code TEXT NOT NULL,
    organization_code TEXT NOT NULL,
    metric_value REAL NOT NULL,
    PRIMARY KEY (data_date, metric_code, organization_code),
    FOREIGN KEY (metric_code) REFERENCES metrics(metric_code),
    FOREIGN KEY (organization_code) REFERENCES organizations(organization_code),
    CHECK (data_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')
);

CREATE TABLE dataset_metadata (
    metadata_key TEXT PRIMARY KEY,
    metadata_value TEXT NOT NULL
);

CREATE INDEX idx_metric_values_org_date
    ON metric_values (organization_code, data_date);
CREATE INDEX idx_metric_values_metric_date
    ON metric_values (metric_code, data_date);
CREATE INDEX idx_metric_values_date
    ON metric_values (data_date);

CREATE VIEW v_metric_values AS
SELECT
    mv.data_date,
    o.organization_code,
    o.organization_name,
    m.metric_code,
    m.metric_name,
    m.metric_definition,
    m.unit,
    m.is_ratio,
    m.ranking_direction,
    m.supports_growth_rate,
    mv.metric_value
FROM metric_values AS mv
JOIN organizations AS o
    ON o.organization_code = mv.organization_code
JOIN metrics AS m
    ON m.metric_code = mv.metric_code;
"""


def build_database(dataset_dir: Path, database_path: Path) -> dict[str, int]:
    manifest_path = dataset_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    validate_files(dataset_dir, manifest)

    database_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = database_path.with_suffix(database_path.suffix + ".tmp")
    if temporary_path.exists():
        temporary_path.unlink()

    connection = sqlite3.connect(temporary_path)
    try:
        connection.executescript(SCHEMA_SQL)
        connection.execute("PRAGMA journal_mode = OFF")
        connection.execute("PRAGMA synchronous = OFF")

        connection.executemany(
            "INSERT INTO organizations VALUES (?, ?)",
            (
                (row["organization_code"], row["organization_name"])
                for row in read_csv(dataset_dir / "organizations.csv")
            ),
        )
        connection.executemany(
            "INSERT INTO metrics VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                (
                    row["metric_code"],
                    row["metric_name"],
                    row["metric_definition"],
                    row["unit"],
                    int(row["is_ratio"]),
                    row["ranking_direction"],
                    int(row["supports_growth_rate"]),
                )
                for row in read_csv(dataset_dir / "metrics.csv")
            ),
        )
        connection.executemany(
            "INSERT INTO derived_dimensions VALUES (?, ?)",
            (
                (row["dimension_name"], row["definition"])
                for row in read_csv(dataset_dir / "derived_dimensions.csv")
            ),
        )

        metric_value_rows = (
            (
                row["data_date"],
                row["metric_code"],
                row["organization_code"],
                float(row["metric_value"]),
            )
            for row in read_gzip_csv(dataset_dir / "metric_values.csv.gz")
        )
        for batch in batched(metric_value_rows):
            connection.executemany(
                "INSERT INTO metric_values VALUES (?, ?, ?, ?)", batch
            )

        metadata = {
            "dataset": manifest["dataset"],
            "version": manifest["version"],
            "source_file": manifest["source_file"],
            "source_sha256": manifest["source_sha256"],
            "date_range": json.dumps(manifest["date_range"], ensure_ascii=False),
            "semantic_catalog": (dataset_dir / "semantic_catalog.json").read_text(
                encoding="utf-8"
            ),
        }
        connection.executemany(
            "INSERT INTO dataset_metadata VALUES (?, ?)", metadata.items()
        )
        connection.commit()

        counts = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("organizations", "metrics", "derived_dimensions", "metric_values")
        }
        expected_counts = manifest["counts"]
        for table, count in counts.items():
            if count != expected_counts[table]:
                raise ValueError(
                    f"row count mismatch for {table}: {count} != {expected_counts[table]}"
                )
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("foreign key check failed")
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise ValueError(f"SQLite integrity check failed: {integrity}")
    except Exception:
        connection.close()
        if temporary_path.exists():
            temporary_path.unlink()
        raise
    else:
        connection.close()

    os.replace(temporary_path, database_path)
    return counts


def main() -> None:
    args = parse_args()
    dataset_dir = args.dataset.resolve(strict=True)
    database_path = args.database.resolve()
    counts = build_database(dataset_dir, database_path)
    print(
        json.dumps(
            {
                "database": str(database_path),
                "counts": counts,
                "size_bytes": database_path.stat().st_size,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
