"""在任何模型调用、SQL 生成或数据库访问前校验 Loop 计划。"""

from __future__ import annotations

from dataclasses import dataclass

from backend.nl2sql.models import IntentType
from backend.nl2sql.models import RankingDirection

from .contracts import (
    BusinessOperation,
    ExecutionPlan,
    LoopStep,
    OutputCardinality,
    StepInputBinding,
    StepOutputField,
    StepOutputSpec,
    ValueType,
)
from .errors import LoopPlanCode, LoopPlanError
from .policies import LoopPolicy


@dataclass(frozen=True, slots=True)
class ValidatedLoopPlan:
    plan: ExecutionPlan
    execution_order: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _BoundValue:
    output: StepOutputSpec
    field: StepOutputField | None

    @property
    def cardinality(self) -> OutputCardinality:
        return self.output.cardinality


class LoopPlanValidator:
    """校验资源预算、依赖图、类型绑定和受控业务动作。"""

    def __init__(
        self,
        *,
        policy: LoopPolicy | None = None,
        active_catalog_version: str | None = None,
    ) -> None:
        self._policy = policy or LoopPolicy()
        if active_catalog_version is not None and (
            not isinstance(active_catalog_version, str)
            or not active_catalog_version.strip()
        ):
            raise ValueError("active_catalog_version must not be empty")
        self._active_catalog_version = (
            active_catalog_version.strip()
            if active_catalog_version is not None
            else None
        )

    @property
    def policy(self) -> LoopPolicy:
        return self._policy

    def validate(self, plan: ExecutionPlan) -> ValidatedLoopPlan:
        if not isinstance(plan, ExecutionPlan):
            raise TypeError("plan must be an ExecutionPlan")
        if (
            self._active_catalog_version is not None
            and plan.catalog_version != self._active_catalog_version
        ):
            self._raise(
                LoopPlanCode.CATALOG_MISMATCH,
                "loop plan catalog version does not match active catalog",
            )
        if len(plan.steps) > self._policy.max_steps:
            self._raise(
                LoopPlanCode.TOO_MANY_STEPS,
                "loop plan exceeds the configured step budget",
            )

        by_id = self._index_steps(plan)
        self._validate_final_step(plan, by_id)
        execution_order = self._topological_order(plan.steps, by_id)
        self._validate_all_steps_reach_final(plan, by_id)

        query_count = sum(
            step.operation is BusinessOperation.QUERY for step in plan.steps
        )
        if query_count > self._policy.max_query_steps:
            self._raise(
                LoopPlanCode.TOO_MANY_QUERIES,
                "loop plan exceeds the configured SQL execution budget",
            )

        for step_id in execution_order:
            self._validate_step(by_id[step_id], by_id)
        return ValidatedLoopPlan(plan=plan, execution_order=execution_order)

    def _index_steps(self, plan: ExecutionPlan) -> dict[str, LoopStep]:
        by_id: dict[str, LoopStep] = {}
        for step in plan.steps:
            if step.step_id in by_id:
                self._raise(
                    LoopPlanCode.DUPLICATE_STEP_ID,
                    "loop plan contains duplicate step ids",
                    step.step_id,
                )
            by_id[step.step_id] = step
        return by_id

    def _validate_final_step(
        self,
        plan: ExecutionPlan,
        by_id: dict[str, LoopStep],
    ) -> None:
        final = by_id.get(plan.final_step_id)
        if final is None:
            self._raise(
                LoopPlanCode.FINAL_STEP_NOT_FOUND,
                "loop plan final step does not exist",
            )
        assert final is not None
        if final.operation is not BusinessOperation.ANSWER:
            self._raise(
                LoopPlanCode.FINAL_STEP_NOT_ANSWER,
                "loop plan final step must produce the user answer",
                final.step_id,
            )
        answer_steps = tuple(
            step for step in plan.steps if step.operation is BusinessOperation.ANSWER
        )
        if len(answer_steps) != 1:
            self._raise(
                LoopPlanCode.MULTIPLE_ANSWER_STEPS,
                "loop plan must contain exactly one answer step",
            )

    def _topological_order(
        self,
        steps: tuple[LoopStep, ...],
        by_id: dict[str, LoopStep],
    ) -> tuple[str, ...]:
        indegree = {step.step_id: 0 for step in steps}
        dependents = {step.step_id: [] for step in steps}
        for step in steps:
            for dependency in step.depends_on:
                if dependency == step.step_id:
                    self._raise(
                        LoopPlanCode.SELF_DEPENDENCY,
                        "loop step cannot depend on itself",
                        step.step_id,
                    )
                if dependency not in by_id:
                    self._raise(
                        LoopPlanCode.UNKNOWN_DEPENDENCY,
                        "loop step references an unknown dependency",
                        step.step_id,
                    )
                indegree[step.step_id] += 1
                dependents[dependency].append(step.step_id)

        ready = [step.step_id for step in steps if indegree[step.step_id] == 0]
        order: list[str] = []
        while ready:
            step_id = ready.pop(0)
            order.append(step_id)
            for dependent in dependents[step_id]:
                indegree[dependent] -= 1
                if indegree[dependent] == 0:
                    ready.append(dependent)
        if len(order) != len(steps):
            self._raise(
                LoopPlanCode.CYCLIC_DEPENDENCY,
                "loop plan contains a dependency cycle",
            )
        return tuple(order)

    def _validate_all_steps_reach_final(
        self,
        plan: ExecutionPlan,
        by_id: dict[str, LoopStep],
    ) -> None:
        required: set[str] = set()
        stack = [plan.final_step_id]
        while stack:
            step_id = stack.pop()
            if step_id in required:
                continue
            required.add(step_id)
            stack.extend(by_id[step_id].depends_on)
        unused = set(by_id) - required
        if unused:
            self._raise(
                LoopPlanCode.UNUSED_STEP,
                "loop plan contains steps that do not contribute to the final answer",
            )

    def _validate_step(
        self,
        step: LoopStep,
        by_id: dict[str, LoopStep],
    ) -> None:
        bindings = self._resolve_bindings(step, by_id)
        self._validate_operation_metadata(step)

        if step.operation is BusinessOperation.QUERY:
            intent = step.query_intent
            if (
                intent is None
                or intent.intent_type is not IntentType.DATA_QUERY
                or not intent.is_ready
            ):
                self._raise(
                    LoopPlanCode.INVALID_QUERY_INTENT,
                    "query step requires a ready read-only query intent",
                    step.step_id,
                )
            if step.depends_on or step.input_bindings:
                self._invalid_operation(
                    step,
                    "v1 query steps cannot consume dynamic previous-step values",
                )
            return
        if step.query_intent is not None:
            self._invalid_operation(step, "non-query step must not carry query intent")

        validators = {
            BusinessOperation.RATIO: self._validate_ratio,
            BusinessOperation.DIFFERENCE: self._validate_difference,
            BusinessOperation.AVERAGE: self._validate_average,
            BusinessOperation.FILTER_BY_THRESHOLD: self._validate_filter,
            BusinessOperation.RANK: self._validate_rank,
            BusinessOperation.COUNT: self._validate_count,
            BusinessOperation.ANSWER: self._validate_answer,
        }
        validators[step.operation](step, bindings)

    def _resolve_bindings(
        self,
        step: LoopStep,
        by_id: dict[str, LoopStep],
    ) -> dict[str, _BoundValue]:
        resolved: dict[str, _BoundValue] = {}
        for binding in step.input_bindings:
            if binding.source_step_id not in step.depends_on:
                self._raise(
                    LoopPlanCode.BINDING_SOURCE_NOT_DEPENDENCY,
                    "binding source must be an explicit direct dependency",
                    step.step_id,
                )
            source = by_id[binding.source_step_id]
            field = None
            if binding.source_field is not None:
                field = source.output.field(binding.source_field)
                if field is None:
                    self._raise(
                        LoopPlanCode.BINDING_FIELD_NOT_FOUND,
                        "binding references an unknown source output field",
                        step.step_id,
                    )
            elif (
                source.output.cardinality is OutputCardinality.SCALAR
                and len(source.output.fields) == 1
            ):
                field = source.output.fields[0]
            resolved[binding.target_name] = _BoundValue(
                output=source.output,
                field=field,
            )
        return resolved

    def _validate_operation_metadata(self, step: LoopStep) -> None:
        field_operations = {
            BusinessOperation.FILTER_BY_THRESHOLD,
            BusinessOperation.RANK,
        }
        if (step.operation in field_operations) != (step.operation_field is not None):
            self._invalid_operation(
                step,
                "operation_field is required only for filter and rank steps",
            )
        if (
            step.operation is BusinessOperation.FILTER_BY_THRESHOLD
        ) != (step.filter_operator is not None):
            self._invalid_operation(
                step,
                "filter_operator is required only for threshold filter step",
            )
        if (step.operation is BusinessOperation.RANK) != (
            step.ranking_direction is not None
        ):
            self._invalid_operation(
                step,
                "ranking_direction is required only for rank step",
            )

    def _validate_ratio(
        self,
        step: LoopStep,
        bindings: dict[str, _BoundValue],
    ) -> None:
        self._require_exact_targets(step, bindings, {"numerator", "denominator"})
        numerator = self._require_scalar_numeric(step, bindings["numerator"])
        denominator = self._require_scalar_numeric(step, bindings["denominator"])
        if numerator.unit != denominator.unit:
            self._unit_mismatch(step, "ratio inputs must use the same unit")
        output = self._require_output_field(step, "ratio_value", ValueType.DECIMAL)
        self._require_exact_output_fields(step, {"ratio_value"})
        self._require_scalar_output(step)
        if output.unit != "%":
            self._unit_mismatch(step, "ratio output unit must be %")

    def _validate_difference(
        self,
        step: LoopStep,
        bindings: dict[str, _BoundValue],
    ) -> None:
        self._require_exact_targets(step, bindings, {"left", "right"})
        left = self._require_scalar_numeric(step, bindings["left"])
        right = self._require_scalar_numeric(step, bindings["right"])
        if left.unit != right.unit:
            self._unit_mismatch(step, "difference inputs must use the same unit")
        output = self._require_output_field(step, "difference_value")
        self._require_exact_output_fields(step, {"difference_value"})
        self._require_scalar_output(step)
        if not output.value_type.is_numeric:
            self._type_mismatch(step, "difference output must be numeric")
        if output.unit != left.unit:
            self._unit_mismatch(step, "difference output must preserve input unit")

    def _validate_average(
        self,
        step: LoopStep,
        bindings: dict[str, _BoundValue],
    ) -> None:
        self._require_exact_targets(step, bindings, {"values"})
        values = bindings["values"]
        field = self._require_rows_numeric(step, values)
        output = self._require_output_field(step, "average_value")
        self._require_exact_output_fields(step, {"average_value"})
        self._require_scalar_output(step)
        if not output.value_type.is_numeric:
            self._type_mismatch(step, "average output must be numeric")
        if output.unit != field.unit:
            self._unit_mismatch(step, "average output must preserve input unit")

    def _validate_filter(
        self,
        step: LoopStep,
        bindings: dict[str, _BoundValue],
    ) -> None:
        self._require_exact_targets(step, bindings, {"rows", "threshold"})
        rows = self._require_whole_rows(step, bindings["rows"])
        threshold = self._require_scalar_numeric(step, bindings["threshold"])
        assert step.operation_field is not None
        comparison_field = rows.field(step.operation_field)
        if comparison_field is None:
            self._raise(
                LoopPlanCode.BINDING_FIELD_NOT_FOUND,
                "filter field does not exist in source rows",
                step.step_id,
            )
        if not comparison_field.value_type.is_numeric:
            self._type_mismatch(step, "threshold filter field must be numeric")
        if comparison_field.unit != threshold.unit:
            self._unit_mismatch(step, "filter field and threshold units must match")
        if step.output.cardinality is not OutputCardinality.ROWS:
            self._invalid_output(step, "filter output must be rows")

    def _validate_rank(
        self,
        step: LoopStep,
        bindings: dict[str, _BoundValue],
    ) -> None:
        self._require_exact_targets(step, bindings, {"rows"})
        rows = self._require_whole_rows(step, bindings["rows"])
        assert step.operation_field is not None
        rank_field = rows.field(step.operation_field)
        if rank_field is None:
            self._raise(
                LoopPlanCode.BINDING_FIELD_NOT_FOUND,
                "rank field does not exist in source rows",
                step.step_id,
            )
        if not rank_field.value_type.is_numeric:
            self._type_mismatch(step, "rank field must be numeric")
        if step.ranking_direction not in {
            RankingDirection.HIGHEST,
            RankingDirection.LOWEST,
        }:
            self._invalid_operation(
                step,
                "best or worst must be resolved through the semantic catalog before ranking",
            )
        self._require_output_field(step, "rank", ValueType.INTEGER)
        if step.output.cardinality is not OutputCardinality.ROWS:
            self._invalid_output(step, "rank output must be rows")

    def _validate_count(
        self,
        step: LoopStep,
        bindings: dict[str, _BoundValue],
    ) -> None:
        self._require_exact_targets(step, bindings, {"rows"})
        self._require_whole_rows(step, bindings["rows"])
        self._require_output_field(step, "count", ValueType.INTEGER)
        self._require_exact_output_fields(step, {"count"})
        self._require_scalar_output(step)

    def _validate_answer(
        self,
        step: LoopStep,
        bindings: dict[str, _BoundValue],
    ) -> None:
        if not bindings:
            self._invalid_operation(step, "answer step requires evidence bindings")
        self._require_output_field(step, "answer", ValueType.TEXT)
        self._require_exact_output_fields(step, {"answer"})
        self._require_scalar_output(step)

    def _require_exact_targets(
        self,
        step: LoopStep,
        bindings: dict[str, _BoundValue],
        expected: set[str],
    ) -> None:
        if set(bindings) != expected:
            self._invalid_operation(
                step,
                "business operation has missing or unexpected input bindings",
            )

    def _require_scalar_numeric(
        self,
        step: LoopStep,
        value: _BoundValue,
    ) -> StepOutputField:
        if value.cardinality is not OutputCardinality.SCALAR or value.field is None:
            self._type_mismatch(step, "operation requires a scalar numeric input")
        assert value.field is not None
        if not value.field.value_type.is_numeric:
            self._type_mismatch(step, "operation requires a scalar numeric input")
        return value.field

    def _require_rows_numeric(
        self,
        step: LoopStep,
        value: _BoundValue,
    ) -> StepOutputField:
        if value.cardinality is not OutputCardinality.ROWS or value.field is None:
            self._type_mismatch(step, "operation requires a numeric column from rows")
        assert value.field is not None
        if not value.field.value_type.is_numeric:
            self._type_mismatch(step, "operation requires a numeric column from rows")
        return value.field

    def _require_whole_rows(
        self,
        step: LoopStep,
        value: _BoundValue,
    ) -> StepOutputSpec:
        if value.cardinality is not OutputCardinality.ROWS or value.field is not None:
            self._type_mismatch(step, "operation requires a complete row-set input")
        return value.output

    def _require_output_field(
        self,
        step: LoopStep,
        name: str,
        value_type: ValueType | None = None,
    ) -> StepOutputField:
        field = step.output.field(name)
        if field is None:
            self._invalid_output(step, f"operation output requires field {name}")
        assert field is not None
        if value_type is not None and field.value_type is not value_type:
            self._type_mismatch(step, f"output field {name} has invalid type")
        return field

    def _require_scalar_output(self, step: LoopStep) -> None:
        if step.output.cardinality is not OutputCardinality.SCALAR:
            self._invalid_output(step, "operation output must be scalar")

    def _require_exact_output_fields(
        self,
        step: LoopStep,
        expected: set[str],
    ) -> None:
        if {field.name for field in step.output.fields} != expected:
            self._invalid_output(
                step,
                "business operation output contains unexpected fields",
            )

    def _invalid_operation(self, step: LoopStep, message: str) -> None:
        self._raise(LoopPlanCode.INVALID_OPERATION, message, step.step_id)

    def _invalid_output(self, step: LoopStep, message: str) -> None:
        self._raise(LoopPlanCode.INVALID_OUTPUT, message, step.step_id)

    def _type_mismatch(self, step: LoopStep, message: str) -> None:
        self._raise(LoopPlanCode.TYPE_MISMATCH, message, step.step_id)

    def _unit_mismatch(self, step: LoopStep, message: str) -> None:
        self._raise(LoopPlanCode.UNIT_MISMATCH, message, step.step_id)

    @staticmethod
    def _raise(
        code: LoopPlanCode,
        message: str,
        step_id: str | None = None,
    ) -> None:
        raise LoopPlanError(code, message, step_id=step_id)
