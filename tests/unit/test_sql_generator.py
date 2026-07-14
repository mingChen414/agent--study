"""QueryPlan 到参数化 SQLite SQL 的模板与真实执行测试。"""

from datetime import date
from decimal import Decimal
from pathlib import Path
import sqlite3

import pytest

from backend.nl2sql import (
    AggregationFunction,
    AnalysisSpec,
    AnalysisType,
    ComparisonType,
    FilterOperator,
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
from backend.nl2sql.query_planner import QueryPlanner
from backend.nl2sql.semantic_catalog import SemanticCatalogLoader
from backend.nl2sql.sql_generator import GeneratedQuery, SqlGenerator
from backend.security import SqlPolicy
from backend.services import ExecutorConfig, ReadOnlySqlExecutor


PROJECT_ROOT = Path(__file__).parents[2]
CATALOG_PATH = (
    PROJECT_ROOT / "data" / "bank_nl2sql" / "semantic_catalog.json"
)
AS_OF_DATE = date(2026, 7, 14)


@pytest.fixture(scope="module")
def planner() -> QueryPlanner:
    return QueryPlanner(SemanticCatalogLoader().load(CATALOG_PATH))


@pytest.fixture(scope="module")
def generator() -> SqlGenerator:
    return SqlGenerator()


@pytest.fixture()
def query_executor(tmp_path: Path) -> ReadOnlySqlExecutor:
    database_path = tmp_path / "generator_test.db"
    connection = sqlite3.connect(database_path)
    connection.executescript(
        """
        CREATE TABLE organizations (
            organization_code TEXT PRIMARY KEY,
            organization_name TEXT NOT NULL
        );
        CREATE TABLE metrics (
            metric_code TEXT PRIMARY KEY,
            metric_name TEXT NOT NULL,
            metric_definition TEXT NOT NULL,
            unit TEXT NOT NULL,
            is_ratio INTEGER NOT NULL,
            ranking_direction TEXT NOT NULL,
            supports_growth_rate INTEGER NOT NULL
        );
        CREATE TABLE metric_values (
            data_date TEXT NOT NULL,
            metric_code TEXT NOT NULL,
            organization_code TEXT NOT NULL,
            metric_value REAL NOT NULL,
            PRIMARY KEY (data_date, metric_code, organization_code)
        );
        CREATE VIEW v_metric_values AS
        SELECT
            mv.data_date,
            o.organization_code,
            o.organization_name,
            m.metric_code,
            m.metric_name,
            m.metric_definition,
            m.unit,
            m.is_ratio,
            m.ranking_direction,
            m.supports_growth_rate,
            mv.metric_value
        FROM metric_values AS mv
        JOIN organizations AS o
            ON o.organization_code = mv.organization_code
        JOIN metrics AS m
            ON m.metric_code = mv.metric_code;
        """
    )
    connection.executemany(
        "INSERT INTO organizations VALUES (?, ?)",
        (
            ("ORG001", "江苏省A市农商行"),
            ("ORG002", "江苏省B市农商行"),
            ("ORG003", "江苏省C市农商行"),
        ),
    )
    connection.executemany(
        "INSERT INTO metrics VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            ("ZB001", "各项存款余额", "存款", "亿元", 0, "desc", 1),
            ("ZB013", "不良贷款率", "不良率", "%", 1, "asc", 0),
        ),
    )
    rows = (
        ("2025-04-30", "ZB001", "ORG001", 100.0),
        ("2025-04-30", "ZB001", "ORG002", 90.0),
        ("2025-04-30", "ZB001", "ORG003", 70.0),
        ("2026-03-30", "ZB001", "ORG001", 110.0),
        ("2026-04-01", "ZB001", "ORG001", 115.0),
        ("2026-04-30", "ZB001", "ORG001", 120.0),
        ("2026-04-30", "ZB001", "ORG002", 100.0),
        ("2026-04-30", "ZB001", "ORG003", 80.0),
        ("2026-04-30", "ZB013", "ORG001", 1.5),
        ("2026-04-30", "ZB013", "ORG002", 2.5),
        ("2026-04-30", "ZB013", "ORG003", 0.8),
    )
    connection.executemany(
        "INSERT INTO metric_values VALUES (?, ?, ?, ?)",
        rows,
    )
    connection.commit()
    connection.close()
    return ReadOnlySqlExecutor(ExecutorConfig(database_path=database_path))


