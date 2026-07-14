"""请求级 SQL Loop 中间结果存储与类型化绑定。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping, NoReturn, Sequence

from .contracts import (
    ExecutionPlan,
    LoopStep,
    OutputCardinality,
    StepInputBinding,
    StepOutputField,
    StepOutputSpec,
    ValueType,
)
from .policies import LoopPolicy


class ResultStoreCode(str, Enum):
    UNKNOWN_STEP = "UNKNOWN_STEP"
    DUPLICATE_RESULT = "DUPLICATE_RESULT"
    RESULT_SHAPE_MISMATCH = "RESULT_SHAPE_MISMATCH"
    RESULT_TYPE_MISMATCH = "RESULT_TYPE_MISMATCH"
    RESULT_TOO_LARGE = "RESULT_TOO_LARGE"
    RESULT_NOT_READY = "RESULT_NOT_READY"
    BINDING_FIELD_NOT_FOUND = "BINDING_FIELD_NOT_FOUND"


class ResultStoreError(RuntimeError):
    def __init__(self, code: ResultStoreCode, safe_message: str) -> None:
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


StoredValue = str | int | Decimal | date | bool | None


@dataclass(frozen=True, slots=True)
class StepResult:
    step_id: str
    output: StepOutputSpec
    scalar: Mapping[str, StoredValue] | None
    rows: tuple[Mapping[str, StoredValue], ...]
    truncated: bool
    result_bytes: int

    @property
    def row_count(self) -> int:
        if self.output.cardinality is OutputCardinality.SCALAR:
            return 1 if self.scalar is not None else 0
        return len(self.rows)


@dataclass(frozen=True, slots=True)
class ResolvedBinding:
    binding: StepInputBinding
    cardinality: OutputCardinality
    value: Any
    field: StepOutputField | None

    @property
    def unit(self) -> str | None:
        return self.field.unit if self.field is not None else None


class ResultStore:
    """每次 Loop 创建一个实例；不跨请求、用户或目录版本共享。"""

    def __init__(
        self,
        *,
        trace_id: str,
        owner_user_id: int,
        plan: ExecutionPlan,
        policy: LoopPolicy,
    ) -> None:
        if not isinstance(trace_id, str) or not trace_id.strip():
            raise ValueError("trace_id must not be empty")
        if (
            not isinstance(owner_user_id, int)
            or isinstance(owner_user_id, bool)
            or owner_user_id <= 0
        ):
            raise ValueError("owner_user_id must be a positive integer")
        if not isinstance(plan, ExecutionPlan):
            raise TypeError("plan must be an ExecutionPlan")
        if not isinstance(policy, LoopPolicy):
            raise TypeError("policy must be a LoopPolicy")
        self._trace_id = trace_id.strip()
        self._owner_user_id = owner_user_id
        self._plan = plan
        self._policy = policy
        self._steps = {step.step_id: step for step in plan.steps}
        self._results: dict[str, StepResult] = {}
        self._total_bytes = 0

    @property
    def trace_id(self) -> str:
        return self._trace_id

    @property
    def owner_user_id(self) -> int:
        return self._owner_user_id

    @property
    def catalog_version(self) -> str:
        return self._plan.catalog_version

    @property
    def total_bytes(self) -> int:
        return self._total_bytes

    def contains(self, step_id: str) -> bool:
        return step_id in self._results

    def put(
        self,
        *,
        step: LoopStep,
        payload: Mapping[str, Any] | Sequence[Mapping[str, Any]],
        truncated: bool = False,
        result_bytes: int | None = None,
    ) -> StepResult:
        expected = self._steps.get(step.step_id)
        if expected is None or expected != step:
            self._raise(
                ResultStoreCode.UNKNOWN_STEP,
                "result step does not belong to this loop plan",
            )
        if step.step_id in self._results:
            self._raise(
                ResultStoreCode.DUPLICATE_RESULT,
                "loop step result cannot be overwritten",
            )
        if not isinstance(truncated, bool):
            raise TypeError("truncated must be bool")

        scalar: Mapping[str, StoredValue] | None = None
        rows: tuple[Mapping[str, StoredValue], ...] = ()
        if step.output.cardinality is OutputCardinality.SCALAR:
            record = self._coerce_single_record(payload)
            scalar = self._normalize_record(step.output, record)
        else:
            if isinstance(payload, Mapping) or isinstance(
                payload,
                (str, bytes, bytearray),
            ):
                self._shape_error("row-set result must be a sequence of records")
            try:
                records = tuple(payload)
            except TypeError:
                self._shape_error("row-set result must be a sequence of records")
            rows = tuple(
                self._normalize_record(step.output, record) for record in records
            )

        calculated_bytes = self._serialized_size(scalar, rows)
        if result_bytes is None:
            stored_bytes = calculated_bytes
        else:
            if (
                not isinstance(result_bytes, int)
                or isinstance(result_bytes, bool)
                or result_bytes < 0
            ):
                raise ValueError("result_bytes must be a non-negative integer")
            stored_bytes = max(result_bytes, calculated_bytes)
        if self._total_bytes + stored_bytes > self._policy.max_total_result_bytes:
            self._raise(
                ResultStoreCode.RESULT_TOO_LARGE,
                "loop intermediate results exceed the configured byte budget",
            )

        result = StepResult(
            step_id=step.step_id,
            output=step.output,
            scalar=scalar,
            rows=rows,
            truncated=truncated,
            result_bytes=stored_bytes,
        )
        self._results[step.step_id] = result
        self._total_bytes += stored_bytes
        return result

    def get(self, step_id: str) -> StepResult:
        result = self._results.get(step_id)
        if result is None:
            self._raise(
                ResultStoreCode.RESULT_NOT_READY,
                "loop step result is not available",
            )
        return result

    def resolve(self, binding: StepInputBinding) -> ResolvedBinding:
        result = self.get(binding.source_step_id)
        field = None
        if binding.source_field is not None:
            field = result.output.field(binding.source_field)
            if field is None:
                self._raise(
                    ResultStoreCode.BINDING_FIELD_NOT_FOUND,
                    "binding field does not exist in source result",
                )
            if result.output.cardinality is OutputCardinality.SCALAR:
                assert result.scalar is not None
                value: Any = result.scalar[field.name]
            else:
                value = tuple(row[field.name] for row in result.rows)
        elif result.output.cardinality is OutputCardinality.SCALAR:
            assert result.scalar is not None
            if len(result.output.fields) == 1:
                field = result.output.fields[0]
                value = result.scalar[field.name]
            else:
                value = result.scalar
        else:
            value = result.rows
        return ResolvedBinding(
            binding=binding,
            cardinality=result.output.cardinality,
            value=value,
            field=field,
        )

    def ordered_results(self) -> tuple[StepResult, ...]:
        return tuple(
            self._results[step.step_id]
            for step in self._plan.steps
            if step.step_id in self._results
        )

    def _coerce_single_record(
        self,
        payload: Mapping[str, Any] | Sequence[Mapping[str, Any]],
    ) -> Mapping[str, Any]:
        if isinstance(payload, Mapping):
            return payload
        if isinstance(payload, (str, bytes, bytearray)):
            self._shape_error("scalar result must contain exactly one record")
        try:
            records = tuple(payload)
        except TypeError:
            self._shape_error("scalar result must contain exactly one record")
        if len(records) != 1 or not isinstance(records[0], Mapping):
            self._shape_error("scalar result must contain exactly one record")
        return records[0]

    def _normalize_record(
        self,
        output: StepOutputSpec,
        record: Mapping[str, Any],
    ) -> Mapping[str, StoredValue]:
        if not isinstance(record, Mapping):
            self._shape_error("result row must be a mapping")
        expected = {field.name for field in output.fields}
        if set(record) != expected:
            self._shape_error("result fields do not match the declared output schema")
        normalized = {
            field.name: self._normalize_value(field, record[field.name])
            for field in output.fields
        }
        return MappingProxyType(normalized)

    def _normalize_value(
        self,
        field: StepOutputField,
        value: Any,
    ) -> StoredValue:
        if value is None:
            if field.nullable:
                return None
            self._type_error(field.name)
        if field.value_type is ValueType.TEXT:
            if isinstance(value, str):
                return value
            self._type_error(field.name)
        if field.value_type is ValueType.INTEGER:
            if isinstance(value, int) and not isinstance(value, bool):
                return value
            self._type_error(field.name)
        if field.value_type is ValueType.DECIMAL:
            if isinstance(value, bool) or not isinstance(
                value,
                (str, int, float, Decimal),
            ):
                self._type_error(field.name)
            try:
                decimal_value = Decimal(str(value))
            except (InvalidOperation, ValueError):
                self._type_error(field.name)
            if not decimal_value.is_finite():
                self._type_error(field.name)
            return decimal_value
        if field.value_type is ValueType.DATE:
            if isinstance(value, date):
                return value
            if isinstance(value, str):
                try:
                    return date.fromisoformat(value)
                except ValueError:
                    pass
            self._type_error(field.name)
        if field.value_type is ValueType.BOOLEAN:
            if isinstance(value, bool):
                return value
            self._type_error(field.name)
        self._type_error(field.name)

    @staticmethod
    def _serialized_size(
        scalar: Mapping[str, StoredValue] | None,
        rows: tuple[Mapping[str, StoredValue], ...],
    ) -> int:
        payload: Any = dict(scalar) if scalar is not None else [dict(row) for row in rows]
        return len(
            json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":"),
                default=str,
            ).encode("utf-8")
        )

    def _shape_error(self, message: str) -> NoReturn:
        self._raise(ResultStoreCode.RESULT_SHAPE_MISMATCH, message)

    def _type_error(self, field_name: str) -> NoReturn:
        self._raise(
            ResultStoreCode.RESULT_TYPE_MISMATCH,
            f"result field {field_name} has an invalid value type",
        )

    @staticmethod
    def _raise(code: ResultStoreCode, message: str) -> NoReturn:
        raise ResultStoreError(code, message)
