"""SQL Loop 任务规划接口与从目标到 Engine 的服务边界。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol, runtime_checkable

from backend.security import Principal

from .contracts import ExecutionPlan, LoopGoal
from .engine import LoopRunResult, SqlAgentLoop
from .policies import LoopPolicy


class TaskPlanningCode(str, Enum):
    PLAN_UNAVAILABLE = "PLAN_UNAVAILABLE"
    GOAL_MISMATCH = "GOAL_MISMATCH"
    CATALOG_MISMATCH = "CATALOG_MISMATCH"
    MODEL_BUDGET_EXCEEDED = "MODEL_BUDGET_EXCEEDED"
    INPUT_INVALID = "INPUT_INVALID"
    RESPONSE_INVALID = "RESPONSE_INVALID"
    UPSTREAM_TIMEOUT = "UPSTREAM_TIMEOUT"
    UPSTREAM_UNAVAILABLE = "UPSTREAM_UNAVAILABLE"
    UPSTREAM_REJECTED = "UPSTREAM_REJECTED"
    SEMANTIC_UNRESOLVED = "SEMANTIC_UNRESOLVED"
    TIME_UNRESOLVED = "TIME_UNRESOLVED"
    UNSUPPORTED_PATTERN = "UNSUPPORTED_PATTERN"


@dataclass(frozen=True, slots=True)
class TaskPlanningResult:
    plan: ExecutionPlan
    model_calls: int = 0
    schema_repairs: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.plan, ExecutionPlan):
            raise TypeError("plan must be an ExecutionPlan")
        for name, value in (
            ("model_calls", self.model_calls),
            ("schema_repairs", self.schema_repairs),
        ):
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 0
            ):
                raise ValueError(f"{name} must be a non-negative integer")
        if self.schema_repairs > self.model_calls:
            raise ValueError("schema repairs cannot exceed model calls")


class TaskPlanningError(RuntimeError):
    def __init__(
        self,
        code: TaskPlanningCode,
        safe_message: str,
        *,
        retryable: bool = False,
    ) -> None:
        if not isinstance(retryable, bool):
            raise TypeError("retryable must be bool")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class LoopPlanningContext:
    """服务端给规划器的只读边界，不包含 Principal 或数据库结果。"""

    catalog_version: str
    policy: LoopPolicy

    def __post_init__(self) -> None:
        if not isinstance(self.catalog_version, str) or not self.catalog_version.strip():
            raise ValueError("catalog_version must not be empty")
        if not isinstance(self.policy, LoopPolicy):
            raise TypeError("policy must be a LoopPolicy")


@runtime_checkable
class TaskPlanner(Protocol):
    """未来模型规划器必须满足的最小结构化接口。"""

    def plan(
        self,
        *,
        goal: LoopGoal,
        context: LoopPlanningContext,
    ) -> TaskPlanningResult:
        ...


class StaticTaskPlanner:
    """开发与回归测试使用的已审核计划提供器。"""

    def __init__(self, plan: ExecutionPlan) -> None:
        if not isinstance(plan, ExecutionPlan):
            raise TypeError("plan must be an ExecutionPlan")
        self._plan = plan

    def plan(
        self,
        *,
        goal: LoopGoal,
        context: LoopPlanningContext,
    ) -> ExecutionPlan:
        return TaskPlanningResult(plan=self._plan)


class SqlLoopService:
    """只负责任务规划和 Loop Engine 衔接，不替代复杂度路由。"""

    def __init__(
        self,
        *,
        task_planner: TaskPlanner,
        engine: SqlAgentLoop,
        planning_context: LoopPlanningContext,
    ) -> None:
        if not isinstance(task_planner, TaskPlanner):
            raise TypeError("task_planner must implement TaskPlanner")
        if not isinstance(engine, SqlAgentLoop):
            raise TypeError("engine must be a SqlAgentLoop")
        if not isinstance(planning_context, LoopPlanningContext):
            raise TypeError("planning_context must be a LoopPlanningContext")
        if planning_context.policy != engine.policy:
            raise ValueError("planning context and loop engine must share one policy")
        self._planner = task_planner
        self._engine = engine
        self._context = planning_context

    def run(
        self,
        *,
        principal: Principal,
        goal: LoopGoal,
    ) -> LoopRunResult:
        if not isinstance(principal, Principal):
            raise TypeError("principal must be an authenticated Principal")
        if not isinstance(goal, LoopGoal):
            raise TypeError("goal must be a LoopGoal")
        planning = self._planner.plan(goal=goal, context=self._context)
        if not isinstance(planning, TaskPlanningResult):
            raise TaskPlanningError(
                TaskPlanningCode.PLAN_UNAVAILABLE,
                "task planner did not return a structured planning result",
            )
        if (
            planning.model_calls > self._context.policy.max_model_calls
            or planning.schema_repairs
            > self._context.policy.max_model_schema_repairs
        ):
            raise TaskPlanningError(
                TaskPlanningCode.MODEL_BUDGET_EXCEEDED,
                "task planner exceeded the configured model budget",
            )
        plan = planning.plan
        if plan.goal != goal:
            raise TaskPlanningError(
                TaskPlanningCode.GOAL_MISMATCH,
                "task planner changed the authenticated request goal",
            )
        if plan.catalog_version != self._context.catalog_version:
            raise TaskPlanningError(
                TaskPlanningCode.CATALOG_MISMATCH,
                "task planner used a stale semantic catalog version",
            )
        return self._engine.run(
            principal=principal,
            plan=plan,
            model_calls_used=planning.model_calls,
        )