def metric(code: str = "ZB001", name: str = "各项存款余额") -> MetricRef:
    return MetricRef(
        raw_text=name,
        metric_code=code,
        metric_name=name,
        resolution=ResolutionType.EXACT,
    )


def organization() -> OrganizationRef:
    return OrganizationRef(
        raw_text="江苏省A市农商行",
        organization_code="ORG001",
        organization_name="江苏省A市农商行",
        resolution=ResolutionType.EXACT,
    )


def latest_time() -> TimeSpec:
    return TimeSpec(
        raw_text="最新",
        resolution=ResolutionType.NORMALIZED,
        mode=TimeMode.LATEST,
        granularity=TimeGranularity.DAY,
        as_of_date=AS_OF_DATE,
    )


def april_range() -> TimeSpec:
    return TimeSpec(
        raw_text="2026年4月",
        resolution=ResolutionType.NORMALIZED,
        mode=TimeMode.RANGE,
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 30),
        granularity=TimeGranularity.MONTH,
        as_of_date=AS_OF_DATE,
    )


def intent(
    *,
    metrics: tuple[MetricRef, ...] | None = None,
    organization_scope: OrganizationScope = OrganizationScope.EXPLICIT,
    organizations: tuple[OrganizationRef, ...] | None = None,
    time: TimeSpec | None = None,
    analysis: AnalysisSpec | None = None,
    filters: tuple[NumericFilter, ...] = (),
) -> QueryIntent:
    return QueryIntent(
        source_question="SQL生成测试",
        intent_type=IntentType.DATA_QUERY,
        metrics=metrics if metrics is not None else (metric(),),
        organization_scope=organization_scope,
        organizations=(
            organizations if organizations is not None else (organization(),)
        ),
        time=time if time is not None else latest_time(),
        analysis=(
            analysis
            if analysis is not None
            else AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE)
        ),
        filters=filters,
    )


def execute_intent(
    value: QueryIntent,
    *,
    planner: QueryPlanner,
    generator: SqlGenerator,
    executor: ReadOnlySqlExecutor,
):
    plan = planner.plan(value)
    generated = generator.generate(plan)
    validated = SqlPolicy().validate(generated.sql, generated.params)
    return generated, executor.execute(validated, generated.params)


def test_values_are_parameters_but_bounded_limit_is_literal(
    planner: QueryPlanner,
    generator: SqlGenerator,
) -> None:
    generated = generator.generate(planner.plan(intent()))

    assert isinstance(generated, GeneratedQuery)
    assert "ZB001" not in generated.sql
    assert "ORG001" not in generated.sql
    assert generated.params == ("ZB001", "ORG001")
    assert generated.sql.count("?") == len(generated.params)
    assert "LIMIT 200" in generated.sql
    validated = SqlPolicy().validate(generated.sql, generated.params)
    assert validated.parameter_count == 2


def test_point_and_trend_templates_execute_on_sqlite(
    planner: QueryPlanner,
    generator: SqlGenerator,
    query_executor: ReadOnlySqlExecutor,
) -> None:
    _, point = execute_intent(
        intent(),
        planner=planner,
        generator=generator,
        executor=query_executor,
    )
    assert point.row_count == 1
    assert point.rows[0]["metric_value"] == 120.0

    _, trend = execute_intent(
        intent(
            time=april_range(),
            analysis=AnalysisSpec(analysis_type=AnalysisType.TREND),
        ),
        planner=planner,
        generator=generator,
        executor=query_executor,
    )
    assert trend.row_count == 2
    assert tuple(row["data_date"] for row in trend.rows) == (
        "2026-04-01",
        "2026-04-30",
    )


