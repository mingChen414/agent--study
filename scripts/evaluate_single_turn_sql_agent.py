"""运行单轮 SQL Agent 的离线案例评测并保存原始结果。

本脚本只从进程环境读取 ``QWEN_API_KEY``，不会把密钥写入评测文件。
它默认只评测数据集的测试集简单题，逐题记录结构化意图、终态和
数据库返回行；“是否真正回答问题”需要在报告阶段按业务口径复核。
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))


DEFAULT_DATASET = REPOSITORY_ROOT / "data" / "bank_nl2sql" / "questions.csv"
DEFAULT_OUTPUT = (
    REPOSITORY_ROOT
    / "reports"
    / "sql_agent_single_turn_simple_2026-07-14.json"
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="评测单轮自然语言 SQL Agent。",
    )
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--split",
        choices=("测试集", "验证集"),
        default="测试集",
        help="默认测试集；完成优化后可显式选择验证集做一次独立评估。",
    )
    parser.add_argument("--difficulty", default="简单")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="仅调试时限制案例数量。",
    )
    return parser.parse_args()


def load_cases(
    path: Path,
    *,
    splits: set[str],
    difficulty: str,
    limit: int | None,
) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source))

    cases = [
        row
        for row in rows
        if row["split"] in splits and row["difficulty"] == difficulty
    ]
    if limit is not None:
        if limit <= 0:
            raise ValueError("--limit 必须为正整数")
        cases = cases[:limit]
    return cases


def serialize_outcome(outcome: Any) -> dict[str, Any]:
    intent = outcome.intent
    result = outcome.result
    return {
        "status": outcome.status.value,
        "message": outcome.message,
        "error_code": outcome.error_code,
        "retryable": outcome.retryable,
        "intent": (
            intent.model_dump(mode="json") if intent is not None else None
        ),
        "result": (
            {
                "columns": list(result.columns),
                "rows": list(result.rows),
                "row_count": result.row_count,
                "truncated": result.truncated,
            }
            if result is not None
            else None
        ),
    }


def main() -> int:
    args = parse_args()
    # 默认测试集用于开发优化。验证集必须显式选择，并且评测完成后不得
    # 再根据它修改实现，否则它将不再是未见数据评估。
    splits = {args.split}
    cases = load_cases(
        args.dataset,
        splits=splits,
        difficulty=args.difficulty,
        limit=args.limit,
    )
    if not cases:
        raise RuntimeError("没有找到符合条件的评测案例")

    # 延迟导入确保启动进程传入的环境变量先被 backend.config 读取。
    from backend.dependencies import get_sql_agent_service
    from backend.security import Principal, Role

    service = get_sql_agent_service()
    principal = Principal(
        user_id=900001,
        username="sql-agent-evaluator",
        role=Role.ADMIN,
    )

    started = time.perf_counter()
    records: list[dict[str, Any]] = []
    for index, case in enumerate(cases, start=1):
        case_started = time.perf_counter()
        try:
            outcome = service.ask(
                principal=principal,
                question=case["question"],
            )
            observed = serialize_outcome(outcome)
        except Exception as error:  # 保留单题故障，不中断整批评测。
            observed = {
                "status": "runner_error",
                "message": str(error),
                "error_type": type(error).__name__,
                "error_code": None,
                "retryable": False,
                "intent": None,
                "result": None,
            }

        elapsed_ms = round((time.perf_counter() - case_started) * 1000)
        records.append(
            {
                "question_id": case["question_id"],
                "split": case["split"],
                "difficulty": case["difficulty"],
                "question": case["question"],
                "expected_answer": case["expected_answer"],
                "elapsed_ms": elapsed_ms,
                **observed,
            }
        )
        print(
            f"[{index:02d}/{len(cases):02d}] "
            f"{case['question_id']} {observed['status']} {elapsed_ms}ms",
            flush=True,
        )

    payload = {
        "evaluation": "single-turn-sql-agent/simple/v1",
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "dataset": str(args.dataset.relative_to(REPOSITORY_ROOT)),
        "filters": {
            "splits": sorted(splits),
            "difficulty": args.difficulty,
        },
        "case_count": len(records),
        "duration_ms": round((time.perf_counter() - started) * 1000),
        "records": records,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    print(f"结果已保存：{args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
