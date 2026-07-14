"""SQL Loop 步骤结果的确定性业务校验。"""

from __future__ import annotations

from enum import Enum

from .contracts import LoopStep, OutputCardinality
from .result_store import StepResult


class ResultVerificationCode(str, Enum):
    EMPTY_RESULT = "EMPTY_RESULT"
    TRUNCATED_RESULT = "TRUNCATED_RESULT"
    ROW_COUNT_MISMATCH = "ROW_COUNT_MISMATCH"
    DATA_DATE_MISSING = "DATA_DATE_MISSING"
    DATA_DATE_MISMATCH = "DATA_DATE_MISMATCH"


class ResultVerificationError(RuntimeError):
    def __init__(
        self,
        code: ResultVerificationCode,
        safe_message: str,
    ) -> None:
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


class BusinessResultVerifier:
    """验证空结果、截断、业务总体数量和跨行数据日期。"""

    def verify(self, step: LoopStep, result: StepResult) -> None:
        if not isinstance(step, LoopStep):
            raise TypeError("step must be a LoopStep")
        if not isinstance(result, StepResult):
            raise TypeError("result must be a StepResult")
        if result.step_id != step.step_id or result.output != step.output:
            raise ValueError("result does not belong to step")

        guard = step.result_guard
        if result.row_count == 0 and not guard.allow_empty:
            self._raise(
                ResultVerificationCode.EMPTY_RESULT,
                "loop step returned no business data",
            )
        if result.truncated and not guard.allow_truncated:
            self._raise(
                ResultVerificationCode.TRUNCATED_RESULT,
                "loop step result was truncated and cannot support a complete answer",
            )
        if (
            guard.expected_row_count is not None
            and result.row_count != guard.expected_row_count
        ):
            self._raise(
                ResultVerificationCode.ROW_COUNT_MISMATCH,
                "loop step result does not contain the required business population",
            )
        if (
            guard.minimum_row_count is not None
            and result.row_count < guard.minimum_row_count
        ):
            self._raise(
                ResultVerificationCode.ROW_COUNT_MISMATCH,
                "loop step result is smaller than the required business population",
            )

        if guard.require_single_data_date:
            if step.output.cardinality is not OutputCardinality.ROWS:
                self._raise(
                    ResultVerificationCode.DATA_DATE_MISSING,
                    "single-date verification requires a row-set result",
                )
            if step.output.field(guard.data_date_field) is None:
                self._raise(
                    ResultVerificationCode.DATA_DATE_MISSING,
                    "result schema does not contain the required data date",
                )
            dates = {
                row[guard.data_date_field]
                for row in result.rows
                if row[guard.data_date_field] is not None
            }
            if len(dates) != 1:
                self._raise(
                    ResultVerificationCode.DATA_DATE_MISMATCH,
                    "loop step rows do not share one business data date",
                )

    @staticmethod
    def _raise(code: ResultVerificationCode, message: str) -> None:
        raise ResultVerificationError(code, message)
