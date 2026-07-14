"""SQL Agent 单轮业务编排服务。

本服务完成一次用户请求的固定流水线，不包含无限 Agent Loop。任何需要
用户澄清、权限拒绝或执行失败都会立即形成结构化结果并结束本轮。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    Generic,
    Protocol,
    Sequence,
    TypeVar,
)

from backend.nl2sql.intent_enhancer import (
    EnhancementContext,
    IntentEnhancer,
)
from backend.nl2sql.intent_parser import (
    IntentAssembler,
    IntentParseError,
    IntentParser,
    ParsedAnalysis,
)
from backend.nl2sql.models import (
    ClarificationSpec,
    IntentType,
    QueryIntent,
)
from backend.nl2sql.query_planner import QueryPlanningError
from backend.nl2sql.sql_generator.contracts import GeneratedQuery
from backend.nl2sql.sql_generator.errors import SqlGenerationError
from .readonly_sql_executor import ExecutionError, QueryResult

if TYPE_CHECKING:
    from backend.security.models import Principal


PlanT = TypeVar("PlanT")


class SqlAgentStatus(str, Enum):
    """一次 Service 调用的稳定终态。"""

    SUCCESS = "success"
    NEEDS_CLARIFICATION = "needs_clarification"
    UNSUPPORTED = "unsupported"
    DENIED = "denied"
    TEMPORARY_FAILURE = "temporary_failure"
    FAILED = "failed"


class QueryPlanner(Protocol[PlanT]):
    """后续 QueryPlanner 具体实现必须满足的最小接口。"""

    def plan(self, intent: QueryIntent) -> PlanT:
        ...


class SqlGenerator(Protocol[PlanT]):
    """后续 SQL Generator 具体实现必须满足的最小接口。"""

    def generate(self, plan: PlanT) -> "GeneratedQuery":
        ...


class SqlExecutionGateway(Protocol):
    """PermissionGateway 对 Service 暴露的执行接口。"""

    def execute_sql(
        self,
        principal: Principal,
        sql: str,
        params: Sequence[object] = (),
        trace_id: str | None = None,
    ) -> Any:
        ...


class Clock(Protocol):
    """提供可替换的服务端日期，避免测试依赖真实系统时间。"""

    def today(self) -> date:
        ...


class SystemClock:
    """生产环境使用的系统日期实现。"""

    def today(self) -> date:
        return date.today()


@dataclass(frozen=True, slots=True)
class SqlAgentOutcome:
    """API 可以直接映射的单轮结构化结果。"""

    status: SqlAgentStatus
    trace_id: str
    message: str
    intent: QueryIntent | None = None
    clarification: ClarificationSpec | None = None
    pending_analysis: ParsedAnalysis | None = None
    result: QueryResult | None = None
    error_code: str | None = None
    retryable: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, SqlAgentStatus):
            raise TypeError("status must be a SqlAgentStatus")
        if not isinstance(self.trace_id, str) or not self.trace_id.strip():
            raise ValueError("trace_id must not be empty")
        if not isinstance(self.message, str) or not self.message.strip():
            raise ValueError("message must not be empty")
        if not isinstance(self.retryable, bool):
            raise TypeError("retryable must be bool")

        if self.status is SqlAgentStatus.SUCCESS:
            if self.intent is None or self.result is None:
                raise ValueError("successful outcome requires intent and result")
            if self.clarification is not None or self.retryable:
                raise ValueError("successful outcome has invalid extra state")
        elif self.result is not None:
            raise ValueError("non-successful outcome must not contain result")

        if self.status is SqlAgentStatus.NEEDS_CLARIFICATION:
            if (
                self.intent is None
                or self.clarification is None
                or not self.clarification.required
            ):
                raise ValueError(
                    "clarification outcome requires an incomplete intent"
                )
        elif self.clarification is not None:
            raise ValueError(
                "only clarification outcome may contain clarification"
            )
        if (
            self.pending_analysis is not None
            and self.status is not SqlAgentStatus.NEEDS_CLARIFICATION
        ):
            raise ValueError(
                "pending_analysis belongs only to clarification outcomes"
            )

        if (
            self.status is SqlAgentStatus.UNSUPPORTED
            and (
                self.intent is None
                or self.intent.intent_type is not IntentType.UNSUPPORTED
            )
        ):
            raise ValueError(
                "unsupported outcome requires an unsupported intent"
            )

        if (
            self.status is SqlAgentStatus.TEMPORARY_FAILURE
        ) != self.retryable:
            raise ValueError(
                "retryable is reserved for temporary failure outcomes"
            )


class SqlAgentService(Generic[PlanT]):
    """把现有组件编排成一次不可绕过权限网关的问数调用。"""

    def __init__(
        self,
        *,
        parser: IntentParser,
        assembler: IntentAssembler,
        enhancer: IntentEnhancer,
        planner: QueryPlanner[PlanT],
        sql_generator: SqlGenerator[PlanT],
        permission_gateway: SqlExecutionGateway,
        clock: Clock | None = None,
        trace_id_factory: Callable[[], str] | None = None,
    ) -> None:
        self._parser = parser
        self._assembler = assembler
        self._enhancer = enhancer
        self._planner = planner
        self._sql_generator = sql_generator
        self._gateway = permission_gateway
        self._clock = clock or SystemClock()
        self._trace_id_factory = trace_id_factory or (
            lambda: uuid.uuid4().hex
        )

    def ask(
        self,
        *,
        principal: Principal,
        question: str,
        previous_intent: QueryIntent | None = None,
    ) -> SqlAgentOutcome:
        # 延迟导入使 services 和 security 都可以独立作为第一个包加载。
        from backend.security.models import Principal
        from backend.security.permission_gateway import GatewayDenied

        if not isinstance(principal, Principal):
            raise TypeError("principal must be an authenticated Principal")
        if previous_intent is not None and not isinstance(
            previous_intent,
            QueryIntent,
        ):
            raise TypeError("previous_intent must be a QueryIntent or None")

        trace_id = self._new_trace_id()
        as_of_date = self._clock.today()
        if not isinstance(as_of_date, date):
            raise TypeError("clock.today() must return a date")

        try:
            parse_result = self._parser.parse(question)
        except IntentParseError as error:
            return SqlAgentOutcome(
                status=(
                    SqlAgentStatus.TEMPORARY_FAILURE
                    if error.retryable
                    else SqlAgentStatus.FAILED
                ),
                trace_id=trace_id,
                message=error.safe_message,
                error_code=error.code.value,
                retryable=error.retryable,
            )

        assembly = self._assembler.assemble(
            parse_result.draft,
            as_of_date=as_of_date,
        )
        intent = assembly.intent

        if intent.intent_type is IntentType.UNSUPPORTED:
            return SqlAgentOutcome(
                status=SqlAgentStatus.UNSUPPORTED,
                trace_id=trace_id,
                message=(
                    intent.unsupported_reason
                    or "request is not supported by the SQL Agent"
                ),
                intent=intent,
            )

        # 局部分析线索不能被默认 POINT_VALUE 覆盖。当前轮先让用户确认，
        # 后续会话模块再把回答与 pending_analysis 合并成新问题。
        if assembly.pending_analysis is not None:
            return SqlAgentOutcome(
                status=SqlAgentStatus.NEEDS_CLARIFICATION,
                trace_id=trace_id,
                message=assembly.intent.clarification.question or "需要补充信息",
                intent=assembly.intent,
                clarification=assembly.intent.clarification,
                pending_analysis=assembly.pending_analysis,
            )

        enhancement = self._enhancer.enhance(
            intent=intent,
            context=EnhancementContext(
                principal=principal,
                as_of_date=as_of_date,
                previous_intent=previous_intent,
                request_id=trace_id,
            ),
        )
        enhanced_intent = enhancement.enhanced_intent
        if enhanced_intent.clarification.required:
            return SqlAgentOutcome(
                status=SqlAgentStatus.NEEDS_CLARIFICATION,
                trace_id=trace_id,
                message=(
                    enhanced_intent.clarification.question
                    or "需要补充查询信息"
                ),
                intent=enhanced_intent,
                clarification=enhanced_intent.clarification,
            )

        if not enhancement.is_ready:
            # 理论上业务问题都会生成 Clarification；该分支防止未来组件返回
            # 自相矛盾状态后仍继续生成 SQL。
            return SqlAgentOutcome(
                status=SqlAgentStatus.FAILED,
                trace_id=trace_id,
                message="enhanced intent is not ready for query planning",
                intent=enhanced_intent,
                error_code="INTENT_NOT_READY",
            )

        try:
            plan = self._planner.plan(enhanced_intent)
        except QueryPlanningError as error:
            return SqlAgentOutcome(
                status=SqlAgentStatus.FAILED,
                trace_id=trace_id,
                message=error.safe_message,
                intent=enhanced_intent,
                error_code=error.code.value,
            )
        try:
            generated_query = self._sql_generator.generate(plan)
        except SqlGenerationError as error:
            return SqlAgentOutcome(
                status=SqlAgentStatus.FAILED,
                trace_id=trace_id,
                message=error.safe_message,
                intent=enhanced_intent,
                error_code=error.code.value,
            )
        if not isinstance(generated_query, GeneratedQuery):
            raise TypeError("sql_generator must return GeneratedQuery")

        try:
            execution = self._gateway.execute_sql(
                principal=principal,
                sql=generated_query.sql,
                params=generated_query.params,
                trace_id=trace_id,
            )
        except GatewayDenied as error:
            return SqlAgentOutcome(
                status=SqlAgentStatus.DENIED,
                trace_id=error.trace_id,
                message="request was denied by permission policy",
                intent=enhanced_intent,
                error_code=error.detail_code,
            )
        except ExecutionError as error:
            return SqlAgentOutcome(
                status=SqlAgentStatus.FAILED,
                trace_id=trace_id,
                message=error.safe_message,
                intent=enhanced_intent,
                error_code=error.code.value,
            )

        return SqlAgentOutcome(
            status=SqlAgentStatus.SUCCESS,
            trace_id=execution.trace_id,
            message="query executed successfully",
            intent=enhanced_intent,
            result=execution.result,
        )

    def _new_trace_id(self) -> str:
        trace_id = self._trace_id_factory()
        if not isinstance(trace_id, str) or not trace_id.strip():
            raise ValueError("trace_id_factory must return a non-empty string")
        return trace_id.strip()
