# PicoAgents 前后端结构

## 答案: 这个项目**绝大部分是后端**，有一个**预构建的前端**打包在里面

---

## 前后端分布

```
picoagents-0.4.0/src/picoagents/
│
├── 【后端 - Python】占 95% 以上
│   ├── agents/          # Agent 核心逻辑
│   ├── llm/             # LLM API 调用
│   ├── tools/           # 工具执行
│   ├── orchestration/   # 多代理编排
│   ├── workflow/        # 工作流引擎
│   ├── memory/          # 记忆系统
│   ├── eval/            # 评估框架
│   ├── termination/     # 终止条件
│   ├── cli/             # 命令行界面
│   ├── types.py         # 数据类型
│   ├── messages.py      # 消息类型
│   ├── context.py       # 上下文管理
│   └── ...
│
└── 【前端 - 预构建的静态文件】占很小部分
    └── webui/
        ├── _server.py           # 后端 API 服务器 (FastAPI)
        ├── _discovery.py        # 自动发现 Agent
        ├── _execution.py        # 执行引擎
        ├── _sessions.py         # 会话管理
        ├── ui/                  # 预构建的前端静态文件
        │   ├── index.html       # 入口 HTML
        │   └── assets/
        │       ├── index-CWk64UM3.js   # 编译后的 JS
        │       └── index-vt1cujlT.css  # 编译后的 CSS
        └── agent_framework_devui/      # 开发 UI
```

---

## 后端 (Python + FastAPI)

### API 服务器: `_server.py`

```python
# 后端提供的 API 端点
GET  /api/health              # 健康检查
GET  /api/entities            # 列出所有 Agent/Orchestrator/Workflow
GET  /api/entities/{id}       # 获取单个实体详情
POST /api/entities/run        # 运行 Agent
POST /api/entities/{id}/stop  # 停止运行
GET  /api/sessions            # 列出会话
GET  /api/sessions/{id}       # 获取会话详情
```

### 核心后端模块

| 文件 | 作用 |
|------|------|
| `_server.py` | FastAPI 服务器，提供 REST API |
| `_discovery.py` | 自动扫描目录，发现 Agent/Orchestrator/Workflow |
| `_execution.py` | 执行引擎，管理 Agent 运行 |
| `_sessions.py` | 会话管理，存储对话历史 |
| `_session_store.py` | 会话持久化存储 |
| `_registry.py` | 实体注册表 |
| `_models.py` | API 数据模型 |

### 后端如何工作

```
1. 启动服务器
   picoagents ui
   │
   ▼
2. 扫描当前目录，发现 Python 文件中的 Agent
   _discovery.py → 找到 my_agent.py 中的 Agent 实例
   │
   ▼
3. 注册到实体列表
   _registry.py → 存储 Agent 信息
   │
   ▼
4. 前端请求 API
   GET /api/entities → 返回 Agent 列表
   │
   ▼
5. 用户通过前端与 Agent 对话
   POST /api/entities/run → 后端执行 Agent.run()
   │
   ▼
6. 流式返回结果
   SSE (Server-Sent Events) → 实时推送 token
```

---

## 前端 (预构建的静态文件)

### 技术栈

- **React** (从 `index.html` 中的 `<div id="root">` 判断)
- **Vite** 构建工具 (从 `vite.svg` 判断)
- 打包为静态文件 (JS + CSS)

### 前端文件

```
webui/ui/
├── index.html                    # 入口页面
└── assets/
    ├── index-CWk64UM3.js        # 编译后的 JavaScript (React 应用)
    └── index-vt1cujlT.css       # 编译后的 CSS 样式
```

### 前端功能

前端是一个**预构建的单页应用 (SPA)**，功能包括:

1. **实体列表** — 显示发现的 Agent/Orchestrator/Workflow
2. **聊天界面** — 与 Agent 对话
3. **流式输出** — 实时显示 Agent 的回复
4. **会话管理** — 查看历史会话
5. **调试信息** — 显示 Agent 执行细节

### 前端如何与后端通信

```
┌─────────────────┐         HTTP/SSE          ┌─────────────────┐
│   前端 (React)   │ ◄──────────────────────► │  后端 (FastAPI)  │
│   浏览器中运行    │                          │   Python 进程    │
└─────────────────┘                          └─────────────────┘
        │                                            │
        │  GET /api/entities                         │
        │  POST /api/entities/run                    │
        │  GET /api/sessions                         │
        │                                            │
        ▼                                            ▼
   显示 Agent 列表                            调用 Agent.run()
   发送用户消息                                执行工具调用
   显示流式回复                                返回 LLM 响应
```

---

## 为什么前端是预构建的?

### 原因

1. **简化分发** — Python 包可以直接安装，不需要用户自己构建前端
2. **教学目的** — 重点是后端 Agent 逻辑，不是前端开发
3. **独立部署** — 前端打包在 Python 包中，`picoagents ui` 一键启动

### 如果要修改前端

需要单独的前端项目 (不在这个仓库中):

```bash
# 假设前端源码在另一个目录
cd frontend/
npm install
npm run build  # 构建到 webui/ui/
```

---

## 对比: 这个项目 vs 完整的全栈项目

| 方面 | PicoAgents | 典型全栈项目 |
|------|-----------|-------------|
| **后端** | Python + FastAPI | Python/Node.js + 框架 |
| **前端** | 预构建的静态文件 | 独立的 React/Vue 项目 |
| **API** | REST + SSE 流式 | REST/GraphQL/WebSocket |
| **数据库** | 文件存储 (JSON) | PostgreSQL/MongoDB |
| **部署** | `pip install` + `picoagents ui` | 前后端分别部署 |

---

## 核心结论

1. **这个项目 95%+ 是后端** — Agent 逻辑、LLM 调用、工具执行、编排都在 Python 后端
2. **前端是"赠品"** — 预构建的 React 应用，打包在 Python 包里
3. **学习重点是后端** — 前端只是展示层，核心价值在后端的 Agent 实现
4. **可以用纯后端** — 不需要前端，直接用 Python API 调用 Agent

```python
# 纯后端用法 (不需要前端)
import asyncio
from picoagents import Agent, OpenAIChatCompletionClient

agent = Agent(
    name="assistant",
    instructions="You are helpful.",
    model_client=OpenAIChatCompletionClient(model="gpt-4.1-mini"),
)

response = asyncio.run(agent.run("Hello!"))
print(response.messages[-1].content)
```
