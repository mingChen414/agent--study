"""Build the normalized bank NL2SQL development dataset from the source workbook."""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Sequence

from openpyxl import load_workbook


REQUIRED_SHEETS = {
    "机构信息表",
    "指标清单表",
    "衍生维度说明",
    "指标数据表",
    "问题答案清单",
}

RATIO_METRICS = {"ZB012", "ZB013", "ZB015", "ZB016", "ZB017"}
LOWER_IS_BETTER_METRICS = {"ZB012", "ZB013", "ZB017"}
EXPECTED_SPLITS = {"训练集", "验证集", "测试集"}
EXPECTED_DIFFICULTIES = {"简单", "普通", "复杂"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Source .xlsx workbook")
    parser.add_argument("--output", type=Path, required=True, help="Normalized dataset directory")
    return parser.parse_args()


def iso_date(value: object) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    datetime.strptime(text, "%Y-%m-%d")
    return text


def non_empty_rows(rows: Iterable[Sequence[object]]) -> Iterable[Sequence[object]]:
    for row in rows:
        if any(value is not None and value != "" for value in row):
            yield row


def write_csv(path: Path, headers: Sequence[str], rows: Iterable[Sequence[object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(rows)


def write_gzip_csv(
    path: Path, headers: Sequence[str], rows: Iterable[Sequence[object]]
) -> None:
    with path.open("wb") as raw_handle:
        with gzip.GzipFile(
            filename="", mode="wb", fileobj=raw_handle, compresslevel=9, mtime=0
        ) as gzip_handle:
            with io.TextIOWrapper(gzip_handle, encoding="utf-8", newline="") as text_handle:
                writer = csv.writer(text_handle, lineterminator="\n")
                writer.writerow(headers)
                writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    args = parse_args()
    source = args.source.resolve(strict=True)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    workbook = load_workbook(source, read_only=True, data_only=True)
    missing_sheets = REQUIRED_SHEETS.difference(workbook.sheetnames)
    if missing_sheets:
        raise ValueError(f"missing required sheets: {sorted(missing_sheets)}")

    organizations = []
    for row in non_empty_rows(
        workbook["机构信息表"].iter_rows(min_row=2, values_only=True)
    ):
        organizations.append((str(row[0]).strip(), str(row[1]).strip()))

    metrics = []
    for row in non_empty_rows(
        workbook["指标清单表"].iter_rows(min_row=2, values_only=True)
    ):
        metric_code = str(row[0]).strip()
        metrics.append(
            (
                metric_code,
                str(row[1]).strip(),
                str(row[2]).strip(),
                str(row[3]).strip(),
                1 if metric_code in RATIO_METRICS else 0,
                "asc" if metric_code in LOWER_IS_BETTER_METRICS else "desc",
                0 if metric_code in RATIO_METRICS else 1,
            )
        )

    derived_dimensions = []
    for row in non_empty_rows(
        workbook["衍生维度说明"].iter_rows(min_row=2, values_only=True)
    ):
        derived_dimensions.append((str(row[0]).strip(), str(row[1]).strip()))

    organization_codes = {row[0] for row in organizations}
    metric_names = {row[0]: row[1] for row in metrics}
    if len(organization_codes) != len(organizations):
        raise ValueError("duplicate organization codes")
    if len(metric_names) != len(metrics):
        raise ValueError("duplicate metric codes")

    metric_value_rows = []
    metric_value_keys = set()
    dates = set()
    for row in non_empty_rows(
        workbook["指标数据表"].iter_rows(min_row=2, values_only=True)
    ):
        data_date = iso_date(row[0])
        metric_code = str(row[1]).strip()
        metric_name = str(row[2]).strip()
        organization_code = str(row[3]).strip()
        metric_value = float(row[4])

        if organization_code not in organization_codes:
            raise ValueError(f"unknown organization code: {organization_code}")
        if metric_code not in metric_names:
            raise ValueError(f"unknown metric code: {metric_code}")
        if metric_names[metric_code] != metric_name:
            raise ValueError(
                f"metric name mismatch for {metric_code}: {metric_name!r}"
            )

        key = (data_date, metric_code, organization_code)
        if key in metric_value_keys:
            raise ValueError(f"duplicate metric value key: {key}")
        metric_value_keys.add(key)
        dates.add(data_date)
        metric_value_rows.append((data_date, metric_code, organization_code, metric_value))

    expected_rows_per_date = len(organizations) * len(metrics)
    date_counts = Counter(row[0] for row in metric_value_rows)
    incomplete_dates = {
        current_date: count
        for current_date, count in date_counts.items()
        if count != expected_rows_per_date
    }
    if incomplete_dates:
        raise ValueError(f"incomplete metric dates: {incomplete_dates}")

    questions = []
    question_ids = set()
    split_counts = Counter()
    difficulty_counts = Counter()
    for row in non_empty_rows(
        workbook["问题答案清单"].iter_rows(min_row=2, values_only=True)
    ):
        question_id = str(row[0]).strip()
        split = str(row[1]).strip()
        difficulty = str(row[2]).strip()
        question = str(row[3]).strip()
        expected_answer = str(row[4]).strip()
        if question_id in question_ids:
            raise ValueError(f"duplicate question id: {question_id}")
        if split not in EXPECTED_SPLITS:
            raise ValueError(f"unexpected split: {split}")
        if difficulty not in EXPECTED_DIFFICULTIES:
            raise ValueError(f"unexpected difficulty: {difficulty}")
        question_ids.add(question_id)
        split_counts[split] += 1
        difficulty_counts[difficulty] += 1
        questions.append((question_id, split, difficulty, question, expected_answer))

    write_csv(
        output / "organizations.csv",
        ("organization_code", "organization_name"),
        organizations,
    )
    write_csv(
        output / "metrics.csv",
        (
            "metric_code",
            "metric_name",
            "metric_definition",
            "unit",
            "is_ratio",
            "ranking_direction",
            "supports_growth_rate",
        ),
        metrics,
    )
    write_csv(
        output / "derived_dimensions.csv",
        ("dimension_name", "definition"),
        derived_dimensions,
    )
    write_gzip_csv(
        output / "metric_values.csv.gz",
        ("data_date", "metric_code", "organization_code", "metric_value"),
        metric_value_rows,
    )
    write_csv(
        output / "questions.csv",
        ("question_id", "split", "difficulty", "question", "expected_answer"),
        questions,
    )

    semantic_catalog = {
        "version": "bank_metrics_v1",
        "dialect": "sqlite",
        "query_database": "sql_agent_dev.db",
        "allowed_objects": [
            "organizations",
            "metrics",
            "metric_values",
            "v_metric_values",
        ],
        "evaluation_only_files": ["questions.csv"],
        "relationships": [
            "metric_values.organization_code = organizations.organization_code",
            "metric_values.metric_code = metrics.metric_code",
        ],
        "rules": {
            "latest": "当前筛选范围内最大 data_date",
            "province_average": "同一日期、同一指标下 13 家机构的算术平均值",
            "lower_is_better_metrics": sorted(LOWER_IS_BETTER_METRICS),
            "growth_rate_not_supported_for": sorted(RATIO_METRICS),
            "better_performance": "排名前三",
            "worse_performance": "排名后四",
        },
        "metrics": [
            {
                "metric_code": row[0],
                "metric_name": row[1],
                "metric_definition": row[2],
                "unit": row[3],
                "is_ratio": bool(row[4]),
                "ranking_direction": row[5],
                "supports_growth_rate": bool(row[6]),
            }
            for row in metrics
        ],
        "derived_dimensions": [
            {"dimension_name": row[0], "definition": row[1]}
            for row in derived_dimensions
        ],
    }
    catalog_path = output / "semantic_catalog.json"
    catalog_path.write_text(
        json.dumps(semantic_catalog, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    generated_files = [
        "organizations.csv",
        "metrics.csv",
        "derived_dimensions.csv",
        "metric_values.csv.gz",
        "questions.csv",
        "semantic_catalog.json",
    ]
    manifest = {
        "dataset": "bank_nl2sql_development",
        "version": "1.0.0",
        "source_file": source.name,
        "source_sha256": sha256(source),
        "counts": {
            "organizations": len(organizations),
            "metrics": len(metrics),
            "derived_dimensions": len(derived_dimensions),
            "metric_values": len(metric_value_rows),
            "questions": len(questions),
        },
        "date_range": {"min": min(dates), "max": max(dates)},
        "question_splits": dict(sorted(split_counts.items())),
        "question_difficulties": dict(sorted(difficulty_counts.items())),
        "files": {name: sha256(output / name) for name in generated_files},
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
