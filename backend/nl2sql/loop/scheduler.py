"""第一版 SQL Loop 的确定性顺序调度器。"""

from __future__ import annotations

from enum import Enum
from typing import Mapping

from .contracts import LoopStep, StepRuntimeState, StepStatus
from .plan_validator import ValidatedLoopPlan


class SchedulerCode(str, Enum):
    STATE_MISMATCH = "STATE_MISMATCH"
    PLAN_STALLED = "PLAN_STALLED"


class SchedulerError(RuntimeError):
    def __init__(self, code: SchedulerCode, safe_message: str) -> None:
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


class SequentialStepScheduler:
    """按拓扑顺序选择依赖全部成功的第一个待执行步骤。"""

    def next_ready(
        self,
        *,
        validated_plan: ValidatedLoopPlan,
        states: Mapping[str, StepRuntimeState],
    ) -> LoopStep | None:
        plan = validated_plan.plan
        by_id = {step.step_id: step for step in plan.steps}
        if set(states) != set(by_id):
            raise SchedulerError(
                SchedulerCode.STATE_MISMATCH,
                "runtime states do not match the validated loop plan",
            )

        pending_exists = False
        for step_id in validated_plan.execution_order:
            state = states[step_id]
            if state.status is not StepStatus.PENDING:
                continue
            pending_exists = True
            step = by_id[step_id]
            if all(
                states[dependency].status is StepStatus.SUCCEEDED
                for dependency in step.depends_on
            ):
                return step

        if pending_exists:
            raise SchedulerError(
                SchedulerCode.PLAN_STALLED,
                "no pending loop step has all dependencies satisfied",
            )
        return None
