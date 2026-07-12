# PicoAgents 教学指南

## 项目简介

PicoAgents 是一个**教学用的多代理框架**，配合《Designing Multi-Agent Systems》一书使用。它的目标是让你通过阅读代码，从第一性原理理解多代理系统是如何工作的。

**技术栈**: Python 3.10+ / Pydantic / OpenAI API / FastAPI

---

## 完整文件结构

```
picoagents-0.4.0/
├── pyproject.toml              # 项目配置 (依赖、构建、工具)
├── README.md                   # 项目说明
├── LICENSE                     # MIT 许可证
│
├── src/picoagents/             # 核心源码
│   ├── __init__.py             # 包入口，导出所有公共 API
│   │
│   ├── 【基础层】
│   ├── types.py                # 核心数据类型 (Usage, ToolResult, AgentResponse)
│   ├── messages.py             # 消息类型 (System, User, Assistant, Tool)
│   ├── context.py              # Agent 上下文管理
│   ├── _cancellation_token.py  # 取消令牌 (支持中断操作)
│   ├── _component_config.py    # 组件配置系统 (序列化/反序列化)
│   ├── _instructions.py        # 指令预设
│   ├── _hooks.py               # 循环钩子 (终止条件、规划)
│   ├── _middleware.py          # 中间件系统
│   ├── _otel.py                # OpenTelemetry 可观测性
│   ├── compaction.py           # 上下文压缩策略
│   │
│   ├── 【Agent 层】
│   ├── agents/                 # Agent 实现
│   │   ├── __init__.py
│   │   ├── _base.py            # BaseAgent 抽象基类
│   │   ├── _agent.py           # Agent 具体实现 (核心!)
│   │   ├── _agent_as_tool.py   # Agent 作为工具 (Agent 间协作)
│   │   └── _computer_use/      # 计算机使用 (浏览器自动化)
│   │
│   ├── 【LLM 层】
│   ├── llm/                    # LLM 客户端
│   │   ├── __init__.py
│   │   ├── _base.py            # BaseChatCompletionClient 抽象基类
│   │   ├── _openai.py          # OpenAI 客户端
│   │   ├── _anthropic.py       # Anthropic Claude 客户端
│   │   └── _azure_openai.py    # Azure OpenAI 客户端
│   │
│   ├── 【工具层】
│   ├── tools/                  # 工具系统
│   │   ├── __init__.py
│   │   ├── _base.py            # BaseTool 抽象基类
│   │   ├── _decorator.py       # @tool 装饰器 (快速定义工具)
│   │   ├── _core_tools.py      # 核心工具
│   │   ├── _coding_tools.py    # 编程工具
│   │   ├── _context_tools.py   # 上下文工具
│   │   ├── _research_tools.py  # 研究工具
│   │   ├── _memory_tool.py     # 记忆工具
│   │   └── _mcp/               # MCP 协议支持
│   │
│   ├── 【记忆层】
│   ├── memory/                 # 记忆系统
│   │   ├── __init__.py
│   │   ├── _base.py            # BaseMemory 抽象基类
│   │   └── _chromadb.py        # ChromaDB 向量记忆
│   │
│   ├── 【编排层】
│   ├── orchestration/          # 多代理编排
│   │   ├── __init__.py
│   │   ├── _base.py            # BaseOrchestrator 抽象基类
│   │   ├── _round_robin.py     # 轮询编排 (依次执行)
│   │   ├── _ai.py              # AI 驱动编排 (LLM 选择下一个代理)
│   │   ├── _plan.py            # 计划编排 (先规划再执行)
│   │   └── _handoff.py         # 交接模式
│   │
│   ├── 【终止条件】
│   ├── termination/            # 终止条件
│   │   ├── __init__.py
│   │   ├── _base.py            # BaseTermination 抽象基类
│   │   ├── _max_message.py     # 最大消息数
│   │   ├── _token_usage.py     # Token 用量限制
│   │   ├── _timeout.py         # 超时
│   │   ├── _text_mention.py    # 文本触发
│   │   ├── _handoff.py         # 交接触发
│   │   ├── _function_call.py   # 函数调用触发
│   │   ├── _cancellation.py    # 取消触发
│   │   ├── _external.py        # 外部触发
│   │   └── _composite.py       # 组合条件 (AND/OR)
│   │
│   ├── 【工作流域】
│   ├── workflow/               # 工作流系统
│   │   ├── __init__.py
│   │   ├── core/               # 核心引擎
│   │   │   ├── _workflow.py    # Workflow 定义
│   │   │   ├── _runner.py      # Workflow 执行器
│   │   │   ├── _checkpoint.py  # 检查点 (断点续传)
│   │   │   └── _models.py      # 数据模型
│   │   ├── steps/              # 内置步骤类型
│   │   ├── defaults.py         # 默认配置
│   │   └── schema_utils.py     # Schema 工具
│   │
│   ├── 【评估层】
│   ├── eval/                   # 评估框架
│   │   ├── __init__.py
│   │   ├── _base.py            # 评估目标基类
│   │   ├── _runner.py          # 评估运行器
│   │   ├── _targets.py         # 评估目标
│   │   ├── judges/             # LLM 评估器
│   │   ├── benchmarks/         # 基准测试
│   │   └── examples/           # 评估示例
│   │
│   ├── 【UI 层】
│   ├── webui/                  # Web 界面
│   │   ├── __init__.py
│   │   ├── _server.py          # FastAPI 服务器
│   │   ├── _discovery.py       # Agent 自动发现
│   │   ├── _execution.py       # 执行管理
│   │   ├── _sessions.py        # 会话管理
│   │   ├── _session_store.py   # 会话存储
│   │   ├── _models.py          # 数据模型
│   │   ├── _registry.py        # 注册表
│   │   ├── _cli.py             # CLI 入口
│   │   ├── ui/                 # 前端 UI
│   │   └── agent_framework_devui/  # 开发 UI
│   │
│   ├── 【CLI】
│   ├── cli/                    # 命令行界面
│   │   ├── __init__.py
│   │   └── _main.py            # CLI 主入口
│   │
│   └── 【技能】
│   └── skills/                 # 预定义技能
│       ├── code-review/        # 代码审查技能
│       └── debug/              # 调试技能
│
└── tests/                      # 测试套件
```

