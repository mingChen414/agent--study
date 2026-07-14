"""银行 Loop 模型草稿和确定性计划构建测试。"""

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from backend.nl2sql.loop import (
    BANK_LOOP_ANALYZER_PROMPT_VERSION,
    BankLoopAnalysisResult,
    BankLoopDraft,
    BankLoopPattern,
    BankLoopTaskPlanner,
    BusinessOperation,
    ExpectedAnswerType,
    LlmBankLoopAnalyzer,
    LlmBankLoopAnalyzerConfig,
    LoopGoal,
    LoopPlanValidator,
    LoopPlanningContext,
    LoopPolicy,
    ProvinceComparison,
)
from backend.nl2sql.semantic_catalog import (
    SemanticCatalogLoader,
    SemanticResolver,
)


DATASET_DIR = Path(__file__).resolve().parents[2] / "data" / "bank_nl2sql"


class FixedClock:
    def today(self) -> date:
        return date(2026, 7, 14)


class StaticAnalyzer:
    def __init__(self, draft: BankLoopDraft) -> None:
        self.draft = draft

    def analyze(self, question: str) -> BankLoopAnalysisResult:
        return BankLoopAnalysisResult(
            draft=self.draft.model_copy(update={"source_question": question}),
            model_name="qwen-plus",
            prompt_version=BANK_LOOP_ANALYZER_PROMPT_VERSION,
            model_calls=1,
            schema_repairs=0,
        )


def build_planner(draft: BankLoopDraft):
    catalog = SemanticCatalogLoader().load(
        DATASET_DIR / "semantic_catalog.json"
    )
    return (
        BankLoopTaskPlanner(
            analyzer=StaticAnalyzer(draft),
            catalog=catalog,
            resolver=SemanticResolver(catalog),
            clock=FixedClock(),
        ),
        catalog,
    )


def context(catalog_version: str) -> LoopPlanningContext:
    return LoopPlanningContext(
        catalog_version=catalog_version,
        policy=LoopPolicy(),
    )


def goal(question: str) -> LoopGoal:
    return LoopGoal(
        source_question=question,
        expected_answer_type=ExpectedAnswerType.SUMMARY,
    )


def test_bank_loop_draft_enforces_pattern_specific_mentions() -> None:
    with pytest.raises(ValidationError, match="metric mention count"):
        BankLoopDraft(
            source_question="问题",
            pattern=BankLoopPattern.METRIC_RATIO,
            metric_mentions=("中间业务收入",),
            organization_mentions=("A市农商行",),
            time_expression="2026年1月底",
        )


def test_ratio_pattern_builds_two_queries_and_local_ratio() -> None:
    draft = BankLoopDraft(
        source_question="placeholder",
        pattern=BankLoopPattern.METRIC_RATIO,
        metric_mentions=("中间业务收入", "营业收入"),
        organization_mentions=("A市农商行",),
        time_expression="2026年1月底",
    )
    planner, catalog = build_planner(draft)

    result = planner.plan(
        goal=goal("A市农商行中间业务收入占营业收入比重？"),
        context=context(catalog.version),
    )
    validated = LoopPlanValidator(
        active_catalog_version=catalog.version
    ).validate(result.plan)

    assert result.model_calls == 1
    assert validated.execution_order == (
        "query_numerator",
        "query_denominator",
        "calculate_ratio",
        "answer",
    )
    assert tuple(step.operation for step in result.plan.steps) == (
        BusinessOperation.QUERY,
        BusinessOperation.QUERY,
        BusinessOperation.RATIO,
        BusinessOperation.ANSWER,
    )
    assert result.plan.steps[0].query_intent.metrics[0].metric_code == "ZB007"
    assert result.plan.steps[1].query_intent.metrics[0].metric_code == "ZB009"


def test_organization_difference_builds_two_queries_and_typed_difference() -> None:
    draft = BankLoopDraft(
        source_question="placeholder",
        pattern=BankLoopPattern.ORGANIZATION_DIFFERENCE,
        metric_mentions=("净利润",),
        organization_mentions=("D市农商行", "K市农商行"),
        time_expression="2026年3月底",
    )
    planner, catalog = build_planner(draft)

    result = planner.plan(
        goal=goal("D市农商行和K市农商行谁家净利润更多？多多少？"),
        context=context(catalog.version),
    )
    LoopPlanValidator(active_catalog_version=catalog.version).validate(
        result.plan
    )

    assert result.plan.steps[0].query_intent.organizations[0].organization_code == "ORG004"
    assert result.plan.steps[1].query_intent.organizations[0].organization_code == "ORG011"
    assert result.plan.steps[2].operation is BusinessOperation.DIFFERENCE
    assert result.plan.steps[2].output.fields[0].unit == "万元"


def test_province_average_count_builds_one_query_and_complete_population_guard() -> None:
    draft = BankLoopDraft(
        source_question="placeholder",
        pattern=BankLoopPattern.PROVINCE_AVERAGE_COUNT,
        metric_mentions=("资本充足率",),
        organization_mentions=(),
        time_expression="2025年10月底",
        province_comparison=ProvinceComparison.BELOW,
    )
    planner, catalog = build_planner(draft)

    result = planner.plan(
        goal=goal("资本充足率低于全省平均水平的有几家？"),
        context=context(catalog.version),
    )
    validated = LoopPlanValidator(
        active_catalog_version=catalog.version
    ).validate(result.plan)

    assert len(validated.execution_order) == 5
    assert result.plan.steps[0].result_guard.expected_row_count == 13
    assert result.plan.steps[0].query_intent.organization_scope.value == "all"
    assert result.plan.steps[2].filter_operator.value == "lt"


class FakeCompletions:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            choices=(
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=json.dumps(self.payload, ensure_ascii=False)
                    )
                ),
            )
        )


class FakeClient:
    def __init__(self, completions: FakeCompletions) -> None:
        self.chat = SimpleNamespace(completions=completions)


def test_llm_analyzer_only_extracts_closed_business_draft() -> None:
    completions = FakeCompletions(
        {
            "source_question": "模型改写",
            "pattern": "metric_ratio",
            "metric_mentions": ["中间业务收入", "营业收入"],
            "organization_mentions": ["A市农商行"],
            "time_expression": "2026年1月底",
            "province_comparison": None,
        }
    )
    analyzer = LlmBankLoopAnalyzer(
        client=FakeClient(completions),
        config=LlmBankLoopAnalyzerConfig(model_name="qwen-plus"),
    )

    result = analyzer.analyze("A市农商行中间业务收入占营业收入比重？")

    assert result.draft.source_question == "A市农商行中间业务收入占营业收入比重？"
    assert result.draft.pattern is BankLoopPattern.METRIC_RATIO
    system_prompt = completions.calls[0]["messages"][0]["content"]
    assert "不生成SQL" in system_prompt
    assert "ORG" in system_prompt
    assert completions.calls[0]["response_format"] == {"type": "json_object"}
