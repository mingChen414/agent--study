"""使用真实模型运行银行 SQL Loop 的完整测试集并保存原始输出。"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))


DEFAULT_DATASET = REPOSITORY_ROOT / "data" / "bank_nl2sql" / "questions.csv"
DEFAULT_OUTPUT = (
    REPOSITORY_ROOT
    / "reports"
    / "sql_loop_full_test_set_2026-07-14.json"
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行 SQL Loop 测试集评测。")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--limit", type=int, default=None)
    return parser.parse_args()


def load_test_cases(path: Path, limit: int | None) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source))
    cases = [row for row in rows if row["split"] == "测试集"]
    if limit is not None:
        if limit <= 0:
            raise ValueError("--limit 必须是正整数")
        cases = cases[:limit]
    return cases


def main() -> int:
    args = parse_args()
    cases = load_test_cases(args.dataset, args.limit)

    from backend.dependencies import get_sql_loop_service
    from backend.nl2sql.loop import (
        ExpectedAnswerType,
        LoopGoal,
        LoopPlanError,
        TaskPlanningError,
    )
    from backend.security import Principal, Role

    service = get_sql_loop_service()
    principal = Principal(
        user_id=900004,
        username="sql-loop-evaluator",
        role=Role.ADMIN,
    )

    started = time.perf_counter()
    records = []
    for index, case in enumerate(cases, start=1):
        case_started = time.perf_counter()
        try:
            outcome = service.run(
                principal=principal,
                goal=LoopGoal(
                    source_question=case["question"],
                    expected_answer_type=ExpectedAnswerType.SUMMARY,
                ),
            )
            answer = None
            if outcome.final_result is not None:
                assert outcome.final_result.scalar is not None
                answer = outcome.final_result.scalar.get("answer")
            observed = {
                "status": outcome.status.value,
                "answer": answer,
                "error_code": outcome.error_code,
                "retryable": outcome.retryable,
                "sql_attempts": outcome.state.sql_attempts,
                "model_calls": outcome.state.model_calls,
                "step_statuses": [
                    step.status.value for step in outcome.state.steps
                ],
            }
        except TaskPlanningError as error:
            observed = {
                "status": "planning_error",
                "answer": None,
                "error_code": error.code.value,
                "retryable": error.retryable,
                "sql_attempts": 0,
                "model_calls": None,
                "step_statuses": [],
            }
        except LoopPlanError as error:
            observed = {
                "status": "plan_rejected",
                "answer": None,
                "error_code": error.code.value,
                "retryable": False,
                "sql_attempts": 0,
                "model_calls": None,
                "step_statuses": [],
            }
        except Exception as error:
            observed = {
                "status": "runner_error",
                "answer": None,
                "error_code": type(error).__name__,
                "retryable": False,
                "sql_attempts": 0,
                "model_calls": None,
                "step_statuses": [],
            }
        elapsed_ms = round((time.perf_counter() - case_started) * 1000)
        records.append(
            {
                "question_id": case["question_id"],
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
        "evaluation": "sql-loop/full-test-set/v1",
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "dataset": str(args.dataset.relative_to(REPOSITORY_ROOT)),
        "split": "测试集",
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
