"""银行 NL2SQL 的结构化意图数据模型。

本模块是自然语言层与查询规划层之间的稳定契约：

    用户问题 -> QueryIntent -> QueryPlan -> 参数化 SQL -> PermissionGateway

这里刻意不读取语义目录，也不访问数据库。模型只保证数据的结构正确、
状态不矛盾；诸如 ``ZB001`` 是否真实存在、指标是否支持增幅等业务规则，
由下一阶段的 SemanticCatalog 和 IntentValidator 根据版本化目录判断。
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Annotated, Literal, TypeVar

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)


QUERY_INTENT_SCHEMA_VERSION = "query-intent/v1"

# 这些上限既是产品约束，也是资源保护。即使模型异常地产生了超大数组，
# 数据也不能继续传给查询规划器。
MAX_QUESTION_LENGTH = 2_000
MAX_METRICS = 10
MAX_ORGANIZATIONS = 50
MAX_FILTERS = 10
MAX_CANDIDATES = 10
MAX_TOP_N = 50


NonEmptyText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
MetricCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^ZB\d{3}$"),
]
OrganizationCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^ORG\d{3}$"),
]


class IntentModel(BaseModel):
    """所有意图模型共享的防御性配置。"""

    model_config = ConfigDict(
        # 模型或客户端多给 role、sql、database_path 等字段时直接拒绝。
        extra="forbid",
        # 创建后不允许业务代码原地篡改，修改必须产生一个新对象。
        frozen=True,
        # 默认值也执行校验，避免默认配置绕过约束。
        validate_default=True,
        str_strip_whitespace=True,
    )


class IntentType(str, Enum):
    """用户请求的业务类型，不把“需要追问”混成一种意图。"""

    DATA_QUERY = "data_query"
    UNSUPPORTED = "unsupported"


class ResolutionType(str, Enum):
    """用户原话如何映射为标准业务对象。"""

    EXACT = "exact"
    SYNONYM = "synonym"
    NORMALIZED = "normalized"
    FUZZY = "fuzzy"
    AMBIGUOUS = "ambiguous"
    UNRESOLVED = "unresolved"

    @property
    def is_resolved(self) -> bool:
        return self in {
            ResolutionType.EXACT,
            ResolutionType.SYNONYM,
            ResolutionType.NORMALIZED,
            ResolutionType.FUZZY,
        }


class IntentField(str, Enum):
    """澄清流程可引用的稳定字段名。"""

    METRIC = "metric"
    ORGANIZATION = "organization"
    TIME = "time"
    ANALYSIS = "analysis"
    FILTER = "filter"


class OrganizationScope(str, Enum):
    """区分“没识别到机构”和“用户明确要查询全部机构”。"""

    EXPLICIT = "explicit"
    # CURRENT 只表达“当前登录主体所属机构”，具体机构编码必须从可信
    # Principal 注入，不能由大模型填写。
    CURRENT = "current"
    ALL = "all"


class TimeMode(str, Enum):
    """时间条件将如何进入查询计划。"""

    POINT = "point"
    RANGE = "range"
    # LATEST 表示在当前机构/指标筛选范围内查询最大 data_date。
    LATEST = "latest"


class TimeGranularity(str, Enum):
    DAY = "day"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"


class AnalysisType(str, Enum):
    """第一版问数系统支持和预留的分析方式。"""

    POINT_VALUE = "point_value"
    TREND = "trend"
    COMPARISON = "comparison"
    RANKING = "ranking"
    CHANGE_AMOUNT = "change_amount"
    GROWTH_RATE = "growth_rate"
    AGGREGATION = "aggregation"


class ComparisonType(str, Enum):
    """当前值需要与哪个基准期比较。"""

    NONE = "none"
    YEAR_START = "year_start"
    PREVIOUS_MONTH = "previous_month"
    PREVIOUS_QUARTER = "previous_quarter"
    YEAR_OVER_YEAR = "year_over_year"
    CUSTOM_PERIOD = "custom_period"


class RankingDirection(str, Enum):
    """描述用户语义，而不是直接暴露 SQL 的 ASC/DESC。

    BEST/WORST 必须保留到查询规划阶段。例如不良贷款率“最好”意味着数值
    最低，而存款余额“最好”通常意味着数值最高，具体方向由语义目录决定。
    """

    HIGHEST = "highest"
    LOWEST = "lowest"
    BEST = "best"
    WORST = "worst"


class AggregationFunction(str, Enum):
    AVG = "avg"
    SUM = "sum"
    MIN = "min"
    MAX = "max"
    COUNT = "count"


class FilterOperator(str, Enum):
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    EQ = "eq"
    NE = "ne"


class FilterCombination(str, Enum):
    AND = "and"
    OR = "or"


ValueT = TypeVar("ValueT")


def _ensure_unique(
    values: tuple[ValueT, ...],
    field_name: str,
) -> tuple[ValueT, ...]:
    """拒绝重复数组，避免同一个条件被 SQL 规划器重复生成。"""

    if len(values) != len(set(values)):
        raise ValueError(f"{field_name} must not contain duplicates")
    return values


class MetricRef(IntentModel):
    """用户指标词与标准指标编码之间的映射结果。"""

    raw_text: Annotated[NonEmptyText, StringConstraints(max_length=200)]
    metric_code: MetricCode | None = None
    metric_name: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = None
    resolution: ResolutionType
    # 歧义时仅保存语义目录中真实的候选编码；显示名称可再从目录查询。
    candidates: tuple[MetricCode, ...] = Field(
        default_factory=tuple,
        max_length=MAX_CANDIDATES,
    )

    @field_validator("candidates")
    @classmethod
    def candidates_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _ensure_unique(value, "candidates")

    @model_validator(mode="after")
    def resolution_state_is_consistent(self) -> "MetricRef":
        if self.resolution.is_resolved:
            if self.metric_code is None or self.metric_name is None:
                raise ValueError(
                    "resolved metric requires metric_code and metric_name"
                )
            if self.candidates:
                raise ValueError("resolved metric must not contain candidates")
        elif self.resolution is ResolutionType.AMBIGUOUS:
            if self.metric_code is not None or self.metric_name is not None:
                raise ValueError("ambiguous metric must not select a metric")
            if len(self.candidates) < 2:
                raise ValueError("ambiguous metric requires at least two candidates")
        else:  # UNRESOLVED
            if self.metric_code is not None or self.metric_name is not None:
                raise ValueError("unresolved metric must not select a metric")
            if self.candidates:
                raise ValueError("unresolved metric must not contain candidates")
        return self


class OrganizationRef(IntentModel):
    """用户机构词与匿名标准机构编码之间的映射结果。"""

    raw_text: Annotated[NonEmptyText, StringConstraints(max_length=200)]
    organization_code: OrganizationCode | None = None
    organization_name: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = None
    resolution: ResolutionType
    candidates: tuple[OrganizationCode, ...] = Field(
        default_factory=tuple,
        max_length=MAX_CANDIDATES,
    )

    @field_validator("candidates")
    @classmethod
    def candidates_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _ensure_unique(value, "candidates")

    @model_validator(mode="after")
    def resolution_state_is_consistent(self) -> "OrganizationRef":
        if self.resolution.is_resolved:
            if self.organization_code is None or self.organization_name is None:
                raise ValueError(
                    "resolved organization requires organization_code and name"
                )
            if self.candidates:
                raise ValueError(
                    "resolved organization must not contain candidates"
                )
        elif self.resolution is ResolutionType.AMBIGUOUS:
            if self.organization_code is not None or self.organization_name is not None:
                raise ValueError(
                    "ambiguous organization must not select an organization"
                )
            if len(self.candidates) < 2:
                raise ValueError(
                    "ambiguous organization requires at least two candidates"
                )
        else:  # UNRESOLVED
            if self.organization_code is not None or self.organization_name is not None:
                raise ValueError(
                    "unresolved organization must not select an organization"
                )
            if self.candidates:
                raise ValueError(
                    "unresolved organization must not contain candidates"
                )
        return self


class TimeSpec(IntentModel):
    """可复现的时间解释结果。

    ``as_of_date`` 是解析“今年、上季度、最近三个月”等相对表达时使用的
    基准日期。即使以后重放同一请求，也能还原当时为什么得到这些日期。
    """

    raw_text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ]
    resolution: ResolutionType
    mode: TimeMode | None = None
    start_date: date | None = None
    end_date: date | None = None
    granularity: TimeGranularity | None = None
    as_of_date: date

    @model_validator(mode="after")
    def time_state_is_consistent(self) -> "TimeSpec":
        if not self.resolution.is_resolved:
            if any(
                value is not None
                for value in (
                    self.mode,
                    self.start_date,
                    self.end_date,
                    self.granularity,
                )
            ):
                raise ValueError(
                    "ambiguous or unresolved time must not contain normalized values"
                )
            return self

        if self.mode is None or self.granularity is None:
            raise ValueError("resolved time requires mode and granularity")

        if self.mode is TimeMode.LATEST:
            if self.start_date is not None or self.end_date is not None:
                raise ValueError("latest time must not contain fixed dates")
            return self

        if self.start_date is None or self.end_date is None:
            raise ValueError("point or range time requires start_date and end_date")
        if self.start_date > self.end_date:
            raise ValueError("start_date must not be after end_date")
        if self.mode is TimeMode.POINT and self.start_date != self.end_date:
            raise ValueError("point time requires equal start_date and end_date")
        if self.mode is TimeMode.RANGE and self.start_date == self.end_date:
            raise ValueError("range time requires different start_date and end_date")
        return self


class AnalysisSpec(IntentModel):
    """用户希望对指标执行的分析动作。"""

    analysis_type: AnalysisType
    comparison_type: ComparisonType = ComparisonType.NONE
    ranking_direction: RankingDirection | None = None
    top_n: int | None = Field(default=None, ge=1, le=MAX_TOP_N)
    aggregation: AggregationFunction | None = None

    @model_validator(mode="after")
    def analysis_options_match_type(self) -> "AnalysisSpec":
        is_ranking = self.analysis_type is AnalysisType.RANKING
        if is_ranking and self.ranking_direction is None:
            raise ValueError("ranking analysis requires ranking_direction")
        if not is_ranking and (
            self.ranking_direction is not None or self.top_n is not None
        ):
            raise ValueError(
                "ranking_direction and top_n are only valid for ranking"
            )

        is_aggregation = self.analysis_type is AnalysisType.AGGREGATION
        if is_aggregation != (self.aggregation is not None):
            raise ValueError(
                "aggregation function is required only for aggregation analysis"
            )

        requires_comparison = self.analysis_type in {
            AnalysisType.CHANGE_AMOUNT,
            AnalysisType.GROWTH_RATE,
        }
        if requires_comparison and self.comparison_type is ComparisonType.NONE:
            raise ValueError(
                "change amount or growth rate requires comparison_type"
            )
        if not requires_comparison and self.comparison_type is not ComparisonType.NONE:
            raise ValueError(
                "comparison_type is only valid for change amount or growth rate"
            )
        return self


class NumericFilter(IntentModel):
    """一个可安全转换成参数化谓词的数值条件。"""

    metric_code: MetricCode
    operator: FilterOperator
    value: Decimal
    unit: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=20),
    ] = None

    @field_validator("value")
    @classmethod
    def value_must_be_finite(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("filter value must be finite")
        return value


class ClarificationSpec(IntentModel):
    """信息不足是正常业务状态，用显式对象表达而不是抛 500 异常。"""

    required: bool = False
    missing_fields: tuple[IntentField, ...] = Field(
        default_factory=tuple,
        max_length=len(IntentField),
    )
    ambiguous_fields: tuple[IntentField, ...] = Field(
        default_factory=tuple,
        max_length=len(IntentField),
    )
    unresolved_fields: tuple[IntentField, ...] = Field(
        default_factory=tuple,
        max_length=len(IntentField),
    )
    question: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
    ] = None

    @field_validator(
        "missing_fields",
        "ambiguous_fields",
        "unresolved_fields",
    )
    @classmethod
    def fields_are_unique(
        cls,
        value: tuple[IntentField, ...],
    ) -> tuple[IntentField, ...]:
        return _ensure_unique(value, "clarification fields")

    @model_validator(mode="after")
    def clarification_state_is_consistent(self) -> "ClarificationSpec":
        fields = (
            self.missing_fields
            + self.ambiguous_fields
            + self.unresolved_fields
        )
        if len(fields) != len(set(fields)):
            raise ValueError(
                "a clarification field must have exactly one problem type"
            )
        if self.required:
            if not fields:
                raise ValueError(
                    "required clarification must identify at least one field"
                )
            if self.question is None:
                raise ValueError("required clarification needs a question")
        elif fields or self.question is not None:
            raise ValueError(
                "non-required clarification must not contain fields or question"
            )
        return self


class QueryIntent(IntentModel):
    """一次自然语言理解的完整、版本化输出。"""

    schema_version: Literal["query-intent/v1"] = QUERY_INTENT_SCHEMA_VERSION
    source_question: Annotated[
        NonEmptyText,
        StringConstraints(max_length=MAX_QUESTION_LENGTH),
    ]
    intent_type: IntentType

    metrics: tuple[MetricRef, ...] = Field(
        default_factory=tuple,
        max_length=MAX_METRICS,
    )
    organization_scope: OrganizationScope = OrganizationScope.EXPLICIT
    organizations: tuple[OrganizationRef, ...] = Field(
        default_factory=tuple,
        max_length=MAX_ORGANIZATIONS,
    )
    time: TimeSpec | None = None
    analysis: AnalysisSpec | None = None
    filters: tuple[NumericFilter, ...] = Field(
        default_factory=tuple,
        max_length=MAX_FILTERS,
    )
    filter_combination: FilterCombination = FilterCombination.AND

    clarification: ClarificationSpec = Field(
        default_factory=ClarificationSpec
    )
    unsupported_reason: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
    ] = None

    @model_validator(mode="after")
    def intent_state_is_consistent(self) -> "QueryIntent":
        self._validate_unique_resolved_codes()

        if (
            self.organization_scope is not OrganizationScope.EXPLICIT
            and self.organizations
        ):
            raise ValueError(
                "non-explicit organization scope must not include organizations"
            )

        if self.intent_type is IntentType.UNSUPPORTED:
            if self.unsupported_reason is None:
                raise ValueError("unsupported intent requires unsupported_reason")
            if any(
                (
                    self.metrics,
                    self.organizations,
                    self.time is not None,
                    self.analysis is not None,
                    self.filters,
                    self.clarification.required,
                )
            ):
                raise ValueError(
                    "unsupported intent must not carry an executable query payload"
                )
            return self

        if self.unsupported_reason is not None:
            raise ValueError("data query must not contain unsupported_reason")

        self._validate_resolution_clarifications()
        self._validate_missing_data_is_explicit()
        return self

    def _validate_unique_resolved_codes(self) -> None:
        metric_codes = tuple(
            ref.metric_code for ref in self.metrics if ref.metric_code is not None
        )
        organization_codes = tuple(
            ref.organization_code
            for ref in self.organizations
            if ref.organization_code is not None
        )
        _ensure_unique(metric_codes, "resolved metric codes")
        _ensure_unique(organization_codes, "resolved organization codes")

    def _validate_resolution_clarifications(self) -> None:
        ambiguous = set(self.clarification.ambiguous_fields)
        unresolved = set(self.clarification.unresolved_fields)

        # 一个字段可以包含多个用户提及，例如“贷款和火星指标”分别得到
        # AMBIGUOUS 与 UNRESOLVED。ClarificationSpec 对每个字段只保留一个
        # 问题类型，因此按 UNRESOLVED > AMBIGUOUS 聚合，而不是要求同一字段
        # 同时出现在两个互斥集合中。
        self._validate_entity_resolution_clarification(
            resolutions=tuple(ref.resolution for ref in self.metrics),
            field=IntentField.METRIC,
            ambiguous=ambiguous,
            unresolved=unresolved,
        )
        self._validate_entity_resolution_clarification(
            resolutions=tuple(
                ref.resolution for ref in self.organizations
            ),
            field=IntentField.ORGANIZATION,
            ambiguous=ambiguous,
            unresolved=unresolved,
        )
        if self.time is not None:
            if (
                self.time.resolution is ResolutionType.UNRESOLVED
                and IntentField.TIME not in unresolved
            ):
                raise ValueError(
                    "unresolved time must be declared in clarification"
                )
            if (
                self.time.resolution is ResolutionType.AMBIGUOUS
                and IntentField.TIME not in ambiguous
            ):
                raise ValueError(
                    "ambiguous time must be declared in clarification"
                )

    @staticmethod
    def _validate_entity_resolution_clarification(
        *,
        resolutions: tuple[ResolutionType, ...],
        field: IntentField,
        ambiguous: set[IntentField],
        unresolved: set[IntentField],
    ) -> None:
        if ResolutionType.UNRESOLVED in resolutions:
            if field not in unresolved:
                raise ValueError(
                    f"unresolved {field.value} must be declared in clarification"
                )
            return
        if ResolutionType.AMBIGUOUS in resolutions and field not in ambiguous:
            raise ValueError(
                f"ambiguous {field.value} must be declared in clarification"
            )

    def _validate_missing_data_is_explicit(self) -> None:
        """缺字段可以存在，但必须明确进入追问状态。"""

        missing = set(self.clarification.missing_fields)
        has_metric_evidence = bool(self.metrics)
        has_organization_evidence = bool(self.organizations)

        required_missing = set()
        if not has_metric_evidence:
            required_missing.add(IntentField.METRIC)
        if (
            self.organization_scope is OrganizationScope.EXPLICIT
            and not has_organization_evidence
        ):
            required_missing.add(IntentField.ORGANIZATION)
        if self.time is None:
            required_missing.add(IntentField.TIME)
        if self.analysis is None:
            required_missing.add(IntentField.ANALYSIS)

        if not required_missing.issubset(missing):
            fields = sorted(field.value for field in required_missing - missing)
            raise ValueError(
                "missing query data must be declared in clarification: "
                + ", ".join(fields)
            )

    @property
    def is_ready(self) -> bool:
        """表示结构上可进入下一阶段；业务目录校验仍由校验器负责。"""

        return (
            self.intent_type is IntentType.DATA_QUERY
            and not self.clarification.required
        )
