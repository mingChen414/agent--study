"""NL2SQL 结构化意图模型的状态约束测试。"""

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.nl2sql import (
    AggregationFunction,
    AnalysisSpec,
    AnalysisType,
    ClarificationSpec,
    ComparisonType,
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


AS_OF_DATE = date(2026, 7, 14)


def deposit_metric() -> MetricRef:
    return MetricRef(
        raw_text="各项存款余额",
        metric_code="ZB001",
        metric_name="各项存款余额",
        resolution=ResolutionType.EXACT,
    )


def city_a_organization() -> OrganizationRef:
    return OrganizationRef(
        raw_text="A市农商行",
        organization_code="ORG001",
        organization_name="江苏省A市农商行",
        resolution=ResolutionType.SYNONYM,
    )


def point_time() -> TimeSpec:
    return TimeSpec(
        raw_text="2025年6月15日",
        resolution=ResolutionType.NORMALIZED,
        mode=TimeMode.POINT,
        start_date=date(2025, 6, 15),
        end_date=date(2025, 6, 15),
        granularity=TimeGranularity.DAY,
        as_of_date=AS_OF_DATE,
    )


def complete_intent() -> QueryIntent:
    return QueryIntent(
        source_question=(
            "江苏省A市农商行在2025年6月15日的各项存款余额是多少？"
        ),
        intent_type=IntentType.DATA_QUERY,
        metrics=(deposit_metric(),),
        organizations=(city_a_organization(),),
        time=point_time(),
        analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
    )


def test_complete_point_query_is_ready_and_serializable() -> None:
    intent = complete_intent()

    assert intent.is_ready is True
    assert intent.schema_version == "query-intent/v1"
    assert intent.metrics[0].metric_code == "ZB001"
    assert intent.organizations[0].organization_code == "ORG001"

    payload = intent.model_dump(mode="json")
    assert payload["time"]["start_date"] == "2025-06-15"
    assert payload["analysis"]["analysis_type"] == "point_value"


def test_models_are_immutable_after_creation() -> None:
    intent = complete_intent()

    with pytest.raises(ValidationError):
        intent.source_question = "篡改后的问题"  # type: ignore[misc]

    # 使用 tuple，避免 frozen 模型内部仍藏着可原地 append 的 list。
    assert isinstance(intent.metrics, tuple)
    assert isinstance(intent.organizations, tuple)


@pytest.mark.parametrize("forged_field", ["role", "sql", "database_path"])
def test_query_intent_rejects_security_and_execution_fields(
    forged_field: str,
) -> None:
    payload = complete_intent().model_dump(mode="python")
    payload[forged_field] = "admin"

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        QueryIntent.model_validate(payload)


def test_metric_code_must_match_current_catalog_format() -> None:
    with pytest.raises(ValidationError):
        MetricRef(
            raw_text="存款",
            metric_code="DROP_TABLE",
            metric_name="各项存款余额",
            resolution=ResolutionType.EXACT,
        )


def test_resolved_metric_requires_code_and_canonical_name() -> None:
    with pytest.raises(ValidationError, match="resolved metric requires"):
        MetricRef(
            raw_text="存款总额",
            resolution=ResolutionType.SYNONYM,
        )


def test_ambiguous_metric_keeps_candidates_without_guessing() -> None:
    metric = MetricRef(
        raw_text="贷款",
        resolution=ResolutionType.AMBIGUOUS,
        candidates=("ZB002", "ZB005", "ZB006"),
    )

    assert metric.metric_code is None
    assert metric.candidates == ("ZB002", "ZB005", "ZB006")


def test_ambiguous_metric_requires_at_least_two_candidates() -> None:
    with pytest.raises(ValidationError, match="at least two candidates"):
        MetricRef(
            raw_text="贷款",
            resolution=ResolutionType.AMBIGUOUS,
            candidates=("ZB002",),
        )


def test_unresolved_entity_cannot_claim_a_canonical_code() -> None:
    with pytest.raises(ValidationError, match="unresolved organization"):
        OrganizationRef(
            raw_text="火星银行",
            organization_code="ORG001",
            organization_name="江苏省A市农商行",
            resolution=ResolutionType.UNRESOLVED,
        )


def test_point_and_range_time_have_different_invariants() -> None:
    with pytest.raises(ValidationError, match="equal start_date"):
        TimeSpec(
            raw_text="2025年全年",
            resolution=ResolutionType.NORMALIZED,
            mode=TimeMode.POINT,
            start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31),
            granularity=TimeGranularity.YEAR,
            as_of_date=AS_OF_DATE,
        )

    valid_range = TimeSpec(
        raw_text="2025年全年",
        resolution=ResolutionType.NORMALIZED,
        mode=TimeMode.RANGE,
        start_date=date(2025, 1, 1),
        end_date=date(2025, 12, 31),
        granularity=TimeGranularity.YEAR,
        as_of_date=AS_OF_DATE,
    )
    assert valid_range.start_date < valid_range.end_date


