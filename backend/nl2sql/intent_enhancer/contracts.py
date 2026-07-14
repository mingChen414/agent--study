"""意图增强器的输入、输出和审计契约。

这些对象只描述一次增强发生了什么，不执行目录查询，也不修改原始
``QueryIntent``。把来源和原因显式保存下来，后续才能解释系统为什么使用
某个默认值或为什么把“我行”解析为某家机构。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import TYPE_CHECKING

from backend.nl2sql.models import IntentField, QueryIntent

if TYPE_CHECKING:
    from backend.security.models import Principal


class EnhancementSource(str, Enum):
    """一个增强值所依赖的可信来源。"""

    SEMANTIC_CATALOG = "semantic_catalog"
    PRINCIPAL_CONTEXT = "principal_context"
    CONVERSATION_CONTEXT = "conversation_context"
    BUSINESS_DEFAULT = "business_default"
    DERIVED_RULE = "derived_rule"


class IssueKind(str, Enum):
    """不能自动完成的字段问题类型。"""

    MISSING = "missing"
    AMBIGUOUS = "ambiguous"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True)
class EnhancementContext:
    """一次增强允许使用的服务端上下文。

    ``principal`` 必须来自认证层，不能使用客户端提交的用户身份。
    ``as_of_date`` 让“最新、今年”等相对语义可以被复现。
    ``previous_intent`` 为后续多轮对话预留；第一版不会自动继承上一轮条件。
    """

    principal: Principal
    as_of_date: date
    previous_intent: QueryIntent | None = None
    request_id: str | None = None

    def __post_init__(self) -> None:
        # 延迟导入避免 nl2sql → security → services → nl2sql 的包初始化环。
        from backend.security.models import Principal

        if not isinstance(self.principal, Principal):
            raise TypeError("principal must be an authenticated Principal")
        if not isinstance(self.as_of_date, date):
            raise TypeError("as_of_date must be a date")
        if self.previous_intent is not None and not isinstance(
            self.previous_intent,
            QueryIntent,
        ):
            raise TypeError("previous_intent must be a QueryIntent or None")
        if self.request_id is not None and (
            not isinstance(self.request_id, str) or not self.request_id.strip()
        ):
            raise ValueError("request_id must be None or a non-empty string")


@dataclass(frozen=True, slots=True)
class EnhancementDecision:
    """一条可审计的自动补全或标准化记录。"""

    field: IntentField
    source: EnhancementSource
    rule_id: str
    original_value: str | None
    enhanced_value: str
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.field, IntentField):
            raise TypeError("field must be an IntentField")
        if not isinstance(self.source, EnhancementSource):
            raise TypeError("source must be an EnhancementSource")
        for name in ("rule_id", "enhanced_value", "reason"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must not be empty")
        if self.original_value is not None and not isinstance(
            self.original_value,
            str,
        ):
            raise TypeError("original_value must be a string or None")


@dataclass(frozen=True, slots=True)
class IntentIssue:
    """业务校验发现的一个结构化问题。"""

    field: IntentField
    kind: IssueKind
    code: str
    message: str

    def __post_init__(self) -> None:
        if not isinstance(self.field, IntentField):
            raise TypeError("field must be an IntentField")
        if not isinstance(self.kind, IssueKind):
            raise TypeError("kind must be an IssueKind")
        if not isinstance(self.code, str) or not self.code.strip():
            raise ValueError("code must not be empty")
        if not isinstance(self.message, str) or not self.message.strip():
            raise ValueError("message must not be empty")


@dataclass(frozen=True, slots=True)
class EnhancementResult:
    """意图增强器的统一返回值。"""

    original_intent: QueryIntent
    enhanced_intent: QueryIntent
    decisions: tuple[EnhancementDecision, ...] = ()
    issues: tuple[IntentIssue, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.original_intent, QueryIntent):
            raise TypeError("original_intent must be a QueryIntent")
        if not isinstance(self.enhanced_intent, QueryIntent):
            raise TypeError("enhanced_intent must be a QueryIntent")

    @property
    def is_ready(self) -> bool:
        """增强结果是否可以进入 SQL 查询规划阶段。"""

        return self.enhanced_intent.is_ready and not self.issues
