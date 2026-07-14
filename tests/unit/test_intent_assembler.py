"""ParsedIntentDraft 到 QueryIntent 的确定性装配测试。"""

from datetime import date

from backend.dependencies import get_intent_enhancer
from backend.nl2sql import (
    AnalysisType,
    IntentField,
    IntentType,
    OrganizationScope,
    RankingDirection,
    ResolutionType,
    TimeMode,
)
from backend.nl2sql.intent_enhancer import EnhancementContext
from backend.nl2sql.intent_parser import (
    IntentAssembler,
    ParsedAnalysis,
    ParsedIntentDraft,
)
from backend.security import Principal, Role


AS_OF_DATE = date(2026, 7, 14)


def ranking_draft() -> ParsedIntentDraft:
    return ParsedIntentDraft(
        source_question="查询全省今年不良率最好的三家银行",
        intent_type=IntentType.DATA_QUERY,
        metric_mentions=("不良率",),
        organization_scope=OrganizationScope.ALL,
        time_expression="今年",
        analysis=ParsedAnalysis(
            analysis_type=AnalysisType.RANKING,
            ranking_direction=RankingDirection.BEST,
            top_n=3,
        ),
    )


def test_assembler_converts_mentions_without_inventing_standard_codes() -> None:
    result = IntentAssembler().assemble(
        ranking_draft(),
        as_of_date=AS_OF_DATE,
    )

    intent = result.intent
    assert intent.metrics[0].raw_text == "不良率"
    assert intent.metrics[0].metric_code is None
    assert intent.metrics[0].resolution is ResolutionType.UNRESOLVED
    assert intent.organization_scope is OrganizationScope.ALL
    assert intent.organizations == ()
    assert intent.time is not None
    assert intent.time.raw_text == "今年"
    assert intent.time.resolution is ResolutionType.UNRESOLVED
    assert intent.analysis is not None
    assert intent.analysis.analysis_type is AnalysisType.RANKING
    assert intent.analysis.top_n == 3
    assert result.pending_analysis is None
    assert set(intent.clarification.unresolved_fields) == {
        IntentField.METRIC,
        IntentField.TIME,
    }


def test_partial_analysis_is_preserved_in_assembly_result() -> None:
    draft = ParsedIntentDraft(
        source_question="查全省前三家",
        intent_type=IntentType.DATA_QUERY,
        organization_scope=OrganizationScope.ALL,
        analysis=ParsedAnalysis(top_n=3),
    )

    result = IntentAssembler().assemble(draft, as_of_date=AS_OF_DATE)

    assert result.intent.analysis is None
    assert result.pending_analysis is not None
    assert result.pending_analysis.top_n == 3
    assert IntentField.ANALYSIS in result.intent.clarification.missing_fields
    assert "分析线索" in result.intent.clarification.question


def test_missing_explicit_fields_are_declared_for_clarification() -> None:
    draft = ParsedIntentDraft(
        source_question="帮我查一下",
        intent_type=IntentType.DATA_QUERY,
    )

    result = IntentAssembler().assemble(draft, as_of_date=AS_OF_DATE)

    assert set(result.intent.clarification.missing_fields) == {
        IntentField.METRIC,
        IntentField.ORGANIZATION,
        IntentField.TIME,
        IntentField.ANALYSIS,
    }


def test_unsupported_draft_remains_a_terminal_intent() -> None:
    draft = ParsedIntentDraft(
        source_question="删除所有数据",
        intent_type=IntentType.UNSUPPORTED,
        unsupported_reason="系统只支持只读查询",
    )

    result = IntentAssembler().assemble(draft, as_of_date=AS_OF_DATE)

    assert result.intent.intent_type is IntentType.UNSUPPORTED
    assert result.intent.unsupported_reason == "系统只支持只读查询"
    assert result.intent.metrics == ()
    assert result.pending_analysis is None


def test_draft_to_enhanced_intent_runs_end_to_end_without_llm() -> None:
    assembled = IntentAssembler().assemble(
        ranking_draft(),
        as_of_date=AS_OF_DATE,
    )
    principal = Principal(
        user_id=1001,
        username="teacher",
        role=Role.ANALYST,
        organization_id="ORG001",
    )

    enhanced = get_intent_enhancer().enhance(
        assembled.intent,
        EnhancementContext(
            principal=principal,
            as_of_date=AS_OF_DATE,
            request_id="assembler-e2e",
        ),
    )

    assert enhanced.is_ready is True
    assert enhanced.enhanced_intent.metrics[0].metric_code == "ZB013"
    assert enhanced.enhanced_intent.time is not None
    assert enhanced.enhanced_intent.time.mode is TimeMode.RANGE
    assert enhanced.enhanced_intent.time.start_date == date(2026, 1, 1)
    assert enhanced.enhanced_intent.time.end_date == AS_OF_DATE
    assert enhanced.enhanced_intent.analysis is not None
    assert enhanced.enhanced_intent.analysis.top_n == 3
