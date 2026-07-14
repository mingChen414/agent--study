"""受预算约束的顺序 SQL Loop 运行引擎。"""

from __future__ import annotations

import hashlib
import time
import uuid
from dataclasses import dataclass
from typing import Callable

from backend.security import Principal

from .contracts import (
    BusinessOperation,
    ExecutionPlan,
    LoopStateSnapshot,
    LoopStatus,
    StepRuntimeState,
    StepStatus,
)
from .plan_validator import LoopPlanValidator, ValidatedLoopPlan
from .policies import FailureAction, LoopFailureKind, LoopPolicy
from .result_store import (
    ResultStore,
    ResultStoreCode,
    ResultStoreError,
    StepResult,
)
from .result_verifier import (
    BusinessResultVerifier,
    ResultVerificationError,
)
from .scheduler import SchedulerError, SequentialStepScheduler
from .step_executor import (
    LoopStepExecutor,
    StepExecutionCode,
    StepExecutionError,
)


@dataclass(frozen=True, slots=True)
class LoopRunResult:
    status: LoopStatus
    trace_id: str
    message: str
    state: LoopStateSnapshot
    final_result: StepResult | None = None
    error_code: str | None = None
    retryable: bool = False

    def __post_init__(self) -> None:
        if self.status is LoopStatus.COMPLETED:
            if self.final_result is None or self.error_code is not None:
                raise ValueError("completed loop result requires final result only")
        elif self.final_result is not None:
            raise ValueError("non-completed loop result must not expose final result")


@dataclass(slots=True)
class _RunCounters:
    sql_attempts: int = 0
    database_retries: int = 0
    model_calls: int = 0
    replans: int = 0


