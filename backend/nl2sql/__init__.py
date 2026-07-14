"""NL2SQL 领域模型。

当前阶段只定义“自然语言被理解成什么”，还不调用大模型、不生成 SQL，
也不执行数据库查询。后续的意图分析器、校验器和 SQL 规划器都从这里导入
同一组类型，避免各模块用含义不一致的字典传递数据。
"""

from .models import (
    QUERY_INTENT_SCHEMA_VERSION,
    AggregationFunction,
    AnalysisSpec,
    AnalysisType,
    ClarificationSpec,
    ComparisonType,
    FilterCombination,
    FilterOperator,
    IntentField,
    IntentType,
    MetricRef,
    NumericFilter,
    OrganizationRef,
    OrganizationScope,
    QueryIntent,
    RankingDirection,
    ResolutionType,
    TimeGranularity,
    TimeMode,
    TimeSpec,
)

__all__ = [
    "QUERY_INTENT_SCHEMA_VERSION",
    "AggregationFunction",
    "AnalysisSpec",
    "AnalysisType",
    "ClarificationSpec",
    "ComparisonType",
    "FilterCombination",
    "FilterOperator",
    "IntentField",
    "IntentType",
    "MetricRef",
    "NumericFilter",
    "OrganizationRef",
    "OrganizationScope",
    "QueryIntent",
    "RankingDirection",
    "ResolutionType",
    "TimeGranularity",
    "TimeMode",
    "TimeSpec",
]