def test_latest_time_has_no_fake_fixed_date() -> None:
    latest = TimeSpec(
        raw_text="最新",
        resolution=ResolutionType.NORMALIZED,
        mode=TimeMode.LATEST,
        granularity=TimeGranularity.DAY,
        as_of_date=AS_OF_DATE,
    )
    assert latest.start_date is None

    with pytest.raises(ValidationError, match="must not contain fixed dates"):
        TimeSpec(
            raw_text="最新",
            resolution=ResolutionType.NORMALIZED,
            mode=TimeMode.LATEST,
            start_date=date(2026, 4, 30),
            end_date=date(2026, 4, 30),
            granularity=TimeGranularity.DAY,
            as_of_date=AS_OF_DATE,
        )


def test_ambiguous_time_cannot_carry_normalized_values() -> None:
    with pytest.raises(ValidationError, match="must not contain normalized"):
        TimeSpec(
            raw_text="最近一段时间",
            resolution=ResolutionType.AMBIGUOUS,
            mode=TimeMode.RANGE,
            start_date=date(2026, 1, 1),
            end_date=date(2026, 4, 30),
            granularity=TimeGranularity.MONTH,
            as_of_date=AS_OF_DATE,
        )


def test_ranking_requires_semantic_direction_and_bounded_top_n() -> None:
    with pytest.raises(ValidationError, match="requires ranking_direction"):
        AnalysisSpec(analysis_type=AnalysisType.RANKING, top_n=5)

    ranking = AnalysisSpec(
        analysis_type=AnalysisType.RANKING,
        ranking_direction=RankingDirection.HIGHEST,
        top_n=5,
    )
    assert ranking.top_n == 5

    with pytest.raises(ValidationError):
        AnalysisSpec(
            analysis_type=AnalysisType.RANKING,
            ranking_direction=RankingDirection.HIGHEST,
            top_n=51,
        )


def test_best_ranking_is_not_prematurely_converted_to_highest() -> None:
    ranking = AnalysisSpec(
        analysis_type=AnalysisType.RANKING,
        ranking_direction=RankingDirection.BEST,
        top_n=3,
    )

    # 后续语义目录会根据具体指标决定 BEST 是 ASC 还是 DESC。
    assert ranking.ranking_direction is RankingDirection.BEST


def test_growth_rate_requires_a_comparison_period() -> None:
    with pytest.raises(ValidationError, match="requires comparison_type"):
        AnalysisSpec(analysis_type=AnalysisType.GROWTH_RATE)

    growth = AnalysisSpec(
        analysis_type=AnalysisType.GROWTH_RATE,
        comparison_type=ComparisonType.YEAR_OVER_YEAR,
    )
    assert growth.comparison_type is ComparisonType.YEAR_OVER_YEAR


def test_aggregation_function_only_belongs_to_aggregation_analysis() -> None:
    aggregation = AnalysisSpec(
        analysis_type=AnalysisType.AGGREGATION,
        aggregation=AggregationFunction.AVG,
    )
    assert aggregation.aggregation is AggregationFunction.AVG

    with pytest.raises(ValidationError, match="aggregation function"):
        AnalysisSpec(
            analysis_type=AnalysisType.POINT_VALUE,
            aggregation=AggregationFunction.AVG,
        )


def test_numeric_filter_uses_typed_operator_and_finite_decimal() -> None:
    condition = NumericFilter(
        metric_code="ZB013",
        operator=FilterOperator.GT,
        value=Decimal("2.0"),
        unit="%",
    )
    assert condition.value == Decimal("2.0")

    with pytest.raises(ValidationError, match="finite"):
        NumericFilter(
            metric_code="ZB013",
            operator=FilterOperator.GT,
            value=Decimal("NaN"),
        )


def test_required_clarification_identifies_fields_and_question() -> None:
    clarification = ClarificationSpec(
        required=True,
        missing_fields=(IntentField.ORGANIZATION, IntentField.TIME),
        question="你想查询哪家机构、哪个日期的数据？",
    )
    assert clarification.required is True

    with pytest.raises(ValidationError, match="identify at least one field"):
        ClarificationSpec(required=True, question="请补充信息")


def test_non_required_clarification_cannot_hide_pending_fields() -> None:
    with pytest.raises(ValidationError, match="non-required clarification"):
        ClarificationSpec(
            required=False,
            missing_fields=(IntentField.TIME,),
        )


def test_one_field_cannot_be_both_missing_and_ambiguous() -> None:
    with pytest.raises(ValidationError, match="exactly one problem type"):
        ClarificationSpec(
            required=True,
            missing_fields=(IntentField.METRIC,),
            ambiguous_fields=(IntentField.METRIC,),
            question="请明确要查询的指标",
        )