---

## 核心概念图解

### 1. Agent 的基本循环

```
┌─────────────────────────────────────────────────────────────┐
│                    Agent 执行循环                             │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│   用户输入 (UserMessage)                                     │
│        │                                                    │
│        ▼                                                    │
│   ┌─────────┐                                               │
│   │  LLM    │ ◄──── 系统提示 + 工具定义 + 历史消息           │
│   │ (推理)  │                                               │
│   └────┬────┘                                               │
│        │                                                    │
│        ▼                                                    │
│   ┌─────────────────────────────────────┐                   │
│   │           LLM 输出                   │                   │
│   ├─────────────────────────────────────┤                   │
│   │  纯文本回复  ──────────────────────► │ 返回给用户        │
│   │  工具调用请求 ──────┐               │                   │
│   └─────────────────────┼───────────────┘                   │
│                         │                                   │
│                         ▼                                   │
│                  ┌─────────────┐                            │
│                  │  执行工具    │                            │
│                  │ (read/bash/ │                            │
│                  │  edit/write)│                            │
│                  └──────┬──────┘                            │
│                         │                                   │
│                         ▼                                   │
│                  工具结果 (ToolMessage)                       │
│                         │                                   │
│                         └─────────► 回到 LLM 继续推理       │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

### 2. 消息类型层次

```
BaseMessage
    │
    ├── SystemMessage      # 系统指令 (告诉 Agent 它是谁)
    │
    ├── UserMessage        # 用户输入
    │
    ├── AssistantMessage   # LLM 回复 (可能包含工具调用)
    │   └── tool_calls: List[ToolCallRequest]
    │
    └── ToolMessage        # 工具执行结果
        └── tool_call_id: str  # 关联到对应的工具调用
```

### 3. 多代理编排模式

```
┌─────────────────────────────────────────────────────────────┐
│                                                             │
│  1. 轮询编排 (RoundRobin)                                    │
│     Agent1 ──► Agent2 ──► Agent3 ──► Agent1 ──► ...         │
│     适合: 任务可以均匀分配给多个代理                           │
│                                                             │
│  2. AI 驱动编排 (AI)                                         │
│     ┌─────────┐                                             │
│     │ 协调者  │ ◄── LLM 决定下一个该调用谁                    │
│     └────┬────┘                                             │
│          │                                                  │
│     ┌────┴────┬─────────┬─────────┐                         │
│     ▼         ▼         ▼         ▼                         │
│   Agent1   Agent2    Agent3    Agent4                        │
│                                                             │
│  3. 计划编排 (Plan)                                          │
│     Step1: 规划者制定计划                                    │
│     Step2: 按计划依次执行各代理                               │
│     适合: 需要先规划后执行的复杂任务                          │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

