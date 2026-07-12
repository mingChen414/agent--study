# 类定义 vs 运行代码

## 一句话总结

```
99% 的文件都是"类定义" (蓝图)
只有 2 个文件是"运行代码" (实例化并执行)
```

---

## 分类图

```
src/picoagents/
│
├── 【运行代码】← 只有这些文件真正"执行"
│   ├── cli/_main.py              # 入口1: picoagents 命令
│   └── webui/_cli.py             # 入口2: picoagentsui 命令
│
├── 【类定义】← 这些都是蓝图，不会自己运行
│   ├── types.py                  # 数据类型定义
│   ├── messages.py               # 消息类型定义
│   ├── context.py                # 上下文类定义
│   ├── compaction.py             # 压缩策略定义
│   ├── _cancellation_token.py    # 取消令牌定义
│   ├── _component_config.py      # 组件配置定义
│   ├── _hooks.py                 # 钩子定义
│   ├── _middleware.py            # 中间件定义
│   ├── _instructions.py          # 指令定义
│   │
│   ├── agents/                   # Agent 类定义
│   │   ├── _base.py              # BaseAgent 基类
│   │   ├── _agent.py             # Agent 类
│   │   └── _agent_as_tool.py     # AgentAsTool 类
│   │
│   ├── llm/                      # LLM 客户端类定义
│   │   ├── _base.py              # BaseChatCompletionClient 基类
│   │   ├── _openai.py            # OpenAI 客户端类
│   │   ├── _anthropic.py         # Anthropic 客户端类
│   │   └── _azure_openai.py      # Azure 客户端类
│   │
│   ├── tools/                    # 工具类定义
│   │   ├── _base.py              # BaseTool 基类
│   │   ├── _decorator.py         # @tool 装饰器
│   │   ├── _coding_tools.py      # 编程工具类
│   │   ├── _core_tools.py        # 核心工具类
│   │   └── _research_tools.py    # 研究工具类
│   │
│   ├── orchestration/            # 编排器类定义
│   │   ├── _base.py              # BaseOrchestrator 基类
│   │   ├── _round_robin.py       # RoundRobinOrchestrator 类
│   │   ├── _ai.py                # AIOrchestrator 类
│   │   └── _plan.py              # PlanOrchestrator 类
│   │
│   ├── termination/              # 终止条件类定义
│   │   ├── _base.py              # BaseTermination 基类
│   │   ├── _max_message.py       # MaxMessageTermination 类
│   │   ├── _token_usage.py       # TokenUsageTermination 类
│   │   └── ...                   # 其他终止条件类
│   │
│   ├── workflow/                  # 工作流类定义
│   │   ├── core/_workflow.py     # Workflow 类
│   │   └── core/_runner.py       # WorkflowRunner 类
│   │
│   ├── memory/                   # 记忆类定义
│   │   ├── _base.py              # BaseMemory 基类
│   │   └── _chromadb.py          # ChromaDBMemory 类
│   │
│   ├── eval/                     # 评估类定义
│   │   ├── _base.py              # 评估基类
│   │   └── _runner.py            # EvalRunner 类
│   │
│   └── webui/                    # Web 服务器类定义
│       ├── _server.py            # FastAPI 服务器类
│       ├── _discovery.py         # 发现器类
│       ├── _execution.py         # 执行引擎类
│       └── _sessions.py          # 会话管理类
│
└── __init__.py                   # 导出所有类 (不执行任何代码)
```

---

## 运行代码详解

### 入口 1: `cli/_main.py`

```python
# 这是"运行代码" - 当你执行 picoagents 命令时运行
def main():
    # 1. 解析命令行参数
    parser = argparse.ArgumentParser()
    parser.add_argument("command")
    
    # 2. 根据命令执行
    if command == "ui":
        # 3. 实例化并运行
        webui(entities_dir=".", port=8080)  # ← 这里实例化了所有类!
    
    elif command == "benchmark":
        runner = BenchmarkRunner(judge=MockJudge())  # ← 实例化
        results = asyncio.run(runner.run(dataset, targets))  # ← 执行

# 当你运行 `picoagents ui` 时:
if __name__ == "__main__":
    main()  # ← 这行代码启动整个程序
```

### 入口 2: `webui/_cli.py`

