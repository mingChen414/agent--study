"""真实银行语义目录的加载、索引、解析和故障拒绝测试。"""

import json
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.nl2sql import RankingDirection, ResolutionType
from backend.nl2sql.semantic_catalog import (
    CatalogEntityNotFound,
    CatalogLoadError,
    CatalogRankingDirection,
    CatalogValidationError,
    SemanticCatalogLoader,
    SemanticResolver,
    normalize_semantic_text,
)


PROJECT_ROOT = Path(__file__).parents[2]
DATASET_DIR = PROJECT_ROOT / "data" / "bank_nl2sql"
CATALOG_PATH = DATASET_DIR / "semantic_catalog.json"
ORGANIZATIONS_PATH = DATASET_DIR / "organizations.csv"
ALIASES_PATH = DATASET_DIR / "semantic_aliases.json"


@pytest.fixture(scope="module")
def catalog():
    return SemanticCatalogLoader().load(CATALOG_PATH)


@pytest.fixture(scope="module")
def resolver(catalog):
    return SemanticResolver(catalog)


def write_aliases(path: Path, **overrides) -> Path:
    payload = {
        "version": "bank_semantic_aliases_v1",
        "metrics": {},
        "organizations": {},
        "dimensions": {},
    }
    payload.update(overrides)
    path.write_text(
        json.dumps(payload, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def test_real_catalog_loads_all_versioned_business_definitions(catalog) -> None:
    assert catalog.version == "bank_metrics_v1"
    assert catalog.dialect == "sqlite"
    assert catalog.query_database == "sql_agent_dev.db"
    assert len(catalog.metrics) == 21
    assert len(catalog.organizations) == 13
    assert len(catalog.dimensions) == 10
    assert "questions.csv" in catalog.evaluation_only_files
    assert set(catalog.allowed_objects) == {
        "organizations",
        "metrics",
        "metric_values",
        "v_metric_values",
    }


def test_catalog_definitions_and_snapshot_are_immutable(catalog) -> None:
    assert isinstance(catalog.metrics, tuple)
    assert isinstance(catalog.organizations, tuple)

    with pytest.raises(FrozenInstanceError):
        catalog.version = "tampered"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        catalog.metrics[0].unit = "元"  # type: ignore[misc]


def test_metric_business_rules_come_from_catalog(catalog) -> None:
    deposit = catalog.require_metric("ZB001")
    bad_loan_ratio = catalog.require_metric("ZB013")

    assert deposit.unit == "亿元"
    assert catalog.supports_growth_rate("ZB001") is True
    assert catalog.supports_growth_rate("ZB013") is False
    assert bad_loan_ratio.is_ratio is True


@pytest.mark.parametrize(
    ("metric_code", "requested", "expected"),
    [
        ("ZB001", RankingDirection.BEST, CatalogRankingDirection.DESC),
        ("ZB013", RankingDirection.BEST, CatalogRankingDirection.ASC),
        ("ZB013", RankingDirection.WORST, CatalogRankingDirection.DESC),
        ("ZB013", RankingDirection.HIGHEST, CatalogRankingDirection.DESC),
        ("ZB001", RankingDirection.LOWEST, CatalogRankingDirection.ASC),
    ],
)
def test_ranking_goal_is_resolved_using_metric_semantics(
    catalog,
    metric_code: str,
    requested: RankingDirection,
    expected: CatalogRankingDirection,
) -> None:
    assert catalog.ranking_order(metric_code, requested) is expected


def test_require_unknown_code_raises_stable_catalog_error(catalog) -> None:
    assert catalog.get_metric("ZB999") is None
    with pytest.raises(CatalogEntityNotFound, match="unknown metric code"):
        catalog.require_metric("ZB999")


def test_text_normalization_is_conservative_and_deterministic() -> None:
    assert normalize_semantic_text(" Ａ市农商行？ ") == "a市农商行"
    assert normalize_semantic_text("不 良 贷 款 率") == "不良贷款率"
    # 不删除业务词，避免把不同指标错误合并。
    assert normalize_semantic_text("个人贷款余额") != normalize_semantic_text(
        "对公贷款余额"
    )


def test_resolver_prefers_canonical_metric_name(resolver) -> None:
    result = resolver.resolve_metric("不良贷款率")

    assert result.resolution is ResolutionType.EXACT
    assert result.metric_code == "ZB013"
    assert result.metric_name == "不良贷款率"


def test_resolver_uses_controlled_metric_alias(resolver) -> None:
    result = resolver.resolve_metric("不良率")

    assert result.resolution is ResolutionType.SYNONYM
    assert result.metric_code == "ZB013"


def test_test_set_short_deposit_term_uses_total_deposit_metric(resolver) -> None:
    result = resolver.resolve_metric("存款")

    assert result.resolution is ResolutionType.SYNONYM
    assert result.metric_code == "ZB001"


def test_resolver_returns_unique_containment_candidate_as_fuzzy(resolver) -> None:
    result = resolver.resolve_metric("请查询网点数量指标")

    assert result.resolution is ResolutionType.FUZZY
    assert result.metric_code == "ZB019"


def test_resolver_preserves_ambiguous_metric_candidates(resolver) -> None:
    result = resolver.resolve_metric("贷款")

    assert result.resolution is ResolutionType.AMBIGUOUS
    assert result.metric_code is None
    assert {"ZB002", "ZB005", "ZB006"}.issubset(set(result.candidates))


def test_resolver_does_not_invent_unknown_metric(resolver) -> None:
    result = resolver.resolve_metric("火星风险指数")

    assert result.resolution is ResolutionType.UNRESOLVED
    assert result.metric_code is None
    assert result.candidates == ()


def test_organization_canonical_alias_and_ambiguity_paths(resolver) -> None:
    exact = resolver.resolve_organization("江苏省A市农商行")
    alias = resolver.resolve_organization("Ａ市农商行？")
    ambiguous = resolver.resolve_organization("农商行")

    assert exact.resolution is ResolutionType.EXACT
    assert exact.organization_code == "ORG001"
    assert alias.resolution is ResolutionType.SYNONYM
    assert alias.organization_code == "ORG001"
    assert ambiguous.resolution is ResolutionType.AMBIGUOUS
    # 返回候选有出口上限，不让异常输入制造无限响应。
    assert len(ambiguous.candidates) == 10


def test_dimension_resolution_supports_canonical_and_aliases(resolver) -> None:
    exact = resolver.resolve_dimension("增幅")
    alias = resolver.resolve_dimension("同比增量")

    assert exact.resolution is ResolutionType.EXACT
    assert exact.dimension_name == "增幅"
    assert alias.resolution is ResolutionType.SYNONYM
    assert alias.dimension_name == "较同期"


@pytest.mark.parametrize("value", ["", "   ", "？？？"])
def test_resolver_rejects_empty_normalized_mentions(resolver, value: str) -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        resolver.resolve_metric(value)


def test_loader_rejects_missing_or_malformed_catalog(tmp_path: Path) -> None:
    loader = SemanticCatalogLoader()

    with pytest.raises(CatalogLoadError, match="does not exist"):
        loader.load(tmp_path / "missing.json")

    invalid_json = tmp_path / "semantic_catalog.json"
    invalid_json.write_text("{not-json", encoding="utf-8")
    with pytest.raises(CatalogLoadError, match="cannot be read"):
        loader.load(invalid_json)


def test_loader_rejects_unknown_alias_targets(tmp_path: Path) -> None:
    aliases = write_aliases(
        tmp_path / "aliases.json",
        metrics={"ZB999": ["不存在的指标"]},
    )

    with pytest.raises(CatalogValidationError, match="unknown metrics"):
        SemanticCatalogLoader().load(
            CATALOG_PATH,
            organizations_path=ORGANIZATIONS_PATH,
            aliases_path=aliases,
        )


def test_loader_rejects_alias_conflicting_with_another_canonical_name(
    tmp_path: Path,
) -> None:
    aliases = write_aliases(
        tmp_path / "aliases.json",
        metrics={"ZB001": ["不良贷款率"]},
    )

    with pytest.raises(CatalogValidationError, match="canonical name"):
        SemanticCatalogLoader().load(
            CATALOG_PATH,
            organizations_path=ORGANIZATIONS_PATH,
            aliases_path=aliases,
        )


def test_loader_rejects_unsupported_alias_version(tmp_path: Path) -> None:
    aliases = write_aliases(tmp_path / "aliases.json")
    payload = json.loads(aliases.read_text(encoding="utf-8"))
    payload["version"] = "future-v99"
    aliases.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(CatalogValidationError, match="unsupported"):
        SemanticCatalogLoader().load(
            CATALOG_PATH,
            organizations_path=ORGANIZATIONS_PATH,
            aliases_path=aliases,
        )


def test_loader_rejects_catalog_rule_disagreement(tmp_path: Path) -> None:
    payload = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    payload["rules"]["lower_is_better_metrics"] = []
    catalog_path = tmp_path / "semantic_catalog.json"
    catalog_path.write_text(
        json.dumps(payload, ensure_ascii=False),
        encoding="utf-8",
    )

    with pytest.raises(CatalogValidationError, match="ranking directions"):
        SemanticCatalogLoader().load(
            catalog_path,
            organizations_path=ORGANIZATIONS_PATH,
            aliases_path=ALIASES_PATH,
        )


def test_loader_rejects_missing_required_database_object(tmp_path: Path) -> None:
    payload = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    payload["allowed_objects"].remove("v_metric_values")
    catalog_path = tmp_path / "semantic_catalog.json"
    catalog_path.write_text(
        json.dumps(payload, ensure_ascii=False),
        encoding="utf-8",
    )

    with pytest.raises(CatalogValidationError, match="allowed objects"):
        SemanticCatalogLoader().load(
            catalog_path,
            organizations_path=ORGANIZATIONS_PATH,
            aliases_path=ALIASES_PATH,
        )


def test_loader_rejects_duplicate_organization_codes(tmp_path: Path) -> None:
    organizations = tmp_path / "organizations.csv"
    aliases = write_aliases(tmp_path / "aliases.json")
    organizations.write_text(
        "organization_code,organization_name\n"
        "ORG001,江苏省A市农商行\n"
        "ORG001,江苏省B市农商行\n",
        encoding="utf-8",
    )

    with pytest.raises(CatalogValidationError, match="duplicate organization code"):
        SemanticCatalogLoader().load(
            CATALOG_PATH,
            organizations_path=organizations,
            # 显式使用空别名文件，确保本测试只验证机构编码重复，
            # 不受真实数据目录中的机构别名影响。
            aliases_path=aliases,
        )
