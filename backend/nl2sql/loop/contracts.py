"""SQL Loop 的不可变业务契约。

这些模型只描述目标、受控步骤、步骤间数据引用以及运行状态，不执行 SQL、
不访问数据库，也不做权限判断。Loop 引擎、API 和审计可以共同依赖它们。
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from backend.nl2sql.models import (
    FilterOperator,
    QueryIntent,
    RankingDirection,
)


LOOP_PLAN_SCHEMA_VERSION = "sql-loop-plan/v1"
MAX_CONTRACT_STEPS = 20

NonEmptyText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
Identifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=64,
        pattern=r"^[a-z][a-z0-9_]*$",
    ),
]


class LoopModel(BaseModel):
    """Loop 契约共享的严格、不可变配置。"""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_default=True,
        str_strip_whitespace=True,
    )


class ExpectedAnswerType(str, Enum):
    SCALAR = "scalar"
    TABLE = "table"
    RANKING = "ranking"
    SUMMARY = "summary"


class BusinessOperation(str, Enum):
    """模型只能从这些业务动作中选择，不能提供自由 Python 或 SQL。"""

    QUERY = "query"
    RATIO = "ratio"
    DIFFERENCE = "difference"
    AVERAGE = "average"
    FILTER_BY_THRESHOLD = "filter_by_threshold"
    RANK = "rank"
    COUNT = "count"
    ANSWER = "answer"


class OutputCardinality(str, Enum):
    SCALAR = "scalar"
    ROWS = "rows"


class ValueType(str, Enum):
    TEXT = "text"
    INTEGER = "integer"
    DECIMAL = "decimal"
    DATE = "date"
    BOOLEAN = "boolean"

    @property
    def is_numeric(self) -> bool:
        return self in {ValueType.INTEGER, ValueType.DECIMAL}


class PlannerKind(str, Enum):
    DETERMINISTIC = "deterministic"
    MODEL = "model"


class LoopStatus(str, Enum):
    PLANNED = "planned"
    RUNNING = "running"
    NEEDS_CLARIFICATION = "needs_clarification"
    COMPLETED = "completed"
    DENIED = "denied"
    FAILED = "failed"
    LIMIT_EXCEEDED = "limit_exceeded"


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class LoopGoal(LoopModel):
    """用户最终目标；不保存身份、Token 或数据库路径。"""

    source_question: Annotated[NonEmptyText, StringConstraints(max_length=2_000)]
    expected_answer_type: ExpectedAnswerType


class PlanProvenance(LoopModel):
    """计划来源进入审计，便于回放确定性或模型规划。"""

    planner_kind: PlannerKind
    model_name: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = None
    prompt_version: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = None

    @model_validator(mode="after")
    def model_metadata_matches_kind(self) -> "PlanProvenance":
        has_model_metadata = self.model_name is not None or self.prompt_version is not None
        if self.planner_kind is PlannerKind.MODEL:
            if self.model_name is None or self.prompt_version is None:
                raise ValueError("model planner requires model and prompt versions")
        elif has_model_metadata:
            raise ValueError("deterministic planner must not carry model metadata")
        return self


class StepOutputField(LoopModel):
    name: Identifier
    value_type: ValueType
    unit: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=20),
    ] = None
    nullable: bool = False


class StepOutputSpec(LoopModel):
    cardinality: OutputCardinality
    fields: tuple[StepOutputField, ...] = Field(min_length=1, max_length=20)

    @field_validator("fields")
    @classmethod
    def field_names_are_unique(
        cls,
        fields: tuple[StepOutputField, ...],
    ) -> tuple[StepOutputField, ...]:
        names = tuple(field.name for field in fields)
        if len(names) != len(set(names)):
            raise ValueError("step output field names must be unique")
        return fields

    def field(self, name: str) -> StepOutputField | None:
        return next((field for field in self.fields if field.name == name), None)


class StepInputBinding(LoopModel):
    """把前序步骤的类型化输出绑定给后续业务动作。

    ``source_field=None`` 表示绑定完整结果集；绑定值以后只能作为类型化参数或
    本地确定性计算输入，不能作为 SQL 片段。
    """

    source_step_id: Identifier
    source_field: Identifier | None = None
    target_name: Identifier


class StepResultGuard(LoopModel):
    """步骤结果的确定性业务检查，不依赖大模型判断“看起来合理”。"""

    allow_empty: bool = False
    allow_truncated: bool = False
    expected_row_count: int | None = Field(default=None, ge=1, le=200)
    minimum_row_count: int | None = Field(default=None, ge=1, le=200)
    require_single_data_date: bool = False
    data_date_field: Identifier = "data_date"

    @model_validator(mode="after")
    def row_count_rules_do_not_conflict(self) -> "StepResultGuard":
        if (
            self.expected_row_count is not None
            and self.minimum_row_count is not None
            and self.minimum_row_count > self.expected_row_count
        ):
            raise ValueError("minimum row count cannot exceed expected row count")
        return self


class LoopStep(LoopModel):
    step_id: Identifier
    operation: BusinessOperation
    description: Annotated[NonEmptyText, StringConstraints(max_length=500)]
    depends_on: tuple[Identifier, ...] = Field(default_factory=tuple, max_length=20)
    input_bindings: tuple[StepInputBinding, ...] = Field(
        default_factory=tuple,
        max_length=20,
    )
    query_intent: QueryIntent | None = None
    output: StepOutputSpec
    result_guard: StepResultGuard = Field(default_factory=StepResultGuard)

    # 只供对应的本地受控动作使用；它们不是 SQL 标识符。
    operation_field: Identifier | None = None
    filter_operator: FilterOperator | None = None
    ranking_direction: RankingDirection | None = None

    @field_validator("depends_on")
    @classmethod
    def dependencies_are_unique(
        cls,
        dependencies: tuple[str, ...],
    ) -> tuple[str, ...]:
        if len(dependencies) != len(set(dependencies)):
            raise ValueError("step dependencies must be unique")
        return dependencies

    @field_validator("input_bindings")
    @classmethod
    def binding_targets_are_unique(
        cls,
        bindings: tuple[StepInputBinding, ...],
    ) -> tuple[StepInputBinding, ...]:
        targets = tuple(binding.target_name for binding in bindings)
        if len(targets) != len(set(targets)):
            raise ValueError("step binding target names must be unique")
        return bindings


class ExecutionPlan(LoopModel):
    schema_version: Literal["sql-loop-plan/v1"] = LOOP_PLAN_SCHEMA_VERSION
    catalog_version: NonEmptyText
    goal: LoopGoal
    provenance: PlanProvenance
    steps: tuple[LoopStep, ...] = Field(
        min_length=1,
        max_length=MAX_CONTRACT_STEPS,
    )
    final_step_id: Identifier


class StepRuntimeState(LoopModel):
    step_id: Identifier
    status: StepStatus = StepStatus.PENDING
    attempts: int = Field(default=0, ge=0)
    error_code: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = None

    @model_validator(mode="after")
    def attempts_and_error_match_status(self) -> "StepRuntimeState":
        if self.status is StepStatus.PENDING and self.attempts != 0:
            raise ValueError("pending step must have zero attempts")
        if self.status in {
            StepStatus.RUNNING,
            StepStatus.SUCCEEDED,
            StepStatus.FAILED,
        } and self.attempts < 1:
            raise ValueError("started step must have at least one attempt")
        if self.status is StepStatus.FAILED:
            if self.error_code is None:
                raise ValueError("failed step requires error_code")
        elif self.error_code is not None:
            raise ValueError("error_code belongs only to failed step")
        return self


class LoopStateSnapshot(LoopModel):
    """顺序执行第一版的可审计状态快照，不存放结果行。"""

    trace_id: Annotated[NonEmptyText, StringConstraints(max_length=128)]
    plan: ExecutionPlan
    status: LoopStatus = LoopStatus.PLANNED
    steps: tuple[StepRuntimeState, ...]
    sql_attempts: int = Field(default=0, ge=0)
    database_retries: int = Field(default=0, ge=0)
    model_calls: int = Field(default=0, ge=0)
    replans: int = Field(default=0, ge=0)
    total_result_bytes: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def state_matches_plan(self) -> "LoopStateSnapshot":
        plan_ids = tuple(step.step_id for step in self.plan.steps)
        state_ids = tuple(step.step_id for step in self.steps)
        if len(state_ids) != len(set(state_ids)) or set(state_ids) != set(plan_ids):
            raise ValueError("runtime step states must match plan steps exactly")

        running = tuple(step for step in self.steps if step.status is StepStatus.RUNNING)
        if len(running) > 1:
            raise ValueError("sequential loop may run at most one step at a time")

        if self.status is LoopStatus.PLANNED:
            if any(step.status is not StepStatus.PENDING for step in self.steps):
                raise ValueError("planned loop requires all steps pending")
            if any(
                (
                    self.sql_attempts,
                    self.database_retries,
                    self.model_calls,
                    self.replans,
                    self.total_result_bytes,
                )
            ):
                raise ValueError("planned loop counters must start at zero")

        terminal = {
            LoopStatus.COMPLETED,
            LoopStatus.DENIED,
            LoopStatus.FAILED,
            LoopStatus.LIMIT_EXCEEDED,
        }
        if self.status in terminal and running:
            raise ValueError("terminal loop must not contain a running step")

        if self.status is LoopStatus.COMPLETED:
            by_id = {step.step_id: step for step in self.steps}
            if any(step.status is not StepStatus.SUCCEEDED for step in self.steps):
                raise ValueError("completed sequential loop requires all steps succeeded")
            if by_id[self.plan.final_step_id].status is not StepStatus.SUCCEEDED:
                raise ValueError("completed loop requires final step succeeded")
        return self

    @classmethod
    def create(cls, *, trace_id: str, plan: ExecutionPlan) -> "LoopStateSnapshot":
        return cls(
            trace_id=trace_id,
            plan=plan,
            steps=tuple(
                StepRuntimeState(step_id=step.step_id) for step in plan.steps
            ),
        )
