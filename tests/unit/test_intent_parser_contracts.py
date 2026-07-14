"""IntentParser 输入输出契约的结构和安全边界测试。"""

import pytest
from pydantic import ValidationError

from backend.nl2sql import (
    AnalysisType,
    IntentType,
    OrganizationScope,
    RankingDirection,
)
from backend.nl2sql.intent_parser import (
    ParseResult,
    ParsedAnalysis,
    ParsedIntentDraft,
)


def ranking_analysis() -> ParsedAnalysis:
    return ParsedAnalysis(
        analysis_type=AnalysisType.RANKING,
        ranking_direction=RankingDirection.BEST,
        top_n=3,
    )


def ranking_draft() -> ParsedIntentDraft:
    return ParsedIntentDraft(
        source_question="查询全省今年不良率最好的三家银行",
        intent_type=IntentType.DATA_QUERY,
        metric_mentions=("不良率",),
        organization_scope=OrganizationScope.ALL,
        time_expression="今年",
        analysis=ranking_analysis(),
    )


def test_complete_draft_keeps_only_user_language_evidence() -> None:
    draft = ranking_draft()

    assert draft.schema_version == "parsed-intent/v1"
    assert draft.metric_mentions == ("不良率",)
    assert draft.organization_mentions == ()
    assert draft.analysis is not None
    assert draft.analysis.ranking_direction is RankingDirection.BEST
    assert draft.analysis.top_n == 3

    payload = draft.model_dump(mode="json")
    assert payload["organization_scope"] == "all"
    assert payload["analysis"]["analysis_type"] == "ranking"
    assert "metric_code" not in payload
    assert "sql" not in payload


def test_partial_analysis_signal_is_allowed_without_guessing_type() -> None:
    analysis = ParsedAnalysis(top_n=3)

    assert analysis.analysis_type is None
    assert analysis.top_n == 3


def test_empty_or_contradictory_analysis_is_rejected() -> None:
    with pytest.raises(ValidationError, match="at least one signal"):
        ParsedAnalysis()

    with pytest.raises(ValidationError, match="conflict"):
        ParsedAnalysis(
            analysis_type=AnalysisType.POINT_VALUE,
            ranking_direction=RankingDirection.BEST,
        )


def test_draft_and_nested_analysis_are_immutable() -> None:
    draft = ranking_draft()

    with pytest.raises(ValidationError):
        draft.source_question = "篡改问题"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        draft.analysis.top_n = 50  # type: ignore[union-attr,misc]

    assert isinstance(draft.metric_mentions, tuple)
    assert isinstance(draft.organization_mentions, tuple)


@pytest.mark.parametrize(
    "forged_field",
    ["sql", "role", "database_path", "metric_code", "organization_code"],
)
def test_draft_rejects_security_and_standard_code_fields(
    forged_field: str,
) -> None:
    payload = ranking_draft().model_dump(mode="python")
    payload[forged_field] = "forged"

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ParsedIntentDraft.model_validate(payload)


@pytest.mark.parametrize(
    "scope",
    [OrganizationScope.CURRENT, OrganizationScope.ALL],
)
def test_non_explicit_scope_cannot_also_claim_organization_mentions(
    scope: OrganizationScope,
) -> None:
    with pytest.raises(ValidationError, match="must not contain mentions"):
        ParsedIntentDraft(
            source_question="查询我行和A市农商行",
            intent_type=IntentType.DATA_QUERY,
            organization_scope=scope,
            organization_mentions=("A市农商行",),
        )


def test_duplicate_mentions_are_rejected_after_whitespace_normalization() -> None:
    with pytest.raises(ValidationError, match="duplicate mentions"):
        ParsedIntentDraft(
            source_question="重复指标",
            intent_type=IntentType.DATA_QUERY,
            metric_mentions=("贷款余额", " 贷款余额 "),
        )


def test_unsupported_draft_requires_reason_and_has_no_query_payload() -> None:
    unsupported = ParsedIntentDraft(
        source_question="删除全部数据",
        intent_type=IntentType.UNSUPPORTED,
        unsupported_reason="系统只支持只读问数",
    )
    assert unsupported.metric_mentions == ()

    with pytest.raises(ValidationError, match="requires unsupported_reason"):
        ParsedIntentDraft(
            source_question="删除全部数据",
            intent_type=IntentType.UNSUPPORTED,
        )

    with pytest.raises(ValidationError, match="must not contain query"):
        ParsedIntentDraft(
            source_question="删除不良率数据",
            intent_type=IntentType.UNSUPPORTED,
            metric_mentions=("不良率",),
            unsupported_reason="包含写操作",
        )


def test_data_query_cannot_carry_unsupported_reason() -> None:
    with pytest.raises(ValidationError, match="must not contain"):
        ParsedIntentDraft(
            source_question="查询不良率",
            intent_type=IntentType.DATA_QUERY,
            metric_mentions=("不良率",),
            unsupported_reason="错误状态",
        )


def test_top_n_is_bounded_for_resource_safety() -> None:
    with pytest.raises(ValidationError):
        ParsedAnalysis(top_n=0)
    with pytest.raises(ValidationError):
        ParsedAnalysis(top_n=51)


def test_parse_result_records_model_and_prompt_versions() -> None:
    result = ParseResult(
        draft=ranking_draft(),
        model_name="qwen-plus",
        prompt_version="intent-parser/v1",
    )

    assert result.schema_version == "intent-parse-result/v1"
    assert result.model_name == "qwen-plus"
    assert result.prompt_version == "intent-parser/v1"
    assert result.draft.metric_mentions == ("不良率",)

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ParseResult(
            draft=ranking_draft(),
            model_name="qwen-plus",
            prompt_version="intent-parser/v1",
            raw_response="do not persist raw model output",
        )


def test_json_schema_is_closed_for_structured_model_output() -> None:
    schema = ParsedIntentDraft.model_json_schema()

    assert schema["additionalProperties"] is False
    properties = schema["properties"]
    assert "metric_mentions" in properties
    assert "organization_mentions" in properties
    assert "sql" not in properties
    assert "role" not in properties
    assert "database_path" not in properties