def test_ranking_template_uses_catalog_direction_and_returns_rank(
    planner: QueryPlanner,
    generator: SqlGenerator,
    query_executor: ReadOnlySqlExecutor,
) -> None:
    generated, result = execute_intent(
        intent(
            metrics=(metric("ZB013", "不良贷款率"),),
            organization_scope=OrganizationScope.ALL,
            organizations=(),
            analysis=AnalysisSpec(
                analysis_type=AnalysisType.RANKING,
                ranking_direction=RankingDirection.BEST,
                top_n=3,
            ),
        ),
        planner=planner,
        generator=generator,
        executor=query_executor,
    )

    assert "RANK()" in generated.sql
    assert result.row_count == 3
    assert result.rows[0]["organization_code"] == "ORG003"
    assert result.rows[0]["rank"] == 1
    assert result.rows[2]["organization_code"] == "ORG002"


@pytest.mark.parametrize(
    ("analysis_type", "expected_field", "expected_value"),
    [
        (AnalysisType.CHANGE_AMOUNT, "change_amount", 20.0),
        (AnalysisType.GROWTH_RATE, "growth_rate", 20.0),
    ],
)
def test_comparison_templates_join_controlled_baseline_date(
    planner: QueryPlanner,
    generator: SqlGenerator,
    query_executor: ReadOnlySqlExecutor,
    analysis_type: AnalysisType,
    expected_field: str,
    expected_value: float,
) -> None:
    generated, result = execute_intent(
        intent(
            analysis=AnalysisSpec(
                analysis_type=analysis_type,
                comparison_type=ComparisonType.YEAR_OVER_YEAR,
            )
        ),
        planner=planner,
        generator=generator,
        executor=query_executor,
    )

    assert "LEFT JOIN v_metric_values" in generated.sql
    assert result.row_count == 1
    assert result.rows[0]["current_value"] == 120.0
    assert result.rows[0]["baseline_value"] == 100.0
    assert result.rows[0][expected_field] == pytest.approx(expected_value)


def test_aggregation_template_executes_over_selected_organization_set(
    planner: QueryPlanner,
    generator: SqlGenerator,
    query_executor: ReadOnlySqlExecutor,
) -> None:
    generated, result = execute_intent(
        intent(
            organization_scope=OrganizationScope.ALL,
            organizations=(),
            analysis=AnalysisSpec(
                analysis_type=AnalysisType.AGGREGATION,
                aggregation=AggregationFunction.AVG,
            ),
        ),
        planner=planner,
        generator=generator,
        executor=query_executor,
    )

    assert "AVG(c.metric_value)" in generated.sql
    assert result.row_count == 1
    assert result.rows[0]["aggregate_value"] == pytest.approx(100.0)


def test_numeric_filter_is_parameterized_after_scope_parameters(
    planner: QueryPlanner,
    generator: SqlGenerator,
    query_executor: ReadOnlySqlExecutor,
) -> None:
    generated, result = execute_intent(
        intent(
            organization_scope=OrganizationScope.ALL,
            organizations=(),
            filters=(
                NumericFilter(
                    metric_code="ZB001",
                    operator=FilterOperator.GT,
                    value=Decimal("110"),
                    unit="亿元",
                ),
            ),
        ),
        planner=planner,
        generator=generator,
        executor=query_executor,
    )

    assert generated.params == ("ZB001", 110.0)
    assert "metric_value > ?" in generated.sql
    assert result.row_count == 1
    assert result.rows[0]["organization_code"] == "ORG001"


def test_generator_rejects_non_plan_input(generator: SqlGenerator) -> None:
    with pytest.raises(TypeError, match="QueryPlan"):
        generator.generate("SELECT * FROM metrics")  # type: ignore[arg-type]


def test_dependency_factory_reuses_sql_generator() -> None:
    from backend.dependencies import get_sql_generator

    get_sql_generator.cache_clear()
    assert get_sql_generator() is get_sql_generator()