def test_incomplete_data_query_is_a_valid_clarification_state() -> None:
    intent = QueryIntent(
        source_question="帮我查一下存款余额",
        intent_type=IntentType.DATA_QUERY,
        metrics=(deposit_metric(),),
        clarification=ClarificationSpec(
            required=True,
            missing_fields=(
                IntentField.ORGANIZATION,
                IntentField.TIME,
                IntentField.ANALYSIS,
            ),
            question="你想查询哪家机构、哪个日期的存款余额？",
        ),
    )

    assert intent.is_ready is False
    assert intent.analysis is None


def test_missing_query_data_must_not_silently_look_ready() -> None:
    with pytest.raises(
        ValidationError,
        match="missing query data must be declared",
    ):
        QueryIntent(
            source_question="帮我查一下存款余额",
            intent_type=IntentType.DATA_QUERY,
            metrics=(deposit_metric(),),
        )


def test_all_organization_scope_is_not_mistaken_for_missing_organization() -> None:
    intent = QueryIntent(
        source_question="最新日期各项存款余额最高的5家银行",
        intent_type=IntentType.DATA_QUERY,
        metrics=(deposit_metric(),),
        organization_scope=OrganizationScope.ALL,
        time=TimeSpec(
            raw_text="最新日期",
            resolution=ResolutionType.NORMALIZED,
            mode=TimeMode.LATEST,
            granularity=TimeGranularity.DAY,
            as_of_date=AS_OF_DATE,
        ),
        analysis=AnalysisSpec(
            analysis_type=AnalysisType.RANKING,
            ranking_direction=RankingDirection.HIGHEST,
            top_n=5,
        ),
    )

    assert intent.is_ready is True
    assert intent.organizations == ()


def test_all_scope_rejects_explicit_organizations() -> None:
    with pytest.raises(ValidationError, match="non-explicit"):
        QueryIntent(
            source_question="所有银行和A市农商行的存款余额",
            intent_type=IntentType.DATA_QUERY,
            metrics=(deposit_metric(),),
            organization_scope=OrganizationScope.ALL,
            organizations=(city_a_organization(),),
            time=point_time(),
            analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
        )


def test_current_scope_defers_organization_to_trusted_principal() -> None:
    intent = QueryIntent(
        source_question="查询我行最新的各项存款余额",
        intent_type=IntentType.DATA_QUERY,
        metrics=(deposit_metric(),),
        organization_scope=OrganizationScope.CURRENT,
        time=TimeSpec(
            raw_text="最新",
            resolution=ResolutionType.NORMALIZED,
            mode=TimeMode.LATEST,
            granularity=TimeGranularity.DAY,
            as_of_date=AS_OF_DATE,
        ),
        analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
    )

    assert intent.is_ready is True
    assert intent.organizations == ()


def test_ambiguous_entity_must_be_connected_to_clarification() -> None:
    ambiguous_metric = MetricRef(
        raw_text="贷款",
        resolution=ResolutionType.AMBIGUOUS,
        candidates=("ZB002", "ZB005"),
    )

    with pytest.raises(ValidationError, match="ambiguous metric"):
        QueryIntent(
            source_question="A市农商行的贷款是多少",
            intent_type=IntentType.DATA_QUERY,
            metrics=(ambiguous_metric,),
            organizations=(city_a_organization(),),
            time=point_time(),
            analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
        )

    intent = QueryIntent(
        source_question="A市农商行的贷款是多少",
        intent_type=IntentType.DATA_QUERY,
        metrics=(ambiguous_metric,),
        organizations=(city_a_organization(),),
        time=point_time(),
        analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
        clarification=ClarificationSpec(
            required=True,
            ambiguous_fields=(IntentField.METRIC,),
            question="你说的贷款是各项贷款、对公贷款还是个人贷款？",
        ),
    )
    assert intent.is_ready is False


def test_duplicate_resolved_codes_are_rejected() -> None:
    with pytest.raises(ValidationError, match="resolved metric codes"):
        QueryIntent(
            source_question="重复查询存款余额",
            intent_type=IntentType.DATA_QUERY,
            metrics=(deposit_metric(), deposit_metric()),
            organizations=(city_a_organization(),),
            time=point_time(),
            analysis=AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE),
        )


def test_unsupported_write_request_has_no_executable_payload() -> None:
    unsupported = QueryIntent(
        source_question="删除A市农商行的全部数据",
        intent_type=IntentType.UNSUPPORTED,
        unsupported_reason="write operation is outside the read-only question scope",
    )
    assert unsupported.is_ready is False

    with pytest.raises(ValidationError, match="must not carry"):
        QueryIntent(
            source_question="删除A市农商行的全部数据",
            intent_type=IntentType.UNSUPPORTED,
            metrics=(deposit_metric(),),
            unsupported_reason="write operation is unsupported",
        )


def test_json_schema_forbids_unknown_root_properties() -> None:
    schema = QueryIntent.model_json_schema()
    assert schema["additionalProperties"] is False
    assert schema["properties"]["schema_version"]["const"] == (
        "query-intent/v1"
    )
