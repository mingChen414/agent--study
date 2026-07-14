"""语义目录自身的数据模型。

这些模型描述“系统知道哪些业务事实”，与 ``QueryIntent`` 描述的“用户想
查什么”相互独立。
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from backend.nl2sql.models import ResolutionType

from .normalization import normalize_semantic_text


MetricCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^ZB\d{3}$"),
]
OrganizationCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^ORG\d{3}$"),
]
NonEmptyText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]


class CatalogModel(BaseModel):
    """目录对象统一使用严格、不可变配置。"""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_default=True,
        str_strip_whitespace=True,
    )


class CatalogRankingDirection(str, Enum):
    ASC = "asc"
    DESC = "desc"

    def reversed(self) -> "CatalogRankingDirection":
        if self is CatalogRankingDirection.ASC:
            return CatalogRankingDirection.DESC
        return CatalogRankingDirection.ASC


def _unique_aliases(value: tuple[str, ...]) -> tuple[str, ...]:
    normalized = tuple(normalize_semantic_text(alias) for alias in value)
    if any(not alias for alias in normalized):
        raise ValueError("alias must not be empty after normalization")
    if len(normalized) != len(set(normalized)):
        raise ValueError("aliases must not contain normalized duplicates")
    return value


class MetricDefinition(CatalogModel):
    """一个指标的标准编码、口径和查询规则。"""

    metric_code: MetricCode
    metric_name: Annotated[NonEmptyText, StringConstraints(max_length=100)]
    metric_definition: Annotated[
        NonEmptyText,
        StringConstraints(max_length=1_000),
    ]
    unit: Annotated[NonEmptyText, StringConstraints(max_length=20)]
    is_ratio: bool
    ranking_direction: CatalogRankingDirection
    supports_growth_rate: bool
    aliases: tuple[NonEmptyText, ...] = Field(default_factory=tuple, max_length=50)

    @field_validator("aliases")
    @classmethod
    def aliases_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_aliases(value)

    @model_validator(mode="after")
    def canonical_name_is_not_repeated_as_alias(self) -> "MetricDefinition":
        canonical = normalize_semantic_text(self.metric_name)
        if canonical in {
            normalize_semantic_text(alias) for alias in self.aliases
        }:
            raise ValueError("metric aliases must not repeat canonical name")
        return self


class OrganizationDefinition(CatalogModel):
    """一个匿名银行机构的标准编码和受控别名。"""

    organization_code: OrganizationCode
    organization_name: Annotated[
        NonEmptyText,
        StringConstraints(max_length=100),
    ]
    aliases: tuple[NonEmptyText, ...] = Field(default_factory=tuple, max_length=50)

    @field_validator("aliases")
    @classmethod
    def aliases_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_aliases(value)

    @model_validator(mode="after")
    def canonical_name_is_not_repeated_as_alias(
        self,
    ) -> "OrganizationDefinition":
        canonical = normalize_semantic_text(self.organization_name)
        if canonical in {
            normalize_semantic_text(alias) for alias in self.aliases
        }:
            raise ValueError(
                "organization aliases must not repeat canonical name"
            )
        return self


class DerivedDimensionDefinition(CatalogModel):
    """较年初、增幅、排名等不能直接等同于数据库列的业务口径。"""

    dimension_name: Annotated[NonEmptyText, StringConstraints(max_length=100)]
    definition: Annotated[NonEmptyText, StringConstraints(max_length=1_000)]
    aliases: tuple[NonEmptyText, ...] = Field(default_factory=tuple, max_length=50)

    @field_validator("aliases")
    @classmethod
    def aliases_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_aliases(value)

    @model_validator(mode="after")
    def canonical_name_is_not_repeated_as_alias(
        self,
    ) -> "DerivedDimensionDefinition":
        canonical = normalize_semantic_text(self.dimension_name)
        if canonical in {
            normalize_semantic_text(alias) for alias in self.aliases
        }:
            raise ValueError(
                "dimension aliases must not repeat canonical name"
            )
        return self


class CatalogRules(CatalogModel):
    """语义目录中跨指标使用的确定性规则。"""

    latest: NonEmptyText
    province_average: NonEmptyText
    lower_is_better_metrics: tuple[MetricCode, ...]
    growth_rate_not_supported_for: tuple[MetricCode, ...]
    better_performance: NonEmptyText
    worse_performance: NonEmptyText

    @field_validator(
        "lower_is_better_metrics",
        "growth_rate_not_supported_for",
    )
    @classmethod
    def metric_codes_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("rule metric codes must not contain duplicates")
        return value


class DimensionRef(CatalogModel):
    """派生维度自然词的解析结果。"""

    raw_text: Annotated[NonEmptyText, StringConstraints(max_length=200)]
    dimension_name: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = None
    resolution: ResolutionType
    candidates: tuple[NonEmptyText, ...] = Field(
        default_factory=tuple,
        max_length=10,
    )

    @model_validator(mode="after")
    def resolution_state_is_consistent(self) -> "DimensionRef":
        if self.resolution.is_resolved:
            if self.dimension_name is None:
                raise ValueError("resolved dimension requires dimension_name")
            if self.candidates:
                raise ValueError("resolved dimension must not contain candidates")
        elif self.resolution is ResolutionType.AMBIGUOUS:
            if self.dimension_name is not None or len(self.candidates) < 2:
                raise ValueError(
                    "ambiguous dimension requires at least two candidates"
                )
        else:
            if self.dimension_name is not None or self.candidates:
                raise ValueError(
                    "unresolved dimension must not select or suggest a dimension"
                )
        return self
