"""不可变、只读的银行业务语义目录。"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping, Sequence, TypeVar

from backend.nl2sql.models import RankingDirection

from .errors import CatalogEntityNotFound, CatalogValidationError
from .models import (
    CatalogRankingDirection,
    CatalogRules,
    DerivedDimensionDefinition,
    MetricDefinition,
    OrganizationDefinition,
)
from .normalization import normalize_semantic_text


DefinitionT = TypeVar(
    "DefinitionT",
    MetricDefinition,
    OrganizationDefinition,
    DerivedDimensionDefinition,
)


def _require_non_empty_unique(
    values: tuple[str, ...],
    field_name: str,
) -> None:
    if not values or any(not value.strip() for value in values):
        raise CatalogValidationError(f"{field_name} must not be empty")
    if len(values) != len(set(values)):
        raise CatalogValidationError(f"{field_name} must not contain duplicates")


def _build_unique_mapping(
    definitions: Sequence[DefinitionT],
    *,
    key_attribute: str,
    label: str,
) -> Mapping[str, DefinitionT]:
    result: dict[str, DefinitionT] = {}
    for definition in definitions:
        key = getattr(definition, key_attribute)
        if key in result:
            raise CatalogValidationError(f"duplicate {label}: {key}")
        result[key] = definition
    return MappingProxyType(result)


def _build_term_indexes(
    definitions: Sequence[DefinitionT],
    *,
    identity_attribute: str,
    name_attribute: str,
    label: str,
) -> tuple[Mapping[str, str], Mapping[str, str], Mapping[str, tuple[str, ...]]]:
    """构建标准名、别名和候选搜索索引，并拒绝别名冲突。"""

    canonical_index: dict[str, str] = {}
    alias_index: dict[str, str] = {}
    search_terms: dict[str, tuple[str, ...]] = {}

    for definition in definitions:
        identity = getattr(definition, identity_attribute)
        canonical = normalize_semantic_text(
            getattr(definition, name_attribute)
        )
        if not canonical:
            raise CatalogValidationError(
                f"{label} canonical name normalizes to empty: {identity}"
            )
        if canonical in canonical_index:
            raise CatalogValidationError(
                f"duplicate normalized {label} name: {canonical}"
            )
        canonical_index[canonical] = identity

        normalized_aliases = tuple(
            normalize_semantic_text(alias) for alias in definition.aliases
        )
        search_terms[identity] = (canonical, *normalized_aliases)
        for alias in normalized_aliases:
            existing = alias_index.get(alias)
            if existing is not None and existing != identity:
                raise CatalogValidationError(
                    f"{label} alias maps to multiple entities: {alias}"
                )
            alias_index[alias] = identity

    # 标准名的权威性高于别名，别名不得占用另一个实体的标准名。
    for term, identity in alias_index.items():
        canonical_identity = canonical_index.get(term)
        if canonical_identity is not None and canonical_identity != identity:
            raise CatalogValidationError(
                f"{label} alias conflicts with canonical name: {term}"
            )

    return (
        MappingProxyType(canonical_index),
        MappingProxyType(alias_index),
        MappingProxyType(search_terms),
    )


@dataclass(frozen=True, slots=True)
class SemanticCatalog:
    """一个已完整加载的版本化目录快照。

    目录建立后不再访问文件，所有索引也用只读 MappingProxyType 保存。因此
    一次请求看到的业务定义不会在执行中途发生变化。
    """

    version: str
    dialect: str
    query_database: str
    allowed_objects: tuple[str, ...]
    evaluation_only_files: tuple[str, ...]
    relationships: tuple[str, ...]
    rules: CatalogRules
    metrics: tuple[MetricDefinition, ...]
    organizations: tuple[OrganizationDefinition, ...]
    dimensions: tuple[DerivedDimensionDefinition, ...]

    _metrics_by_code: Mapping[str, MetricDefinition] = field(
        init=False,
        repr=False,
    )
    _organizations_by_code: Mapping[str, OrganizationDefinition] = field(
        init=False,
        repr=False,
    )
    _dimensions_by_name: Mapping[str, DerivedDimensionDefinition] = field(
        init=False,
        repr=False,
    )
    _metric_names: Mapping[str, str] = field(init=False, repr=False)
    _metric_aliases: Mapping[str, str] = field(init=False, repr=False)
    _metric_search_terms: Mapping[str, tuple[str, ...]] = field(
        init=False,
        repr=False,
    )
    _organization_names: Mapping[str, str] = field(init=False, repr=False)
    _organization_aliases: Mapping[str, str] = field(init=False, repr=False)
    _organization_search_terms: Mapping[str, tuple[str, ...]] = field(
        init=False,
        repr=False,
    )
    _dimension_names: Mapping[str, str] = field(init=False, repr=False)
    _dimension_aliases: Mapping[str, str] = field(init=False, repr=False)
    _dimension_search_terms: Mapping[str, tuple[str, ...]] = field(
        init=False,
        repr=False,
    )

    def __post_init__(self) -> None:
        for name, value in (
            ("version", self.version),
            ("dialect", self.dialect),
            ("query_database", self.query_database),
        ):
            if not isinstance(value, str) or not value.strip():
                raise CatalogValidationError(f"{name} must not be empty")

        _require_non_empty_unique(self.allowed_objects, "allowed_objects")
        _require_non_empty_unique(self.relationships, "relationships")
        if not self.metrics:
            raise CatalogValidationError("catalog must contain metrics")
        if not self.organizations:
            raise CatalogValidationError("catalog must contain organizations")
        if not self.dimensions:
            raise CatalogValidationError("catalog must contain dimensions")

        object.__setattr__(
            self,
            "_metrics_by_code",
            _build_unique_mapping(
                self.metrics,
                key_attribute="metric_code",
                label="metric code",
            ),
        )
        object.__setattr__(
            self,
            "_organizations_by_code",
            _build_unique_mapping(
                self.organizations,
                key_attribute="organization_code",
                label="organization code",
            ),
        )
        object.__setattr__(
            self,
            "_dimensions_by_name",
            _build_unique_mapping(
                self.dimensions,
                key_attribute="dimension_name",
                label="dimension name",
            ),
        )

        metric_indexes = _build_term_indexes(
            self.metrics,
            identity_attribute="metric_code",
            name_attribute="metric_name",
            label="metric",
        )
        organization_indexes = _build_term_indexes(
            self.organizations,
            identity_attribute="organization_code",
            name_attribute="organization_name",
            label="organization",
        )
        dimension_indexes = _build_term_indexes(
            self.dimensions,
            identity_attribute="dimension_name",
            name_attribute="dimension_name",
            label="dimension",
        )
        for attribute, index in zip(
            (
                "_metric_names",
                "_metric_aliases",
                "_metric_search_terms",
                "_organization_names",
                "_organization_aliases",
                "_organization_search_terms",
                "_dimension_names",
                "_dimension_aliases",
                "_dimension_search_terms",
            ),
            (*metric_indexes, *organization_indexes, *dimension_indexes),
            strict=True,
        ):
            object.__setattr__(self, attribute, index)

    def get_metric(self, metric_code: str) -> MetricDefinition | None:
        return self._metrics_by_code.get(metric_code)

    def require_metric(self, metric_code: str) -> MetricDefinition:
        metric = self.get_metric(metric_code)
        if metric is None:
            raise CatalogEntityNotFound(f"unknown metric code: {metric_code}")
        return metric

    def get_organization(
        self,
        organization_code: str,
    ) -> OrganizationDefinition | None:
        return self._organizations_by_code.get(organization_code)

    def require_organization(
        self,
        organization_code: str,
    ) -> OrganizationDefinition:
        organization = self.get_organization(organization_code)
        if organization is None:
            raise CatalogEntityNotFound(
                f"unknown organization code: {organization_code}"
            )
        return organization

    def get_dimension(
        self,
        dimension_name: str,
    ) -> DerivedDimensionDefinition | None:
        return self._dimensions_by_name.get(dimension_name)

    def supports_growth_rate(self, metric_code: str) -> bool:
        return self.require_metric(metric_code).supports_growth_rate

    def ranking_order(
        self,
        metric_code: str,
        requested: RankingDirection,
    ) -> CatalogRankingDirection:
        """把用户的 highest/lowest/best/worst 转成目录控制的排序方向。"""

        metric = self.require_metric(metric_code)
        if requested is RankingDirection.HIGHEST:
            return CatalogRankingDirection.DESC
        if requested is RankingDirection.LOWEST:
            return CatalogRankingDirection.ASC
        if requested is RankingDirection.BEST:
            return metric.ranking_direction
        if requested is RankingDirection.WORST:
            return metric.ranking_direction.reversed()
        raise TypeError("requested must be a RankingDirection")

    def match_metric_name(self, text: str) -> MetricDefinition | None:
        code = self._metric_names.get(normalize_semantic_text(text))
        return self.get_metric(code) if code is not None else None

    def match_metric_alias(self, text: str) -> MetricDefinition | None:
        code = self._metric_aliases.get(normalize_semantic_text(text))
        return self.get_metric(code) if code is not None else None

    def search_metrics(self, text: str) -> tuple[MetricDefinition, ...]:
        codes = self._search(text, self._metric_search_terms)
        return tuple(self._metrics_by_code[code] for code in codes)

    def match_organization_name(
        self,
        text: str,
    ) -> OrganizationDefinition | None:
        code = self._organization_names.get(normalize_semantic_text(text))
        return self.get_organization(code) if code is not None else None

    def match_organization_alias(
        self,
        text: str,
    ) -> OrganizationDefinition | None:
        code = self._organization_aliases.get(normalize_semantic_text(text))
        return self.get_organization(code) if code is not None else None

    def search_organizations(
        self,
        text: str,
    ) -> tuple[OrganizationDefinition, ...]:
        codes = self._search(text, self._organization_search_terms)
        return tuple(self._organizations_by_code[code] for code in codes)

    def match_dimension_name(
        self,
        text: str,
    ) -> DerivedDimensionDefinition | None:
        name = self._dimension_names.get(normalize_semantic_text(text))
        return self.get_dimension(name) if name is not None else None

    def match_dimension_alias(
        self,
        text: str,
    ) -> DerivedDimensionDefinition | None:
        name = self._dimension_aliases.get(normalize_semantic_text(text))
        return self.get_dimension(name) if name is not None else None

    def search_dimensions(
        self,
        text: str,
    ) -> tuple[DerivedDimensionDefinition, ...]:
        names = self._search(text, self._dimension_search_terms)
        return tuple(self._dimensions_by_name[name] for name in names)

    @staticmethod
    def _search(
        text: str,
        search_terms: Mapping[str, tuple[str, ...]],
    ) -> tuple[str, ...]:
        normalized = normalize_semantic_text(text)
        # 单字包含匹配噪声过高，只允许标准名/别名的精确匹配处理。
        if len(normalized) < 2:
            return ()

        matches = {
            identity
            for identity, terms in search_terms.items()
            if any(
                normalized in term or term in normalized
                for term in terms
            )
        }
        return tuple(sorted(matches))