class SqlAgentLoop:
    """执行已经完整预检的计划；不负责从自然语言生成计划。"""

    def __init__(
        self,
        *,
        validator: LoopPlanValidator,
        step_executor: LoopStepExecutor,
        policy: LoopPolicy | None = None,
        scheduler: SequentialStepScheduler | None = None,
        result_verifier: BusinessResultVerifier | None = None,
        monotonic_clock: Callable[[], float] | None = None,
        trace_id_factory: Callable[[], str] | None = None,
    ) -> None:
        self._validator = validator
        self._step_executor = step_executor
        self._policy = policy or validator.policy
        if self._policy != validator.policy:
            raise ValueError("loop engine and plan validator must share one policy")
        self._scheduler = scheduler or SequentialStepScheduler()
        self._verifier = result_verifier or BusinessResultVerifier()
        self._clock = monotonic_clock or time.monotonic
        self._trace_id_factory = trace_id_factory or (
            lambda: f"loop_{uuid.uuid4().hex}"
        )

    @property
    def policy(self) -> LoopPolicy:
        return self._policy

    def run(
        self,
        *,
        principal: Principal,
        plan: ExecutionPlan,
        model_calls_used: int = 0,
    ) -> LoopRunResult:
        if not isinstance(principal, Principal):
            raise TypeError("principal must be an authenticated Principal")
        if (
            not isinstance(model_calls_used, int)
            or isinstance(model_calls_used, bool)
            or model_calls_used < 0
        ):
            raise ValueError("model_calls_used must be a non-negative integer")
        if model_calls_used > self._policy.max_model_calls:
            raise ValueError("model_calls_used exceeds loop policy")
        validated = self._validator.validate(plan)
        trace_id = self._new_trace_id()
        deadline = self._clock() + self._policy.deadline_seconds
        states = {
            step.step_id: StepRuntimeState(step_id=step.step_id)
            for step in plan.steps
        }
        counters = _RunCounters(model_calls=model_calls_used)
        store = ResultStore(
            trace_id=trace_id,
            owner_user_id=principal.user_id,
            plan=plan,
            policy=self._policy,
        )

        while True:
            if self._clock() >= deadline:
                self._mark_running_failed(
                    states,
                    step_id,
                    "LOOP_DEADLINE_EXCEEDED",
                )
                return self._terminal(
                    status=LoopStatus.LIMIT_EXCEEDED,
                    trace_id=trace_id,
                    plan=plan,
                    states=states,
                    counters=counters,
                    store=store,
                    message="loop deadline exceeded",
                    error_code="LOOP_DEADLINE_EXCEEDED",
                )
            try:
                step = self._scheduler.next_ready(
                    validated_plan=validated,
                    states=states,
                )
            except SchedulerError as error:
                return self._terminal(
                    status=LoopStatus.FAILED,
                    trace_id=trace_id,
                    plan=plan,
                    states=states,
                    counters=counters,
                    store=store,
                    message=error.safe_message,
                    error_code=error.code.value,
                )

            if step is None:
                final_result = store.get(plan.final_step_id)
                snapshot = self._snapshot(
                    status=LoopStatus.COMPLETED,
                    trace_id=trace_id,
                    plan=plan,
                    states=states,
                    counters=counters,
                    store=store,
                )
                return LoopRunResult(
                    status=LoopStatus.COMPLETED,
                    trace_id=trace_id,
                    message="loop completed successfully",
                    state=snapshot,
                    final_result=final_result,
                )

            outcome = self._execute_step(
                principal=principal,
                validated=validated,
                step_id=step.step_id,
                trace_id=trace_id,
                deadline=deadline,
                states=states,
                counters=counters,
                store=store,
            )
            if outcome is not None:
                return outcome

    def _execute_step(
        self,
        *,
        principal: Principal,
        validated: ValidatedLoopPlan,
        step_id: str,
        trace_id: str,
        deadline: float,
        states: dict[str, StepRuntimeState],
        counters: _RunCounters,
        store: ResultStore,
    ) -> LoopRunResult | None:
        step = next(item for item in validated.plan.steps if item.step_id == step_id)
        while True:
            if self._clock() >= deadline:
                return self._terminal(
                    status=LoopStatus.LIMIT_EXCEEDED,
                    trace_id=trace_id,
                    plan=validated.plan,
                    states=states,
                    counters=counters,
                    store=store,
                    message="loop deadline exceeded",
                    error_code="LOOP_DEADLINE_EXCEEDED",
                )
            if (
                step.operation is BusinessOperation.QUERY
                and counters.sql_attempts >= self._policy.max_sql_attempts
            ):
                self._mark_running_failed(
                    states,
                    step_id,
                    "SQL_ATTEMPT_LIMIT_EXCEEDED",
                )
                return self._terminal(
                    status=LoopStatus.LIMIT_EXCEEDED,
                    trace_id=trace_id,
                    plan=validated.plan,
                    states=states,
                    counters=counters,
                    store=store,
                    message="loop SQL attempt budget exceeded",
                    error_code="SQL_ATTEMPT_LIMIT_EXCEEDED",
                )

            attempts = states[step_id].attempts + 1
            states[step_id] = StepRuntimeState(
                step_id=step_id,
                status=StepStatus.RUNNING,
                attempts=attempts,
            )
            if step.operation is BusinessOperation.QUERY:
                counters.sql_attempts += 1
            try:
                output = self._step_executor.execute(
                    principal=principal,
                    goal=validated.plan.goal,
                    step=step,
                    store=store,
                    trace_id=self._step_trace_id(trace_id, step_id),
                )
            except StepExecutionError as error:
                if self._can_retry_database(error, counters, deadline):
                    counters.database_retries += 1
                    continue
                states[step_id] = StepRuntimeState(
                    step_id=step_id,
                    status=StepStatus.FAILED,
                    attempts=attempts,
                    error_code=error.code.value,
                )
                return self._execution_failure(
                    error=error,
                    trace_id=trace_id,
                    plan=validated.plan,
                    states=states,
                    counters=counters,
                    store=store,
                )

            try:
                result = store.put(
                    step=step,
                    payload=output.payload,
                    truncated=output.truncated,
                    result_bytes=output.result_bytes,
                )
                self._verifier.verify(step, result)
            except ResultStoreError as error:
                states[step_id] = StepRuntimeState(
                    step_id=step_id,
                    status=StepStatus.FAILED,
                    attempts=attempts,
                    error_code=error.code.value,
                )
                status = (
                    LoopStatus.LIMIT_EXCEEDED
                    if error.code is ResultStoreCode.RESULT_TOO_LARGE
                    else LoopStatus.FAILED
                )
                return self._terminal(
                    status=status,
                    trace_id=trace_id,
                    plan=validated.plan,
                    states=states,
                    counters=counters,
                    store=store,
                    message=error.safe_message,
                    error_code=error.code.value,
                )
            except ResultVerificationError as error:
                states[step_id] = StepRuntimeState(
                    step_id=step_id,
                    status=StepStatus.FAILED,
                    attempts=attempts,
                    error_code=error.code.value,
                )
                return self._terminal(
                    status=LoopStatus.FAILED,
                    trace_id=trace_id,
                    plan=validated.plan,
                    states=states,
                    counters=counters,
                    store=store,
                    message=error.safe_message,
                    error_code=error.code.value,
                )

            states[step_id] = StepRuntimeState(
                step_id=step_id,
                status=StepStatus.SUCCEEDED,
                attempts=attempts,
            )
            return None

    def _can_retry_database(
        self,
        error: StepExecutionError,
        counters: _RunCounters,
        deadline: float,
    ) -> bool:
        return (
            error.failure_kind is LoopFailureKind.TEMPORARY_DATABASE
            and error.retryable
            and self._policy.can_retry_database(counters.database_retries)
            and counters.sql_attempts < self._policy.max_sql_attempts
            and self._clock() < deadline
        )

    def _execution_failure(
        self,
        *,
        error: StepExecutionError,
        trace_id: str,
        plan: ExecutionPlan,
        states: dict[str, StepRuntimeState],
        counters: _RunCounters,
        store: ResultStore,
    ) -> LoopRunResult:
        action = self._policy.action_for(error.failure_kind)
        if error.failure_kind is LoopFailureKind.PERMISSION_DENIED:
            status = LoopStatus.DENIED
        elif action is FailureAction.CLARIFY:
            status = LoopStatus.NEEDS_CLARIFICATION
        else:
            status = LoopStatus.FAILED
        return self._terminal(
            status=status,
            trace_id=trace_id,
            plan=plan,
            states=states,
            counters=counters,
            store=store,
            message=error.safe_message,
            error_code=error.code.value,
            retryable=error.retryable,
        )

    def _terminal(
        self,
        *,
        status: LoopStatus,
        trace_id: str,
        plan: ExecutionPlan,
        states: dict[str, StepRuntimeState],
        counters: _RunCounters,
        store: ResultStore,
        message: str,
        error_code: str,
        retryable: bool = False,
    ) -> LoopRunResult:
        return LoopRunResult(
            status=status,
            trace_id=trace_id,
            message=message,
            state=self._snapshot(
                status=status,
                trace_id=trace_id,
                plan=plan,
                states=states,
                counters=counters,
                store=store,
            ),
            error_code=error_code,
            retryable=retryable,
        )

    @staticmethod
    def _snapshot(
        *,
        status: LoopStatus,
        trace_id: str,
        plan: ExecutionPlan,
        states: dict[str, StepRuntimeState],
        counters: _RunCounters,
        store: ResultStore,
    ) -> LoopStateSnapshot:
        return LoopStateSnapshot(
            trace_id=trace_id,
            plan=plan,
            status=status,
            steps=tuple(states[step.step_id] for step in plan.steps),
            sql_attempts=counters.sql_attempts,
            database_retries=counters.database_retries,
            model_calls=counters.model_calls,
            replans=counters.replans,
            total_result_bytes=store.total_bytes,
        )

    def _new_trace_id(self) -> str:
        trace_id = self._trace_id_factory()
        if not isinstance(trace_id, str) or not trace_id.strip():
            raise ValueError("trace_id_factory must return a non-empty string")
        if len(trace_id.strip()) > 128:
            raise ValueError("loop trace id must not exceed 128 characters")
        return trace_id.strip()

    @staticmethod
    def _mark_running_failed(
        states: dict[str, StepRuntimeState],
        step_id: str,
        error_code: str,
    ) -> None:
        current = states[step_id]
        if current.status is StepStatus.RUNNING:
            states[step_id] = StepRuntimeState(
                step_id=step_id,
                status=StepStatus.FAILED,
                attempts=current.attempts,
                error_code=error_code,
            )

    @staticmethod
    def _step_trace_id(parent_trace_id: str, step_id: str) -> str:
        candidate = f"{parent_trace_id}:{step_id}"
        if len(candidate) <= 128:
            return candidate
        digest = hashlib.sha256(candidate.encode("utf-8")).hexdigest()
        return f"loop_step_{digest}"