---

## 关键文件详解

### `types.py` — 核心数据类型

```python
class Usage(BaseModel):
    """执行统计"""
    duration_ms: int          # 执行时间
    llm_calls: int            # LLM 调用次数
    tokens_input: int         # 输入 token 数
    tokens_output: int        # 输出 token 数
    tool_calls: int           # 工具调用次数
    cost_estimate: float      # 预估成本

class ToolResult(BaseModel):
    """工具执行结果"""
    success: bool             # 是否成功
    result: Any               # 实际结果
    error: str                # 错误信息

class AgentResponse(BaseModel):
    """Agent 响应"""
    context: AgentContext     # 完整上下文
    source: str               # 来源代理
    usage: Usage              # 使用统计
    finish_reason: str        # 停止原因
```

### `messages.py` — 消息类型

```python
class AssistantMessage(BaseMessage):
    """LLM 回复"""
    tool_calls: Optional[List[ToolCallRequest]]  # 可能包含工具调用
    structured_content: Optional[BaseModel]      # 结构化输出
    usage: Optional[Usage]                       # token 使用量

class ToolCallRequest(BaseModel):
    """工具调用请求"""
    tool_name: str           # 工具名称
    parameters: Dict         # 参数
    call_id: str             # 唯一标识
```

### `agents/_agent.py` — Agent 核心实现

这是最重要的文件，实现了 Agent 的完整推理循环：

```python
class Agent(Component[AgentConfig], BaseAgent):
    """具体的 Agent 实现"""
    
    async def run(self, task, context, cancellation_token):
        """执行 Agent 主循环"""
        # 1. 准备消息历史
        # 2. 调用 LLM 推理
        # 3. 如果有工具调用，执行工具
        # 4. 将工具结果加入消息历史
        # 5. 重复 2-4 直到 LLM 不再调用工具
        # 6. 返回最终结果
```

### `tools/_base.py` — 工具基类

```python
class BaseTool(ABC):
    """所有工具的基类"""
    
    @property
    @abstractmethod
    def parameters(self) -> Dict[str, Any]:
        """JSON Schema 描述工具参数"""
        pass
    
    @abstractmethod
    async def execute(self, parameters: Dict[str, Any]) -> ToolResult:
        """执行工具"""
        pass
```

### `tools/_decorator.py` — @tool 装饰器

快速将普通函数转换为工具：

```python
@tool
def get_weather(location: str) -> str:
    """获取天气"""
    return f"{location} 晴天 25°C"

# 自动生成:
# - name: "get_weather"
# - description: "获取天气" (从 docstring)
# - parameters: JSON Schema (从类型注解)
```

### `llm/_base.py` — LLM 客户端基类

```python
class BaseChatCompletionClient(ABC):
    """LLM 客户端基类"""
    
    @abstractmethod
    async def create(self, messages, tools, **kwargs) -> ChatCompletionResult:
        """单次 LLM 调用"""
        pass
    
    @abstractmethod
    def create_stream(self, messages, tools, **kwargs) -> AsyncGenerator:
        """流式 LLM 调用"""
        pass
```

### `orchestration/_base.py` — 编排器基类

```python
class BaseOrchestrator(ABC):
    """编排器基类"""
    
    def __init__(self, agents, termination, max_iterations):
        self.agents = agents           # 可用代理列表
        self.termination = termination # 终止条件
        self.shared_messages = []      # 共享消息历史
    
    @abstractmethod
    async def select_agent(self, messages) -> BaseAgent:
        """选择下一个执行的代理"""
        pass
```

---

## 学习路径建议

### 第一阶段: 理解基础 (1-2天)

1. **`types.py`** — 理解核心数据结构
2. **`messages.py`** — 理解消息流转
3. **`tools/_base.py`** — 理解工具系统

### 第二阶段: 理解 Agent (2-3天)

1. **`agents/_base.py`** — Agent 抽象接口
2. **`agents/_agent.py`** — Agent 核心循环 (重点!)
3. **`llm/_base.py`** — LLM 如何被调用

### 第三阶段: 理解多代理 (2-3天)

