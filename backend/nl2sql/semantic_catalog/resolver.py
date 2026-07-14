"""把自然语言实体词解析为 QueryIntent 使用的标准引用。"""

from __future__ import annotations

from backend.nl2sql.models import (
    MetricRef,
    OrganizationRef,
    ResolutionType,
)

from .catalog import SemanticCatalog
from .models import DimensionRef
from .normalization import normalize_semantic_text


MAX_RETURNED_CANDIDATES = 10


class SemanticResolver:
    """只依赖只读目录的确定性实体解析器。"""

    def __init__(self, catalog: SemanticCatalog) -> None:
        if not isinstance(catalog, SemanticCatalog):
            raise TypeError("catalog must be a SemanticCatalog")
        self._catalog = catalog

    @property
    def catalog(self) -> SemanticCatalog:
        return self._catalog

    def resolve_metric(self, mention: str) -> MetricRef:
        raw_text = self._require_mention(mention)

        exact = self._catalog.match_metric_name(raw_text)
        if exact is not None:
            return MetricRef(
                raw_text=raw_text,
                metric_code=exact.metric_code,
                metric_name=exact.metric_name,
                resolution=ResolutionType.EXACT,
            )

        alias = self._catalog.match_metric_alias(raw_text)
        if alias is not None:
            return MetricRef(
                raw_text=raw_text,
                metric_code=alias.metric_code,
                metric_name=alias.metric_name,
                resolution=ResolutionType.SYNONYM,
            )

        candidates = self._catalog.search_metrics(raw_text)
        if len(candidates) == 1:
            selected = candidates[0]
            return MetricRef(
                raw_text=raw_text,
                metric_code=selected.metric_code,
                metric_name=selected.metric_name,
                resolution=ResolutionType.FUZZY,
            )
        if len(candidates) > 1:
            return MetricRef(
                raw_text=raw_text,
                resolution=ResolutionType.AMBIGUOUS,
                candidates=tuple(
                    item.metric_code
                    for item in candidates[:MAX_RETURNED_CANDIDATES]
                ),
            )
        return MetricRef(
            raw_text=raw_text,
            resolution=ResolutionType.UNRESOLVED,
        )

    def resolve_organization(self, mention: str) -> OrganizationRef:
        raw_text = self._require_mention(mention)

        exact = self._catalog.match_organization_name(raw_text)
        if exact is not None:
            return OrganizationRef(
                raw_text=raw_text,
                organization_code=exact.organization_code,
                organization_name=exact.organization_name,
                resolution=ResolutionType.EXACT,
            )

        alias = self._catalog.match_organization_alias(raw_text)
        if alias is not None:
            return OrganizationRef(
                raw_text=raw_text,
                organization_code=alias.organization_code,
                organization_name=alias.organization_name,
                resolution=ResolutionType.SYNONYM,
            )

        candidates = self._catalog.search_organizations(raw_text)
        if len(candidates) == 1:
            selected = candidates[0]
            return OrganizationRef(
                raw_text=raw_text,
                organization_code=selected.organization_code,
                organization_name=selected.organization_name,
                resolution=ResolutionType.FUZZY,
            )
        if len(candidates) > 1:
            return OrganizationRef(
                raw_text=raw_text,
                resolution=ResolutionType.AMBIGUOUS,
                candidates=tuple(
                    item.organization_code
                    for item in candidates[:MAX_RETURNED_CANDIDATES]
                ),
            )
        return OrganizationRef(
            raw_text=raw_text,
            resolution=ResolutionType.UNRESOLVED,
        )

    def resolve_dimension(self, mention: str) -> DimensionRef:
        raw_text = self._require_mention(mention)

        exact = self._catalog.match_dimension_name(raw_text)
        if exact is not None:
            return DimensionRef(
                raw_text=raw_text,
                dimension_name=exact.dimension_name,
                resolution=ResolutionType.EXACT,
            )

        alias = self._catalog.match_dimension_alias(raw_text)
        if alias is not None:
            return DimensionRef(
                raw_text=raw_text,
                dimension_name=alias.dimension_name,
                resolution=ResolutionType.SYNONYM,
            )

        candidates = self._catalog.search_dimensions(raw_text)
        if len(candidates) == 1:
            return DimensionRef(
                raw_text=raw_text,
                dimension_name=candidates[0].dimension_name,
                resolution=ResolutionType.FUZZY,
            )
        if len(candidates) > 1:
            return DimensionRef(
                raw_text=raw_text,
                resolution=ResolutionType.AMBIGUOUS,
                candidates=tuple(
                    item.dimension_name
                    for item in candidates[:MAX_RETURNED_CANDIDATES]
                ),
            )
        return DimensionRef(
            raw_text=raw_text,
            resolution=ResolutionType.UNRESOLVED,
        )

    @staticmethod
    def _require_mention(mention: str) -> str:
        if not isinstance(mention, str):
            raise TypeError("mention must be a string")
        raw_text = mention.strip()
        if not normalize_semantic_text(raw_text):
            raise ValueError("mention must not be empty")
        if len(raw_text) > 200:
            raise ValueError("mention is too long")
        return raw_text
