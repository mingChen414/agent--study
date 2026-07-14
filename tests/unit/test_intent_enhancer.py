"""IntentEnhancer 的确定性补全、业务校验和追问测试。"""

from datetime import date
from pathlib import Path

import pytest

from backend.nl2sql import (
    AggregationFunction,
    AnalysisSpec,
    AnalysisType,
    ClarificationSpec,
    ComparisonType,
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
from backend.nl2sql.intent_enhancer import (
    AnalysisDefaultRule,
    BusinessIntentValidator,
    ClarificationPlanner,
    EnhancementContext,
    EnhancementPolicy,
    EnhancementSource,
    IntentEnhancer,
    PrincipalContextRule,
    SemanticResolutionRule,
    TimeDefaultRule,
    TimeExpressionResolver,
    TimeExpressionRule,
)
from backend.nl2sql.semantic_catalog import (
    SemanticCatalog,
    SemanticCatalogLoader,
    SemanticResolver,
)
from backend.security import Principal, Role


PROJECT_ROOT = Path(__file__).parents[2]
CATALOG_PATH = (
    PROJECT_ROOT / "data" / "bank_nl2sql" / "semantic_catalog.json"
)
AS_OF_DATE = date(2026, 7, 14)


@pytest.fixture(scope="module")
def catalog() -> SemanticCatalog:
    return SemanticCatalogLoader().load(CATALOG_PATH)


def build_enhancer(
    catalog: SemanticCatalog,
    policy: EnhancementPolicy | None = None,
) -> IntentEnhancer:
    selected_policy = policy or EnhancementPolicy()
    resolver = SemanticResolver(catalog)
    return IntentEnhancer(
        semantic_rule=SemanticResolutionRule(resolver),
        principal_rule=PrincipalContextRule(catalog),
        time_expression_rule=TimeExpressionRule(TimeExpressionResolver()),
        time_rule=TimeDefaultRule(selected_policy),
        analysis_rule=AnalysisDefaultRule(selected_policy),
        validator=BusinessIntentValidator(catalog),
        clarification_planner=ClarificationPlanner(),
    )


def principal(organization_id: str | None = "ORG001") -> Principal:
    return Principal(
        user_id=1001,
        username="teacher",
        role=Role.ANALYST,
        organization_id=organization_id,
    )


def context(organization_id: str | None = "ORG001") -> EnhancementContext:
    return EnhancementContext(
        principal=principal(organization_id),
        as_of_date=AS_OF_DATE,
        request_id="test-request",
    )


def deposit_metric() -> MetricRef:
    return MetricRef(
        raw_text="各项存款余额",
        metric_code="ZB001",
        metric_name="各项存款余额",
        resolution=ResolutionType.EXACT,
    )


def bad_loan_ratio() -> MetricRef:
    return MetricRef(
        raw_text="不良贷款率",
        metric_code="ZB013",
        metric_name="不良贷款率",
        resolution=ResolutionType.EXACT,
    )


def city_a() -> OrganizationRef:
    return OrganizationRef(
        raw_text="江苏省A市农商行",
        organization_code="ORG001",
        organization_name="江苏省A市农商行",
        resolution=ResolutionType.EXACT,
    )


def latest_time() -> TimeSpec:
    return TimeSpec(
        raw_text="最新一期",
        resolution=ResolutionType.NORMALIZED,
        mode=TimeMode.LATEST,
        granularity=TimeGranularity.DAY,
        as_of_date=AS_OF_DATE,
    )


def ready_intent(
    *,
    metrics: tuple[MetricRef, ...] | None = None,
    organization_scope: OrganizationScope = OrganizationScope.EXPLICIT,
    organizations: tuple[OrganizationRef, ...] | None = None,
    time: TimeSpec | None = None,
    analysis: AnalysisSpec | None = None,
) -> QueryIntent:
    return QueryIntent(
        source_question="测试银行指标查询",
        intent_type=IntentType.DATA_QUERY,
        metrics=metrics if metrics is not None else (deposit_metric(),),
        organization_scope=organization_scope,
        organizations=organizations if organizations is not None else (city_a(),),
        time=time if time is not None else latest_time(),
        analysis=(
            analysis
            if analysis is not None
            else AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE)
        ),
    )