1. **`orchestration/_base.py`** — 编排器概念
2. **`orchestration/_round_robin.py`** — 简单编排
3. **`orchestration/_ai.py`** — 智能编排

### 第四阶段: 理解工作流 (1-2天)

1. **`workflow/core/_workflow.py`** — 工作流定义
2. **`workflow/core/_runner.py`** — 工作流执行

### 第五阶段: 实践

1. 阅读 `tests/` 中的测试用例
2. 运行示例代码
3. 尝试修改和扩展

---

## 快速上手代码

### 最简单的 Agent

```python
import asyncio
from picoagents import Agent, OpenAIChatCompletionClient

async def main():
    # 1. 创建 LLM 客户端
    client = OpenAIChatCompletionClient(model="gpt-4.1-mini")
    
    # 2. 创建 Agent
    agent = Agent(
        name="assistant",
        instructions="你是一个有帮助的助手。",
        model_client=client,
    )
    
    # 3. 运行 Agent
    response = await agent.run("你好！")
    print(response.messages[-1].content)

asyncio.run(main())
```

### 带工具的 Agent

```python
import asyncio
from picoagents import Agent, OpenAIChatCompletionClient, tool

# 定义工具
@tool
def calculate(expression: str) -> str:
    """计算数学表达式"""
    try:
        result = eval(expression)  # 注意: 生产环境不要用 eval
        return str(result)
    except Exception as e:
        return f"错误: {e}"

async def main():
    client = OpenAIChatCompletionClient(model="gpt-4.1-mini")
    
    agent = Agent(
        name="calculator",
        instructions="你是一个计算器。使用 calculate 工具来计算数学表达式。",
        model_client=client,
        tools=[calculate],
    )
    
    response = await agent.run("计算 123 * 456")
    print(response.messages[-1].content)

asyncio.run(main())
```

### 多代理编排

```python
import asyncio
from picoagents import (
    Agent, OpenAIChatCompletionClient, tool,
    RoundRobinOrchestrator, MaxMessageTermination
)

@tool
def search_web(query: str) -> str:
    """搜索网页"""
    return f"搜索结果: {query} 的相关信息..."

@tool
def write_report(content: str) -> str:
    """写报告"""
    return f"报告已保存: {content}"

async def main():
    client = OpenAIChatCompletionClient(model="gpt-4.1-mini")
    
    # 创建专业代理
    researcher = Agent(
        name="researcher",
        instructions="你是研究员，负责搜索信息。",
        model_client=client,
        tools=[search_web],
    )
    
    writer = Agent(
        name="writer",
        instructions="你是作家，负责撰写报告。",
        model_client=client,
        tools=[write_report],
    )
    
    # 创建编排器
    orchestrator = RoundRobinOrchestrator(
        agents=[researcher, writer],
        termination=MaxMessageTermination(max_messages=10),
    )
    
    # 运行
    response = await orchestrator.run("研究 AI Agent 并写一份报告")
    print(response.messages[-1].content)

asyncio.run(main())
```

---

## 常见问题

### Q: Agent 和普通 LLM 调用有什么区别?

**普通 LLM 调用**:
```
用户提问 → LLM 回答 → 结束
```

**Agent**:
```
用户提问 → LLM 思考 → 调用工具 → 看到结果 → 继续思考 → 可能再调用工具 → ... → 最终回答
```

Agent 有**循环**，可以**自主决定**何时使用工具，直到完成任务。

### Q: 为什么需要消息类型?

LLM API 只理解特定格式的消息:
- `system`: 系统指令
- `user`: 用户输入
- `assistant`: LLM 回复
- `tool`: 工具结果

我们的框架需要在内部跟踪更多信息 (谁说的、什么时候、token 使用量等)，所以扩展了消息类型。

### Q: 编排器解决什么问题?

单个 Agent 有局限:
- 上下文窗口有限
- 难以同时处理多个专业任务
- 复杂任务需要分工

编排器让多个 Agent 协作:
- 分工合作 (研究员、开发者、测试员)
- 专业化 (每个 Agent 只做一件事)
- 可扩展 (容易添加新 Agent)

### Q: 工作流和编排有什么区别?

**编排 (Orchestration)**: Agent 之间**对话式**协作，LLM 决定下一步
**工作流 (Workflow)**: **预定义的步骤**按顺序/并行执行，更确定性

```
编排: Agent1 说话 → Agent2 回应 → Agent1 再说 → ...
工作流: Step1 → Step2 → Step3 (固定流程)
```
