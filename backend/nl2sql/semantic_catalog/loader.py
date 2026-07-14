"""从版本化 JSON/CSV 文件构建 SemanticCatalog。"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, StringConstraints, ValidationError

from .catalog import SemanticCatalog
from .errors import CatalogLoadError, CatalogValidationError
from .models import (
    CatalogModel,
    CatalogRankingDirection,
    CatalogRules,
    DerivedDimensionDefinition,
    MetricDefinition,
    OrganizationDefinition,
)


REQUIRED_ALLOWED_OBJECTS = frozenset(
    {"organizations", "metrics", "metric_values", "v_metric_values"}
)
SUPPORTED_DIALECT = "sqlite"
SUPPORTED_ALIAS_VERSION = "bank_semantic_aliases_v1"

NonEmptyText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]


class _CatalogFile(CatalogModel):
    version: NonEmptyText
    dialect: NonEmptyText
    query_database: NonEmptyText
    allowed_objects: tuple[NonEmptyText, ...] = Field(min_length=1)
    evaluation_only_files: tuple[NonEmptyText, ...] = ()
    relationships: tuple[NonEmptyText, ...] = Field(min_length=1)
    rules: CatalogRules
    metrics: tuple[MetricDefinition, ...] = Field(min_length=1)
    derived_dimensions: tuple[DerivedDimensionDefinition, ...] = Field(
        min_length=1
    )


class _AliasFile(CatalogModel):
    version: NonEmptyText
    metrics: dict[str, tuple[NonEmptyText, ...]] = Field(default_factory=dict)
    organizations: dict[str, tuple[NonEmptyText, ...]] = Field(
        default_factory=dict
    )
    dimensions: dict[str, tuple[NonEmptyText, ...]] = Field(
        default_factory=dict
    )


class SemanticCatalogLoader:
    """负责文件 I/O、格式校验和跨文件一致性校验。"""

    def load(
        self,
        catalog_path: Path | str,
        *,
        organizations_path: Path | str | None = None,
        aliases_path: Path | str | None = None,
    ) -> SemanticCatalog:
        catalog_file_path = Path(catalog_path)
        organization_file_path = (
            Path(organizations_path)
            if organizations_path is not None
            else catalog_file_path.with_name("organizations.csv")
        )

        raw_catalog = self._read_json(catalog_file_path, required=True)
        try:
            catalog_file = _CatalogFile.model_validate(raw_catalog)
        except ValidationError as error:
            raise CatalogValidationError(
                "semantic catalog JSON does not match the required schema"
            ) from error

        if aliases_path is None:
            default_aliases = catalog_file_path.with_name(
                "semantic_aliases.json"
            )
            alias_file_path = default_aliases if default_aliases.is_file() else None
        else:
            alias_file_path = Path(aliases_path)

        aliases = self._load_aliases(alias_file_path)
        organizations = self._load_organizations(
            organization_file_path,
            aliases.organizations,
        )
        try:
            metrics = self._merge_metric_aliases(
                catalog_file.metrics,
                aliases.metrics,
            )
            dimensions = self._merge_dimension_aliases(
                catalog_file.derived_dimensions,
                aliases.dimensions,
            )
        except ValidationError as error:
            raise CatalogValidationError(
                "semantic aliases produce invalid catalog definitions"
            ) from error

        self._validate_catalog_rules(catalog_file, metrics)
        self._validate_alias_targets(
            aliases,
            metrics=metrics,
            organizations=organizations,
            dimensions=dimensions,
        )

        return SemanticCatalog(
            version=catalog_file.version,
            dialect=catalog_file.dialect,
            query_database=catalog_file.query_database,
            allowed_objects=catalog_file.allowed_objects,
            evaluation_only_files=catalog_file.evaluation_only_files,
            relationships=catalog_file.relationships,
            rules=catalog_file.rules,
            metrics=metrics,
            organizations=organizations,
            dimensions=dimensions,
        )

    @staticmethod
    def _read_json(path: Path, *, required: bool) -> Any:
        if not path.is_file():
            if required:
                raise CatalogLoadError(f"catalog file does not exist: {path}")
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise CatalogLoadError(f"catalog file cannot be read: {path}") from error

    def _load_aliases(self, path: Path | None) -> _AliasFile:
        if path is None:
            return _AliasFile(version=SUPPORTED_ALIAS_VERSION)

        raw_aliases = self._read_json(path, required=True)
        try:
            aliases = _AliasFile.model_validate(raw_aliases)
        except ValidationError as error:
            raise CatalogValidationError(
                "semantic aliases JSON does not match the required schema"
            ) from error
        if aliases.version != SUPPORTED_ALIAS_VERSION:
            raise CatalogValidationError(
                f"unsupported semantic alias version: {aliases.version}"
            )
        return aliases

    @staticmethod
    def _load_organizations(
        path: Path,
        alias_map: dict[str, tuple[str, ...]],
    ) -> tuple[OrganizationDefinition, ...]:
        if not path.is_file():
            raise CatalogLoadError(
                f"organization catalog does not exist: {path}"
            )
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                expected_columns = {
                    "organization_code",
                    "organization_name",
                }
                if set(reader.fieldnames or ()) != expected_columns:
                    raise CatalogValidationError(
                        "organizations CSV has unexpected columns"
                    )
                definitions = tuple(
                    OrganizationDefinition(
                        organization_code=row["organization_code"],
                        organization_name=row["organization_name"],
                        aliases=alias_map.get(row["organization_code"], ()),
                    )
                    for row in reader
                )
        except (CatalogValidationError, ValidationError) as error:
            if isinstance(error, CatalogValidationError):
                raise
            raise CatalogValidationError(
                "organizations CSV contains invalid definitions"
            ) from error
        except (OSError, UnicodeError, csv.Error) as error:
            raise CatalogLoadError(
                f"organizations CSV cannot be read: {path}"
            ) from error

        if not definitions:
            raise CatalogValidationError("organizations CSV must not be empty")
        return definitions

    @staticmethod
    def _merge_metric_aliases(
        definitions: tuple[MetricDefinition, ...],
        alias_map: dict[str, tuple[str, ...]],
    ) -> tuple[MetricDefinition, ...]:
        return tuple(
            MetricDefinition(
                **definition.model_dump(exclude={"aliases"}),
                aliases=alias_map.get(definition.metric_code, ()),
            )
            for definition in definitions
        )

    @staticmethod
    def _merge_dimension_aliases(
        definitions: tuple[DerivedDimensionDefinition, ...],
        alias_map: dict[str, tuple[str, ...]],
    ) -> tuple[DerivedDimensionDefinition, ...]:
        return tuple(
            DerivedDimensionDefinition(
                **definition.model_dump(exclude={"aliases"}),
                aliases=alias_map.get(definition.dimension_name, ()),
            )
            for definition in definitions
        )

    @staticmethod
    def _validate_catalog_rules(
        catalog_file: _CatalogFile,
        metrics: tuple[MetricDefinition, ...],
    ) -> None:
        if catalog_file.dialect != SUPPORTED_DIALECT:
            raise CatalogValidationError(
                f"unsupported SQL dialect: {catalog_file.dialect}"
            )

        allowed = set(catalog_file.allowed_objects)
        missing_objects = REQUIRED_ALLOWED_OBJECTS - allowed
        if missing_objects:
            raise CatalogValidationError(
                "semantic catalog is missing required allowed objects: "
                + ", ".join(sorted(missing_objects))
            )

        metrics_by_code = {metric.metric_code: metric for metric in metrics}
        known_codes = set(metrics_by_code)
        lower_is_better = set(
            catalog_file.rules.lower_is_better_metrics
        )
        growth_unsupported = set(
            catalog_file.rules.growth_rate_not_supported_for
        )
        unknown_rule_codes = (lower_is_better | growth_unsupported) - known_codes
        if unknown_rule_codes:
            raise CatalogValidationError(
                "catalog rules reference unknown metrics: "
                + ", ".join(sorted(unknown_rule_codes))
            )

        asc_metrics = {
            metric.metric_code
            for metric in metrics
            if metric.ranking_direction is CatalogRankingDirection.ASC
        }
        if asc_metrics != lower_is_better:
            raise CatalogValidationError(
                "lower_is_better_metrics disagrees with metric ranking directions"
            )

        unsupported_by_metric = {
            metric.metric_code
            for metric in metrics
            if not metric.supports_growth_rate
        }
        if unsupported_by_metric != growth_unsupported:
            raise CatalogValidationError(
                "growth rate rules disagree with metric definitions"
            )

    @staticmethod
    def _validate_alias_targets(
        aliases: _AliasFile,
        *,
        metrics: tuple[MetricDefinition, ...],
        organizations: tuple[OrganizationDefinition, ...],
        dimensions: tuple[DerivedDimensionDefinition, ...],
    ) -> None:
        expected_and_actual = (
            (
                "metric",
                set(aliases.metrics),
                {item.metric_code for item in metrics},
            ),
            (
                "organization",
                set(aliases.organizations),
                {item.organization_code for item in organizations},
            ),
            (
                "dimension",
                set(aliases.dimensions),
                {item.dimension_name for item in dimensions},
            ),
        )
        for label, configured, known in expected_and_actual:
            unknown = configured - known
            if unknown:
                raise CatalogValidationError(
                    f"aliases reference unknown {label}s: "
                    + ", ".join(sorted(unknown))
                )
