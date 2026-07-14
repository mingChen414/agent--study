"""SQL 查询步骤与本地确定性业务步骤的统一执行入口。"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, DivisionByZero, InvalidOperation, ROUND_HALF_UP
from enum import Enum
from typing import Any, Mapping, Protocol, Sequence

from backend.nl2sql.models import FilterOperator, RankingDirection
from backend.nl2sql.query_planner import QueryPlanningError
from backend.nl2sql.sql_generator import GeneratedQuery
from backend.nl2sql.sql_generator.errors import SqlGenerationError
from backend.security import (
    AuditUnavailable,
    GatewayDenied,
    Principal,
)
from backend.services import ExecutionCode, ExecutionError

from .contracts import (
    BusinessOperation,
    LoopGoal,
    LoopStep,
    OutputCardinality,
)
from .policies import LoopFailureKind
from .result_store import ResolvedBinding, ResultStore


class StepExecutionCode(str, Enum):
    QUERY_PLANNING_FAILED = "QUERY_PLANNING_FAILED"
    SQL_GENERATION_FAILED = "SQL_GENERATION_FAILED"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    AUDIT_UNAVAILABLE = "AUDIT_UNAVAILABLE"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    QUERY_TIMEOUT = "QUERY_TIMEOUT"
    QUERY_FAILED = "QUERY_FAILED"
    LOCAL_INPUT_INVALID = "LOCAL_INPUT_INVALID"
    DIVISION_BY_ZERO = "DIVISION_BY_ZERO"
    EMPTY_CALCULATION_INPUT = "EMPTY_CALCULATION_INPUT"
    UNSUPPORTED_OPERATION = "UNSUPPORTED_OPERATION"


class StepExecutionError(RuntimeError):
    def __init__(
        self,
        code: StepExecutionCode,
        safe_message: str,
        *,
        failure_kind: LoopFailureKind,
        retryable: bool = False,
    ) -> None:
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message
        self.failure_kind = failure_kind
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class StepExecutionOutput:
    payload: Mapping[str, Any] | Sequence[Mapping[str, Any]]
    truncated: bool = False
    result_bytes: int | None = None


class QueryPlannerProtocol(Protocol):
    def plan(self, intent):
        ...


class SqlGeneratorProtocol(Protocol):
    def generate(self, plan) -> GeneratedQuery:
        ...


class SqlGatewayProtocol(Protocol):
    def execute_sql(
        self,
        principal: Principal,
        sql: str,
        params: Sequence[object] = (),
        trace_id: str | None = None,
    ) -> Any:
        ...


class QueryStepRunner(Protocol):
    def execute(
        self,
        *,
        principal: Principal,
        step: LoopStep,
        trace_id: str,
    ) -> StepExecutionOutput:
        ...


class SqlQueryStepRunner:
    """复用现有 QueryPlanner、SqlGenerator 和 PermissionGateway。"""

    def __init__(
        self,
        *,
        planner: QueryPlannerProtocol,
        sql_generator: SqlGeneratorProtocol,
        permission_gateway: SqlGatewayProtocol,
    ) -> None:
        self._planner = planner
        self._sql_generator = sql_generator
        self._gateway = permission_gateway

    def execute(
        self,
        *,
        principal: Principal,
        step: LoopStep,
        trace_id: str,
    ) -> StepExecutionOutput:
        if step.operation is not BusinessOperation.QUERY or step.query_intent is None:
            raise TypeError("SqlQueryStepRunner only accepts query steps")
        try:
            query_plan = self._planner.plan(step.query_intent)
        except QueryPlanningError as error:
            raise StepExecutionError(
                StepExecutionCode.QUERY_PLANNING_FAILED,
                error.safe_message,
                failure_kind=LoopFailureKind.PLAN_STALLED,
            ) from None
        try:
            generated = self._sql_generator.generate(query_plan)
        except SqlGenerationError as error:
            raise StepExecutionError(
                StepExecutionCode.SQL_GENERATION_FAILED,
                error.safe_message,
                failure_kind=LoopFailureKind.PLAN_STALLED,
            ) from None
        if not isinstance(generated, GeneratedQuery):
            raise TypeError("sql_generator must return GeneratedQuery")

        try:
            execution = self._gateway.execute_sql(
                principal=principal,
                sql=generated.sql,
                params=generated.params,
                trace_id=trace_id,
            )
        except GatewayDenied:
            raise StepExecutionError(
                StepExecutionCode.PERMISSION_DENIED,
                "loop query was denied by permission policy",
                failure_kind=LoopFailureKind.PERMISSION_DENIED,
            ) from None
        except AuditUnavailable:
            raise StepExecutionError(
                StepExecutionCode.AUDIT_UNAVAILABLE,
                "loop query audit control is unavailable",
                failure_kind=LoopFailureKind.CONTROL_PLANE_UNAVAILABLE,
            ) from None
        except ExecutionError as error:
            self._raise_execution_error(error)

        result = execution.result
        return StepExecutionOutput(
            payload=result.rows,
            truncated=result.truncated,
            result_bytes=result.result_bytes,
        )

    @staticmethod
    def _raise_execution_error(error: ExecutionError) -> None:
        temporary = {
            ExecutionCode.DATABASE_UNAVAILABLE,
            ExecutionCode.QUERY_TIMEOUT,
        }
        if error.code in temporary:
            code = (
                StepExecutionCode.DATABASE_UNAVAILABLE
                if error.code is ExecutionCode.DATABASE_UNAVAILABLE
                else StepExecutionCode.QUERY_TIMEOUT
            )
            raise StepExecutionError(
                code,
                error.safe_message,
                failure_kind=LoopFailureKind.TEMPORARY_DATABASE,
                retryable=True,
            ) from None
        raise StepExecutionError(
            StepExecutionCode.QUERY_FAILED,
            error.safe_message,
            failure_kind=LoopFailureKind.BUSINESS_RESULT_INVALID,
        ) from None


class DeterministicAnswerBuilder:
    """不把原始结果发给模型，使用类型化证据生成保守答案。"""

    def build(
        self,
        *,
        goal: LoopGoal,
        evidence: Mapping[str, ResolvedBinding],
    ) -> str:
        parts: list[str] = []
        for name, resolved in evidence.items():
            value = resolved.value
            if resolved.cardinality is OutputCardinality.ROWS:
                parts.append(f"{name}=共{len(value)}条结果")
                continue
            unit = resolved.unit or ""
            parts.append(f"{name}={self._format_value(value)}{unit}")
        summary = "，".join(parts) if parts else "未获得可用结果"
        return f"{goal.source_question}：{summary}"

    @staticmethod
    def _format_value(value: Any) -> str:
        if isinstance(value, Decimal):
            rounded = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            return format(rounded, "f")
        return str(value)


class LoopStepExecutor:
    """按枚举分派查询或本地业务动作，绝不执行模型提供的代码。"""

    def __init__(
        self,
        *,
        query_runner: QueryStepRunner,
        answer_builder: DeterministicAnswerBuilder | None = None,
    ) -> None:
        self._query_runner = query_runner
        self._answer_builder = answer_builder or DeterministicAnswerBuilder()

    def execute(
        self,
        *,
        principal: Principal,
        goal: LoopGoal,
        step: LoopStep,
        store: ResultStore,
        trace_id: str,
    ) -> StepExecutionOutput:
        if step.operation is BusinessOperation.QUERY:
            return self._query_runner.execute(
                principal=principal,
                step=step,
                trace_id=trace_id,
            )
        bindings = {
            binding.target_name: store.resolve(binding)
            for binding in step.input_bindings
        }
        operation = step.operation
        if operation is BusinessOperation.RATIO:
            return self._ratio(bindings)
        if operation is BusinessOperation.DIFFERENCE:
            return self._difference(bindings)
        if operation is BusinessOperation.AVERAGE:
            return self._average(bindings)
        if operation is BusinessOperation.FILTER_BY_THRESHOLD:
            return self._filter(step, bindings)
        if operation is BusinessOperation.RANK:
            return self._rank(step, bindings)
        if operation is BusinessOperation.COUNT:
            return self._count(bindings)
        if operation is BusinessOperation.ANSWER:
            return StepExecutionOutput(
                payload={
                    "answer": self._answer_builder.build(
                        goal=goal,
                        evidence=bindings,
                    )
                }
            )
        raise StepExecutionError(
            StepExecutionCode.UNSUPPORTED_OPERATION,
            "loop step operation is not supported",
            failure_kind=LoopFailureKind.PLAN_STALLED,
        )

    def _ratio(
        self,
        bindings: Mapping[str, ResolvedBinding],
    ) -> StepExecutionOutput:
        numerator = self._decimal(bindings["numerator"].value)
        denominator = self._decimal(bindings["denominator"].value)
        if denominator == 0:
            self._raise_local(
                StepExecutionCode.DIVISION_BY_ZERO,
                "ratio denominator must not be zero",
            )
        try:
            value = numerator * Decimal("100") / denominator
        except (DivisionByZero, InvalidOperation):
            self._raise_local(
                StepExecutionCode.DIVISION_BY_ZERO,
                "ratio calculation could not be completed",
            )
        return StepExecutionOutput(payload={"ratio_value": value})

    def _difference(
        self,
        bindings: Mapping[str, ResolvedBinding],
    ) -> StepExecutionOutput:
        left = self._decimal(bindings["left"].value)
        right = self._decimal(bindings["right"].value)
        return StepExecutionOutput(payload={"difference_value": left - right})

    def _average(
        self,
        bindings: Mapping[str, ResolvedBinding],
    ) -> StepExecutionOutput:
        values = tuple(self._decimal(value) for value in bindings["values"].value)
        if not values:
            self._raise_local(
                StepExecutionCode.EMPTY_CALCULATION_INPUT,
                "average requires at least one value",
            )
        return StepExecutionOutput(
            payload={"average_value": sum(values, Decimal("0")) / len(values)}
        )

    def _filter(
        self,
        step: LoopStep,
        bindings: Mapping[str, ResolvedBinding],
    ) -> StepExecutionOutput:
        rows = self._rows(bindings["rows"].value)
        threshold = self._decimal(bindings["threshold"].value)
        assert step.operation_field is not None
        assert step.filter_operator is not None
        selected = tuple(
            dict(row)
            for row in rows
            if self._compare(
                self._decimal(row[step.operation_field]),
                threshold,
                step.filter_operator,
            )
        )
        return StepExecutionOutput(payload=selected)

    def _rank(
        self,
        step: LoopStep,
        bindings: Mapping[str, ResolvedBinding],
    ) -> StepExecutionOutput:
        rows = self._rows(bindings["rows"].value)
        assert step.operation_field is not None
        assert step.ranking_direction is not None
        reverse = step.ranking_direction is RankingDirection.HIGHEST
        ordered = sorted(
            rows,
            key=lambda row: self._decimal(row[step.operation_field]),
            reverse=reverse,
        )
        ranked: list[dict[str, Any]] = []
        previous_value: Decimal | None = None
        current_rank = 0
        for position, row in enumerate(ordered, start=1):
            value = self._decimal(row[step.operation_field])
            if previous_value is None or value != previous_value:
                current_rank = position
                previous_value = value
            ranked.append({**dict(row), "rank": current_rank})
        return StepExecutionOutput(payload=tuple(ranked))

    @staticmethod
    def _count(
        bindings: Mapping[str, ResolvedBinding],
    ) -> StepExecutionOutput:
        return StepExecutionOutput(payload={"count": len(bindings["rows"].value)})

    @staticmethod
    def _rows(value: Any) -> tuple[Mapping[str, Any], ...]:
        if not isinstance(value, tuple) or any(
            not isinstance(row, Mapping) for row in value
        ):
            raise StepExecutionError(
                StepExecutionCode.LOCAL_INPUT_INVALID,
                "local business operation requires row-set input",
                failure_kind=LoopFailureKind.BUSINESS_RESULT_INVALID,
            )
        return value

    @staticmethod
    def _decimal(value: Any) -> Decimal:
        if isinstance(value, bool) or not isinstance(
            value,
            (str, int, float, Decimal),
        ):
            raise StepExecutionError(
                StepExecutionCode.LOCAL_INPUT_INVALID,
                "local business operation requires numeric input",
                failure_kind=LoopFailureKind.BUSINESS_RESULT_INVALID,
            )
        try:
            result = Decimal(str(value))
        except (InvalidOperation, ValueError):
            raise StepExecutionError(
                StepExecutionCode.LOCAL_INPUT_INVALID,
                "local business operation received invalid numeric input",
                failure_kind=LoopFailureKind.BUSINESS_RESULT_INVALID,
            ) from None
        if not result.is_finite():
            raise StepExecutionError(
                StepExecutionCode.LOCAL_INPUT_INVALID,
                "local business operation received non-finite numeric input",
                failure_kind=LoopFailureKind.BUSINESS_RESULT_INVALID,
            )
        return result

    @staticmethod
    def _compare(
        left: Decimal,
        right: Decimal,
        operator: FilterOperator,
    ) -> bool:
        return {
            FilterOperator.GT: left > right,
            FilterOperator.GTE: left >= right,
            FilterOperator.LT: left < right,
            FilterOperator.LTE: left <= right,
            FilterOperator.EQ: left == right,
            FilterOperator.NE: left != right,
        }[operator]

    @staticmethod
    def _raise_local(code: StepExecutionCode, message: str) -> None:
        raise StepExecutionError(
            code,
            message,
            failure_kind=LoopFailureKind.BUSINESS_RESULT_INVALID,
        )