def test_resolves_entities_and_applies_safe_defaults(
    catalog: SemanticCatalog,
) -> None:
    intent = QueryIntent(
        source_question="查A市农商行不良率",
        intent_type=IntentType.DATA_QUERY,
        metrics=(
            MetricRef(
                raw_text="不良率",
                resolution=ResolutionType.UNRESOLVED,
            ),
        ),
        organizations=(
            OrganizationRef(
                raw_text="A市农商行",
                resolution=ResolutionType.UNRESOLVED,
            ),
        ),
        clarification=ClarificationSpec(
            required=True,
            missing_fields=(IntentField.TIME, IntentField.ANALYSIS),
            unresolved_fields=(
                IntentField.METRIC,
                IntentField.ORGANIZATION,
            ),
            question="请补全查询条件。",
        ),
    )

    result = build_enhancer(catalog).enhance(intent, context())

    assert result.is_ready is True
    assert result.enhanced_intent.metrics[0].metric_code == "ZB013"
    assert (
        result.enhanced_intent.organizations[0].organization_code == "ORG001"
    )
    assert result.enhanced_intent.time is not None
    assert result.enhanced_intent.time.mode is TimeMode.LATEST
    assert result.enhanced_intent.time.as_of_date == AS_OF_DATE
    assert result.enhanced_intent.analysis is not None
    assert (
        result.enhanced_intent.analysis.analysis_type
        is AnalysisType.POINT_VALUE
    )
    assert result.enhanced_intent.clarification.required is False
    assert {
        decision.source for decision in result.decisions
    } >= {
        EnhancementSource.SEMANTIC_CATALOG,
        EnhancementSource.BUSINESS_DEFAULT,
    }

    # 原对象没有被增强器原地修改。
    assert intent.metrics[0].resolution is ResolutionType.UNRESOLVED
    assert intent.time is None


def test_current_scope_is_resolved_only_from_principal(
    catalog: SemanticCatalog,
) -> None:
    intent = ready_intent(
        organization_scope=OrganizationScope.CURRENT,
        organizations=(),
    )

    result = build_enhancer(catalog).enhance(intent, context("ORG001"))

    assert result.is_ready is True
    assert (
        result.enhanced_intent.organization_scope
        is OrganizationScope.EXPLICIT
    )
    assert (
        result.enhanced_intent.organizations[0].organization_code == "ORG001"
    )
    principal_decision = next(
        item
        for item in result.decisions
        if item.source is EnhancementSource.PRINCIPAL_CONTEXT
    )
    assert principal_decision.enhanced_value == "ORG001"


@pytest.mark.parametrize("organization_id", [None, "ORG999"])
def test_missing_or_unknown_principal_organization_requires_clarification(
    catalog: SemanticCatalog,
    organization_id: str | None,
) -> None:
    intent = ready_intent(
        organization_scope=OrganizationScope.CURRENT,
        organizations=(),
    )

    result = build_enhancer(catalog).enhance(
        intent,
        context(organization_id),
    )

    assert result.is_ready is False
    assert result.enhanced_intent.organization_scope is OrganizationScope.EXPLICIT
    assert result.enhanced_intent.organizations == ()
    assert result.enhanced_intent.clarification.missing_fields == (
        IntentField.ORGANIZATION,
    )


def test_explicit_current_term_is_also_resolved_from_principal(
    catalog: SemanticCatalog,
) -> None:
    intent = QueryIntent(
        source_question="查询我行存款",
        intent_type=IntentType.DATA_QUERY,
        metrics=(deposit_metric(),),
        organizations=(
            OrganizationRef(
                raw_text="我行",
                resolution=ResolutionType.UNRESOLVED,
            ),
        ),
        time=latest_time(),
        analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
        clarification=ClarificationSpec(
            required=True,
            unresolved_fields=(IntentField.ORGANIZATION,),
            question="请确认机构。",
        ),
    )

    result = build_enhancer(catalog).enhance(intent, context("ORG001"))

    assert result.is_ready is True
    assert (
        result.enhanced_intent.organizations[0].organization_code == "ORG001"
    )


def test_ambiguous_metric_keeps_candidates_and_asks_user(
    catalog: SemanticCatalog,
) -> None:
    intent = QueryIntent(
        source_question="查询A市农商行贷款",
        intent_type=IntentType.DATA_QUERY,
        metrics=(
            MetricRef(raw_text="贷款", resolution=ResolutionType.UNRESOLVED),
        ),
        organizations=(city_a(),),
        time=latest_time(),
        analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
        clarification=ClarificationSpec(
            required=True,
            unresolved_fields=(IntentField.METRIC,),
            question="请确认指标。",
        ),
    )

    result = build_enhancer(catalog).enhance(intent, context())

    metric = result.enhanced_intent.metrics[0]
    assert result.is_ready is False
    assert metric.resolution is ResolutionType.AMBIGUOUS
    assert {"ZB002", "ZB005", "ZB006"}.issubset(metric.candidates)
    assert result.enhanced_intent.clarification.ambiguous_fields == (
        IntentField.METRIC,
    )
    assert "各项贷款余额" in result.enhanced_intent.clarification.question