```python
# 这是"运行代码" - 当你执行 picoagentsui 命令时运行
def webui(entities_dir, port, host):
    # 1. 实例化发现器
    scanner = PicoAgentsScanner(entities_dir)  # ← 实例化类
    discovered = scanner.discover_entities()   # ← 调用方法
    
    # 2. 实例化服务器
    app = create_app(entities_dir=entities_dir)  # ← 实例化类
    
    # 3. 启动服务器
    uvicorn.run(app, host=host, port=port)  # ← 执行

if __name__ == "__main__":
    main()  # ← 这行代码启动整个程序
```

---

## 类定义详解 (以 Agent 为例)

### `agents/_agent.py` - 这是蓝图，不会自己运行

```python
# 类定义 - 只是告诉 Python "Agent 长什么样"
class Agent:
    def __init__(self, name, instructions, model_client, tools):
        self.name = name
        self.instructions = instructions
        self.model_client = model_client  # ← 这里只是存引用，不执行
        self.tools = tools                # ← 这里只是存引用，不执行
    
    async def run(self, question):
        # 定义 Agent 的行为，但不会自己运行
        messages = [SystemMessage(self.instructions)]
        messages.append(UserMessage(question))
        
        while True:
            response = await self.model_client.create_stream(messages, self.tools)
            # ... 推理循环逻辑
```

### 运行代码 - 实例化并执行

```python
# 这是真正执行的地方
from picoagents import Agent, OpenAIChatCompletionClient, tool

# 1. 先实例化 LLM 客户端
llm = OpenAIChatCompletionClient(model="gpt-4.1-mini")  # ← 实例化

# 2. 先定义工具
@tool
def get_weather(city: str) -> str:
    return f"{city} 晴天"

# 3. 实例化 Agent (把上面的东西传进去)
agent = Agent(
    name="assistant",
    instructions="你是助手",
    model_client=llm,      # ← 传入实例化的 LLM
    tools=[get_weather],   # ← 传入定义的工具
)

# 4. 执行
response = asyncio.run(agent.run("北京天气?"))  # ← 真正运行!
```

---

## 关键区别

| | 类定义 (蓝图) | 运行代码 (执行) |
|---|---|---|
| **文件** | `_agent.py`, `_openai.py`, `_base.py` | `_main.py`, `_cli.py` |
| **内容** | `class Agent:` | `agent = Agent(...)` |
| **会执行吗?** | 不会，只是定义 | 会，程序从这里开始 |
| **依赖关系** | 被导入 | 导入并使用其他类 |
| **数量** | 99% 的文件 | 只有 2-3 个文件 |

---

## 完整执行流程

```
用户输入: picoagents ui
    │
    ▼
cli/_main.py:main()                    # ← 运行代码开始
    │
    ▼
webui/_cli.py:webui()                  # ← 运行代码
    │
    ├─► PicoAgentsScanner(entities_dir)  # ← 实例化类 (蓝图 → 对象)
    ├─► scanner.discover_entities()       # ← 调用方法
    │
    ├─► create_app(entities_dir)          # ← 实例化类
    │       │
    │       ├─► PicoAgentsWebUIServer()   # ← 实例化类
    │       ├─► server.create_app()       # ← 调用方法
    │       │       │
    │       │       ├─► EntityRegistry()      # ← 实例化类
    │       │       ├─► SessionManager()      # ← 实例化类
    │       │       └─► ExecutionEngine()     # ← 实例化类
    │       │
    │       └─► 返回 FastAPI app
    │
    └─► uvicorn.run(app)                # ← 启动服务器
            │
            ▼
        等待前端请求...
            │
            ▼
        POST /api/entities/xxx/run/stream
            │
            ▼
        server.run_entity_stream()       # ← 运行代码 (处理请求)
            │
            ▼
        execution_engine.execute_agent_stream()  # ← 运行代码
            │
            ▼
        agent.run_stream()               # ← 运行代码 (Agent 循环)
            │
            ▼
        llm.create_stream()              # ← 运行代码 (调用 LLM)
```

---

## 总结

```
类定义 = 蓝图 (告诉你 Agent 长什么样)
运行代码 = 施工现场 (真正创建 Agent 并运行它)

你看到的大部分文件都是蓝图
真正"跑起来"的只有 cli/_main.py 和 webui/_cli.py
```
