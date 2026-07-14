"""银行 SQL Loop API 与真实规划、权限网关和开发数据库集成测试。"""

from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.sql_agent import router
from backend.auth import require_principal
from backend.dependencies import get_sql_loop_service
from backend.nl2sql.intent_enhancer import TimeExpressionResolver
from backend.nl2sql.loop import (
    BANK_LOOP_ANALYZER_PROMPT_VERSION,
    BankLoopAnalysisResult,
    BankLoopDraft,
    BankLoopTaskPlanner,
    LoopPlanValidator,
    LoopPlanningContext,
    LoopPolicy,
    LoopStepExecutor,
    SqlAgentLoop,
    SqlLoopService,
    SqlQueryStepRunner,
)
from backend.nl2sql.query_planner import QueryPlanner
from backend.nl2sql.semantic_catalog import (
    SemanticCatalogLoader,
    SemanticResolver,
)
from backend.nl2sql.sql_generator import SqlGenerator
from backend.security import (
    AuditService,
    PermissionGateway,
    Principal,
    Role,
    RolePolicy,
    SQLiteAuditWriter,
    SqlPolicy,
)
from backend.services import ExecutorConfig, ReadOnlySqlExecutor


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DATASET_DIR = REPOSITORY_ROOT / "data" / "bank_nl2sql"
DATABASE_PATH = REPOSITORY_ROOT / "backend" / "data" / "sql_agent_dev.db"
PRINCIPAL = Principal(1001, "loop-api-user", Role.ANALYST, "ORG001")


class FixedClock:
    def today(self) -> date:
        return date(2026, 7, 14)


class StaticAnalyzer:
    def __init__(self, draft: BankLoopDraft) -> None:
        self._draft = draft

    def analyze(self, question: str) -> BankLoopAnalysisResult:
        return BankLoopAnalysisResult(
            draft=self._draft.model_copy(update={"source_question": question}),
            model_name="qwen-plus-test-double",
            prompt_version=BANK_LOOP_ANALYZER_PROMPT_VERSION,
            model_calls=1,
            schema_repairs=0,
        )


def build_service(tmp_path: Path, draft: BankLoopDraft) -> SqlLoopService:
    catalog = SemanticCatalogLoader().load(
        DATASET_DIR / "semantic_catalog.json"
    )
    gateway = PermissionGateway(
        role_policy=RolePolicy(),
        sql_policy=SqlPolicy(),
        audit_service=AuditService(
            SQLiteAuditWriter(tmp_path / "loop_audit.db")
        ),
        executor=ReadOnlySqlExecutor(
            ExecutorConfig(database_path=DATABASE_PATH)
        ),
    )
    policy = LoopPolicy()
    engine = SqlAgentLoop(
        validator=LoopPlanValidator(
            policy=policy,
            active_catalog_version=catalog.version,
        ),
        step_executor=LoopStepExecutor(
            query_runner=SqlQueryStepRunner(
                planner=QueryPlanner(catalog),
                sql_generator=SqlGenerator(),
                permission_gateway=gateway,
            )
        ),
        policy=policy,
        trace_id_factory=lambda: "loop-api-trace",
    )
    planner = BankLoopTaskPlanner(
        analyzer=StaticAnalyzer(draft),
        catalog=catalog,
        resolver=SemanticResolver(catalog),
        time_resolver=TimeExpressionResolver(),
        clock=FixedClock(),
    )
    return SqlLoopService(
        task_planner=planner,
        engine=engine,
        planning_context=LoopPlanningContext(
            catalog_version=catalog.version,
            policy=policy,
        ),
    )


def make_client(tmp_path: Path, draft: BankLoopDraft) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_principal] = lambda: PRINCIPAL
    app.dependency_overrides[get_sql_loop_service] = lambda: build_service(
        tmp_path,
        draft,
    )
    return TestClient(app)


@pytest.mark.parametrize(
    ("question", "draft", "expected_fragments", "sql_attempts"),
    [
        (
            "江苏省A市农商行2026年1月底，中间业务收入占营业收入比重？",
            BankLoopDraft(
                source_question="placeholder",
                pattern="metric_ratio",
                metric_mentions=("中间业务收入", "营业收入"),
                organization_mentions=("江苏省A市农商行",),
                time_expression="2026年1月底",
            ),
            ("ratio=63.56%",),
            2,
        ),
        (
            "2026年3月底，江苏省D市农商行和江苏省K市农商行谁家净利润更多？多多少？",
            BankLoopDraft(
                source_question="placeholder",
                pattern="organization_difference",
                metric_mentions=("净利润",),
                organization_mentions=(
                    "江苏省D市农商行",
                    "江苏省K市农商行",
                ),
                time_expression="2026年3月底",
            ),
            (
                "first_bank=江苏省D市农商行",
                "first_value=105.88万元",
                "difference=4.39万元",
            ),
            2,
        ),
        (
            "2025年10月底，资本充足率低于全省平均水平的有几家？",
            BankLoopDraft(
                source_question="placeholder",
                pattern="province_average_count",
                metric_mentions=("资本充足率",),
                organization_mentions=(),
                time_expression="2025年10月底",
                province_comparison="below",
            ),
            ("count=6家",),
            1,
        ),
    ],
)
def test_loop_api_executes_reviewed_patterns_against_real_database(
    tmp_path: Path,
    question: str,
    draft: BankLoopDraft,
    expected_fragments: tuple[str, ...],
    sql_attempts: int,
) -> None:
    client = make_client(tmp_path, draft)

    response = client.post(
        "/api/sql-agent/loop/query",
        json={"question": question},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["trace_id"] == "loop-api-trace"
    assert body["sql_attempts"] == sql_attempts
    assert body["model_calls"] == 1
    assert all(fragment in body["answer"] for fragment in expected_fragments)
    assert all(step["status"] == "succeeded" for step in body["steps"])
    assert "sql" not in body
    assert "rows" not in body