def test_unresolved_and_ambiguous_mentions_use_one_field_level_status(
    catalog: SemanticCatalog,
) -> None:
    intent = QueryIntent(
        source_question="查询贷款和火星风险指标",
        intent_type=IntentType.DATA_QUERY,
        metrics=(
            MetricRef(raw_text="贷款", resolution=ResolutionType.UNRESOLVED),
            MetricRef(
                raw_text="火星风险指标",
                resolution=ResolutionType.UNRESOLVED,
            ),
        ),
        organizations=(city_a(),),
        time=latest_time(),
        analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
        clarification=ClarificationSpec(
            required=True,
            unresolved_fields=(IntentField.METRIC,),
            question="请确认指标。",
        ),
    )

    result = build_enhancer(catalog).enhance(intent, context())

    resolutions = {item.resolution for item in result.enhanced_intent.metrics}
    assert ResolutionType.AMBIGUOUS in resolutions
    assert ResolutionType.UNRESOLVED in resolutions
    # ClarificationSpec 以字段为粒度，只保留严重程度更高的 UNRESOLVED。
    assert result.enhanced_intent.clarification.unresolved_fields == (
        IntentField.METRIC,
    )


def test_defaults_can_be_disabled_to_force_clarification(
    catalog: SemanticCatalog,
) -> None:
    policy = EnhancementPolicy(
        default_to_latest_time=False,
        default_to_point_analysis=False,
    )
    intent = QueryIntent(
        source_question="查询A市农商行存款",
        intent_type=IntentType.DATA_QUERY,
        metrics=(deposit_metric(),),
        organizations=(city_a(),),
        clarification=ClarificationSpec(
            required=True,
            missing_fields=(IntentField.TIME, IntentField.ANALYSIS),
            question="请补充时间和分析方式。",
        ),
    )

    result = build_enhancer(catalog, policy).enhance(intent, context())

    assert result.is_ready is False
    assert result.enhanced_intent.time is None
    assert result.enhanced_intent.analysis is None
    assert set(result.enhanced_intent.clarification.missing_fields) == {
        IntentField.TIME,
        IntentField.ANALYSIS,
    }


def test_ranking_gets_bounded_default_without_losing_best_semantics(
    catalog: SemanticCatalog,
) -> None:
    intent = ready_intent(
        metrics=(bad_loan_ratio(),),
        organization_scope=OrganizationScope.ALL,
        organizations=(),
        analysis=AnalysisSpec(
            analysis_type=AnalysisType.RANKING,
            ranking_direction=RankingDirection.BEST,
        ),
    )

    result = build_enhancer(catalog).enhance(intent, context())

    assert result.is_ready is True
    assert result.enhanced_intent.analysis is not None
    assert result.enhanced_intent.analysis.top_n == 10
    assert (
        result.enhanced_intent.analysis.ranking_direction
        is RankingDirection.BEST
    )


def test_growth_rate_rejected_when_catalog_does_not_support_it(
    catalog: SemanticCatalog,
) -> None:
    intent = ready_intent(
        metrics=(bad_loan_ratio(),),
        analysis=AnalysisSpec(
            analysis_type=AnalysisType.GROWTH_RATE,
            comparison_type=ComparisonType.YEAR_OVER_YEAR,
        ),
    )

    result = build_enhancer(catalog).enhance(intent, context())

    assert result.is_ready is False
    assert result.issues[0].code == "growth_rate_not_supported"
    assert result.enhanced_intent.clarification.unresolved_fields == (
        IntentField.ANALYSIS,
    )


def test_ratio_metric_cannot_be_summed_directly(
    catalog: SemanticCatalog,
) -> None:
    intent = ready_intent(
        metrics=(bad_loan_ratio(),),
        analysis=AnalysisSpec(
            analysis_type=AnalysisType.AGGREGATION,
            aggregation=AggregationFunction.SUM,
        ),
    )

    result = build_enhancer(catalog).enhance(intent, context())

    assert result.is_ready is False
    assert result.issues[0].code == "ratio_sum_not_supported"
    assert "不能直接求和" in result.issues[0].message


