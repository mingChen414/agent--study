"""FastAPI 与 Agent 工具共享的服务端依赖组装。"""

from functools import lru_cache

from openai import OpenAI

from backend.config import (
    QWEN_API_KEY,
    QWEN_BASE_URL,
    QWEN_MODEL,
    PERMISSION_AUDIT_DB_PATH,
    SEMANTIC_CATALOG_PATH,
    SQL_AGENT_DB_PATH,
)
from backend.nl2sql.intent_parser import (
    IntentAssembler,
    IntentParseCode,
    IntentParseError,
    IntentParser,
    LlmIntentParser,
    LlmIntentParserConfig,
)
from backend.nl2sql.query_planner import QueryPlanner
from backend.nl2sql.sql_generator import SqlGenerator
from backend.nl2sql.loop import (
    BankLoopTaskPlanner,
    LlmBankLoopAnalyzer,
    LlmBankLoopAnalyzerConfig,
    LoopPlanValidator,
    LoopPlanningContext,
    LoopPolicy,
    LoopStepExecutor,
    SqlAgentLoop,
    SqlLoopService,
    SqlQueryStepRunner,
)
from backend.nl2sql.intent_enhancer import (
    AnalysisDefaultRule,
    BusinessIntentValidator,
    ClarificationPlanner,
    EnhancementPolicy,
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
from backend.security import (
    AuditService,
    PermissionGateway,
    RolePolicy,
    SQLiteAuditWriter,
    SqlPolicy,
)
from backend.services import (
    ExecutorConfig,
    ReadOnlySqlExecutor,
    SqlAgentService,
    SystemClock,
)


@lru_cache(maxsize=1)
def get_qwen_client() -> OpenAI:
    """创建进程级 OpenAI 兼容通义千问客户端。"""

    if not QWEN_API_KEY.strip():
        raise IntentParseError(
            IntentParseCode.CONFIGURATION_ERROR,
            "QWEN_API_KEY is not configured",
        )
    return OpenAI(
        api_key=QWEN_API_KEY,
        base_url=QWEN_BASE_URL,
        timeout=30.0,
        # SDK 只进行一次有限的网络重试，避免单个请求长时间阻塞。
        max_retries=1,
    )


@lru_cache(maxsize=1)
def get_intent_parser() -> IntentParser:
    """组装真实的大模型意图解析器。"""

    return LlmIntentParser(
        client=get_qwen_client(),
        config=LlmIntentParserConfig(model_name=QWEN_MODEL),
    )


@lru_cache(maxsize=1)
def get_semantic_catalog() -> SemanticCatalog:
    """启动时加载并校验一次只读语义目录。"""

    return SemanticCatalogLoader().load(SEMANTIC_CATALOG_PATH)


@lru_cache(maxsize=1)
def get_semantic_resolver() -> SemanticResolver:
    """为进程复用同一个目录解析器，避免每次请求重复读取配置文件。"""

    return SemanticResolver(get_semantic_catalog())


@lru_cache(maxsize=1)
def get_intent_enhancer() -> IntentEnhancer:
    """显式组装意图增强器的规则、校验器和追问规划器。

    这里是增强器的 composition root：各组件只接收构造器依赖，不在业务
    方法中自行读取全局配置或临时创建目录对象。
    """

    catalog = get_semantic_catalog()
    resolver = get_semantic_resolver()
    policy = EnhancementPolicy()
    return IntentEnhancer(
        semantic_rule=SemanticResolutionRule(resolver),
        principal_rule=PrincipalContextRule(catalog),
        time_expression_rule=TimeExpressionRule(TimeExpressionResolver()),
        time_rule=TimeDefaultRule(policy),
        analysis_rule=AnalysisDefaultRule(policy),
        validator=BusinessIntentValidator(catalog),
        clarification_planner=ClarificationPlanner(),
    )


@lru_cache(maxsize=1)
def get_query_planner() -> QueryPlanner:
    """创建使用当前只读 SemanticCatalog 的确定性查询规划器。"""

    return QueryPlanner(get_semantic_catalog())


@lru_cache(maxsize=1)
def get_sql_generator() -> SqlGenerator:
    """创建无外部状态的确定性 SQLite SQL 生成器。"""

    return SqlGenerator()


@lru_cache(maxsize=1)
def get_permission_gateway() -> PermissionGateway:
    """构建进程级权限网关。

    数据库路径和策略只来自服务端配置；HTTP 请求和模型工具都不能覆盖。
    测试可通过 FastAPI dependency override 或 cache_clear 注入隔离实例。
    """

    return PermissionGateway(
        role_policy=RolePolicy(),
        sql_policy=SqlPolicy(),
        audit_service=AuditService(SQLiteAuditWriter(PERMISSION_AUDIT_DB_PATH)),
        executor=ReadOnlySqlExecutor(
            ExecutorConfig(database_path=SQL_AGENT_DB_PATH)
        ),
    )


@lru_cache(maxsize=1)
def get_sql_agent_service() -> SqlAgentService:
    """组装从自然语言到权限执行的完整单轮 SQL Agent Service。"""

    return SqlAgentService(
        parser=get_intent_parser(),
        assembler=IntentAssembler(),
        enhancer=get_intent_enhancer(),
        planner=get_query_planner(),
        sql_generator=get_sql_generator(),
        permission_gateway=get_permission_gateway(),
        clock=SystemClock(),
    )


@lru_cache(maxsize=1)
def get_loop_policy() -> LoopPolicy:
    """Loop 的服务端硬预算，不能由 HTTP 请求或模型覆盖。"""

    return LoopPolicy()


@lru_cache(maxsize=1)
def get_bank_loop_analyzer() -> LlmBankLoopAnalyzer:
    """创建只输出银行复杂模式草稿的真实模型分析器。"""

    return LlmBankLoopAnalyzer(
        client=get_qwen_client(),
        config=LlmBankLoopAnalyzerConfig(model_name=QWEN_MODEL),
    )


@lru_cache(maxsize=1)
def get_bank_loop_task_planner() -> BankLoopTaskPlanner:
    """模型提取原词，服务端目录负责标准实体和确定性步骤图。"""

    catalog = get_semantic_catalog()
    return BankLoopTaskPlanner(
        analyzer=get_bank_loop_analyzer(),
        catalog=catalog,
        resolver=get_semantic_resolver(),
        clock=SystemClock(),
    )


@lru_cache(maxsize=1)
def get_sql_agent_loop() -> SqlAgentLoop:
    """组装查询网关、本地计算和顺序 Loop Engine。"""

    policy = get_loop_policy()
    return SqlAgentLoop(
        validator=LoopPlanValidator(
            policy=policy,
            active_catalog_version=get_semantic_catalog().version,
        ),
        step_executor=LoopStepExecutor(
            query_runner=SqlQueryStepRunner(
                planner=get_query_planner(),
                sql_generator=get_sql_generator(),
                permission_gateway=get_permission_gateway(),
            )
        ),
        policy=policy,
    )


@lru_cache(maxsize=1)
def get_sql_loop_service() -> SqlLoopService:
    """组装从复杂银行目标到受控 Loop 执行的完整服务。"""

    policy = get_loop_policy()
    return SqlLoopService(
        task_planner=get_bank_loop_task_planner(),
        engine=get_sql_agent_loop(),
        planning_context=LoopPlanningContext(
            catalog_version=get_semantic_catalog().version,
            policy=policy,
        ),
    )
