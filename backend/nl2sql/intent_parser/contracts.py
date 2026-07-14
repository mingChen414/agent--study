"""IntentParser 与后续 IntentAssembler 之间的数据契约。

本模块只定义“大模型从用户原话中提取到了什么”，不访问语义目录、不补全
机构编码、不生成 SQL，也不判断权限。所有对象都严格、不可变，适合直接
生成结构化输出 JSON Schema，并在接收模型响应时进行边界校验。
"""

from __future__ import annotations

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
    MAX_METRICS,
    MAX_ORGANIZATIONS,
    MAX_QUESTION_LENGTH,
    MAX_TOP_N,
    AggregationFunction,
    AnalysisType,
    ComparisonType,
    IntentType,
    OrganizationScope,
    QueryIntent,
    RankingDirection,
)


PARSED_INTENT_SCHEMA_VERSION = "parsed-intent/v1"
PARSE_RESULT_SCHEMA_VERSION = "intent-parse-result/v1"

NonEmptyText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
MentionText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]

class ParserContract(BaseModel):
    """解析契约共享的防御性配置。"""

    model_config = ConfigDict(
        # 模型输出出现 sql、role、database_path 等未声明字段时立即拒绝。
        extra="forbid",
        frozen=True,
        validate_default=True,
        str_strip_whitespace=True,
    )


def _ensure_unique_mentions(
    mentions: tuple[str, ...],
    field_name: str,
) -> tuple[str, ...]:
    """拒绝大小写或空白差异造成的重复提及。"""

    normalized = tuple(
        " ".join(mention.split()).casefold() for mention in mentions
    )
    if len(normalized) != len(set(normalized)):
        raise ValueError(f"{field_name} must not contain duplicate mentions")
    return mentions


class ParsedAnalysis(ParserContract):
    """用户原话中明确出现的分析线索。

    这是“大模型提取草稿”，所以允许信息不完整。例如用户只说“排前三”时，
    可以先得到 ``top_n=3``，而不允许模型为了满足最终 AnalysisSpec 的严格
    约束去猜测缺失字段。后续由 IntentAssembler 和 IntentEnhancer 处理。
    """

    analysis_type: AnalysisType | None = None
    comparison_type: ComparisonType | None = None
    ranking_direction: RankingDirection | None = None
    top_n: int | None = Field(default=None, ge=1, le=MAX_TOP_N)
    aggregation: AggregationFunction | None = None

    @model_validator(mode="after")
    def analysis_contains_a_real_signal(self) -> "ParsedAnalysis":
        if all(
            value is None
            for value in (
                self.analysis_type,
                self.comparison_type,
                self.ranking_direction,
                self.top_n,
                self.aggregation,
            )
        ):
            raise ValueError("parsed analysis must contain at least one signal")

        # 如果模型已经给出明确分析类型，就拒绝明显互相矛盾的选项；如果
        # analysis_type 还缺失，则保留局部线索交给后续增强器判断。
        if (
            self.analysis_type is not None
            and self.analysis_type is not AnalysisType.RANKING
            and (self.ranking_direction is not None or self.top_n is not None)
        ):
            raise ValueError(
                "ranking_direction and top_n conflict with analysis_type"
            )
        if (
            self.analysis_type is not None
            and self.analysis_type is not AnalysisType.AGGREGATION
            and self.aggregation is not None
        ):
            raise ValueError("aggregation conflicts with analysis_type")
        return self


class ParsedIntentDraft(ParserContract):
    """IntentParser 从一次用户问题中提取的未增强意图草稿。"""

    schema_version: Literal["parsed-intent/v1"] = PARSED_INTENT_SCHEMA_VERSION
    source_question: Annotated[
        NonEmptyText,
        StringConstraints(max_length=MAX_QUESTION_LENGTH),
    ]
    intent_type: IntentType

    # 只保存用户自然语言，不允许大模型填写 ZB001、ORG001 等标准编码。
    metric_mentions: tuple[MentionText, ...] = Field(
        default_factory=tuple,
        max_length=MAX_METRICS,
    )
    organization_scope: OrganizationScope = OrganizationScope.EXPLICIT
    organization_mentions: tuple[MentionText, ...] = Field(
        default_factory=tuple,
        max_length=MAX_ORGANIZATIONS,
    )
    time_expression: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = None
    analysis: ParsedAnalysis | None = None
    unsupported_reason: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
    ] = None

    @field_validator("metric_mentions", "organization_mentions")
    @classmethod
    def mentions_are_unique(
        cls,
        value: tuple[str, ...],
    ) -> tuple[str, ...]:
        return _ensure_unique_mentions(value, "mentions")

    @model_validator(mode="after")
    def draft_state_is_consistent(self) -> "ParsedIntentDraft":
        if (
            self.organization_scope is not OrganizationScope.EXPLICIT
            and self.organization_mentions
        ):
            raise ValueError(
                "non-explicit organization scope must not contain mentions"
            )

        if self.intent_type is IntentType.UNSUPPORTED:
            if self.unsupported_reason is None:
                raise ValueError(
                    "unsupported intent requires unsupported_reason"
                )
            if any(
                (
                    self.metric_mentions,
                    self.organization_scope is not OrganizationScope.EXPLICIT,
                    self.organization_mentions,
                    self.time_expression is not None,
                    self.analysis is not None,
                )
            ):
                raise ValueError(
                    "unsupported intent must not contain query extraction fields"
                )
            return self

        if self.unsupported_reason is not None:
            raise ValueError(
                "data query draft must not contain unsupported_reason"
            )
        return self


class AssemblyResult(ParserContract):
    """IntentAssembler 的输出及暂时无法装配的分析线索。

    ``pending_analysis`` 防止“前三家”这类局部信息因为还不能构造严格的
    AnalysisSpec 而丢失。后续追问或增强逻辑仍可查看原始 Draft 和该线索。
    """

    draft: ParsedIntentDraft
    intent: QueryIntent
    pending_analysis: ParsedAnalysis | None = None


class ParseResult(ParserContract):
    """一次 IntentParser 调用的草稿及可审计版本信息。"""

    schema_version: Literal["intent-parse-result/v1"] = (
        PARSE_RESULT_SCHEMA_VERSION
    )
    draft: ParsedIntentDraft
    model_name: Annotated[
        NonEmptyText,
        StringConstraints(max_length=100),
    ]
    prompt_version: Annotated[
        NonEmptyText,
        StringConstraints(max_length=100),
    ]