def test_two_aliases_resolving_to_same_metric_are_deduplicated(
    catalog: SemanticCatalog,
) -> None:
    intent = QueryIntent(
        source_question="查询存款余额和存款总额",
        intent_type=IntentType.DATA_QUERY,
        metrics=(
            MetricRef(
                raw_text="存款余额",
                resolution=ResolutionType.UNRESOLVED,
            ),
            MetricRef(
                raw_text="存款总额",
                resolution=ResolutionType.UNRESOLVED,
            ),
        ),
        organizations=(city_a(),),
        time=latest_time(),
        analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
        clarification=ClarificationSpec(
            required=True,
            unresolved_fields=(IntentField.METRIC,),
            question="请确认指标。",
        ),
    )

    result = build_enhancer(catalog).enhance(intent, context())

    assert result.is_ready is True
    assert len(result.enhanced_intent.metrics) == 1
    assert result.enhanced_intent.metrics[0].metric_code == "ZB001"
    assert any(
        decision.rule_id == "deduplicate-resolved-metric"
        for decision in result.decisions
    )


def test_unknown_filter_metric_is_not_sent_to_query_planner(
    catalog: SemanticCatalog,
) -> None:
    payload = ready_intent().model_dump(mode="python")
    payload["filters"] = (
        NumericFilter(
            metric_code="ZB999",
            operator="gt",
            value="1",
        ),
    )
    intent = QueryIntent.model_validate(payload)

    result = build_enhancer(catalog).enhance(intent, context())

    assert result.is_ready is False
    assert result.issues[0].code == "filter_metric_unknown"
    assert result.enhanced_intent.clarification.unresolved_fields == (
        IntentField.FILTER,
    )


def test_unsupported_intent_is_a_terminal_state(
    catalog: SemanticCatalog,
) -> None:
    intent = QueryIntent(
        source_question="删除全部数据",
        intent_type=IntentType.UNSUPPORTED,
        unsupported_reason="SQL Agent 只支持只读数据查询",
    )

    result = build_enhancer(catalog).enhance(intent, context())

    assert result.enhanced_intent is intent
    assert result.decisions == ()
    assert result.issues == ()
    assert result.is_ready is False


def test_trend_with_latest_time_requires_a_range(
    catalog: SemanticCatalog,
) -> None:
    intent = ready_intent(
        analysis=AnalysisSpec(analysis_type=AnalysisType.TREND)
    )

    result = build_enhancer(catalog).enhance(intent, context())

    assert result.is_ready is False
    assert any(issue.code == "trend_requires_time_range" for issue in result.issues)
    assert IntentField.TIME in result.enhanced_intent.clarification.unresolved_fields


def test_single_organization_ranking_requires_a_wider_scope(
    catalog: SemanticCatalog,
) -> None:
    intent = ready_intent(
        analysis=AnalysisSpec(
            analysis_type=AnalysisType.RANKING,
            ranking_direction=RankingDirection.BEST,
            top_n=3,
        )
    )

    result = build_enhancer(catalog).enhance(intent, context())

    assert result.is_ready is False
    assert any(
        issue.code == "ranking_requires_multiple_organizations"
        for issue in result.issues
    )
    assert (
        IntentField.ORGANIZATION
        in result.enhanced_intent.clarification.unresolved_fields
    )


def test_generic_comparison_requires_a_specific_target(
    catalog: SemanticCatalog,
) -> None:
    intent = ready_intent(
        analysis=AnalysisSpec(analysis_type=AnalysisType.COMPARISON)
    )

    result = build_enhancer(catalog).enhance(intent, context())

    assert result.is_ready is False
    assert any(
        issue.code == "generic_comparison_not_supported"
        for issue in result.issues
    )


def test_cross_metric_filter_is_stopped_before_query_planning(
    catalog: SemanticCatalog,
) -> None:
    payload = ready_intent().model_dump(mode="python")
    payload["filters"] = (
        NumericFilter(
            metric_code="ZB013",
            operator="gt",
            value="2",
            unit="%",
        ),
    )
    intent = QueryIntent.model_validate(payload)

    result = build_enhancer(catalog).enhance(intent, context())

    assert result.is_ready is False
    assert any(
        issue.code == "cross_metric_filter_not_supported"
        for issue in result.issues
    )
    assert IntentField.FILTER in result.enhanced_intent.clarification.unresolved_fields


def test_dependency_factory_caches_catalog_resolver_and_enhancer() -> None:
    from backend.dependencies import (
        get_intent_enhancer,
        get_semantic_catalog,
        get_semantic_resolver,
    )

    get_intent_enhancer.cache_clear()
    get_semantic_resolver.cache_clear()
    get_semantic_catalog.cache_clear()

    assert get_semantic_catalog() is get_semantic_catalog()
    assert get_semantic_resolver() is get_semantic_resolver()
    assert get_intent_enhancer() is get_intent_enhancer()
