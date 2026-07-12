# Agent 项目结构梳理

## 项目概览

```
D:\pi agent\
├── pi/                    # TypeScript 主项目 - 编码代理 (类似 Claude Code)
├── picoagents-0.4.0/      # Python 教学项目 - 多代理框架
├── ts/                    # TypeScript 示例文件
└── picoagents-0.4.0.tar   # Python 项目的压缩包
```

---

## 1. `pi/` — TypeScript 编码代理 (核心项目)

**定位**: 一个终端编码代理工具，类似 Claude Code，支持多种 LLM 提供商，可扩展。

**技术栈**: TypeScript + Node.js + npm workspaces

### 项目结构

```
pi/
├── packages/              # 核心包 (npm workspaces 管理)
│   ├── ai/               # LLM 统一 API 层
│   ├── agent/            # Agent 核心框架
│   ├── coding-agent/     # 终端编码代理 (主产品)
│   ├── orchestrator/     # 编排器 (实验性)
│   └── tui/              # 终端 UI 框架
├── scripts/              # 构建/发布脚本
├── .github/              # CI/CD 工作流
├── package.json          # monorepo 根配置
└── tsconfig.json         # TypeScript 配置
```

### 各包详解

#### `packages/ai/` — LLM 统一 API 层

**作用**: 统一对接 30+ 个 LLM 提供商 (OpenAI, Anthropic, Google, DeepSeek, 小米 MiMo 等)

**核心功能**:
- 统一的 `stream()` / `complete()` 接口
- 自动认证解析 (API Key, OAuth)
- Token 和成本追踪
- 跨提供商对话切换 (handoff)
- 工具调用 (function calling)
- 思维/推理支持 (thinking/reasoning)

**关键文件**:
- `src/models.generated.ts` — 自动生成的模型目录 (不要手动编辑)
- `src/providers/` — 各提供商实现
- `src/api/` — API 协议实现 (anthropic-messages, openai-responses, google-generative-ai 等)

**依赖**: `@anthropic-ai/sdk`, `openai`, `@google/genai` 等

---

#### `packages/agent/` — Agent 核心框架

**作用**: 有状态的 Agent，支持工具执行和事件流

**核心功能**:
- Agent 循环 (prompt → LLM → tool call → result → LLM...)
- 工具执行 (并行/串行)
- 事件流 (streaming) 用于 UI 更新
- 转向消息 (steering) 和后续消息 (follow-up)
- 自定义消息类型

**关键 API**:
```typescript
const agent = new Agent({
  initialState: {
    systemPrompt: "You are helpful.",
    model: getModel("anthropic", "claude-sonnet-4-20250514"),
    tools: [readFileTool, bashTool],
  },
});

await agent.prompt("Read config.json");
```

**依赖**: `@earendil-works/pi-ai`

---

#### `packages/coding-agent/` — 终端编码代理 (主产品)

**作用**: 最终用户使用的终端编码代理 CLI 工具

**核心功能**:
- 交互式终端界面 (TUI)
- 文件读写编辑工具
- Bash 命令执行
- 会话管理 (分支、压缩、恢复)
- 扩展系统 (Extensions)
- 技能系统 (Skills)
- 提示模板 (Prompt Templates)
- 主题系统 (Themes)
- 多种运行模式: 交互式、打印、JSON、RPC、SDK

**关键文件**:
- `src/` — 主要源码
- `examples/extensions/` — 扩展示例
- `docs/` — 文档

**依赖**: `@earendil-works/pi-agent-core`, `@earendil-works/pi-tui`

---

#### `packages/tui/` — 终端 UI 框架

**作用**: 最小化的终端 UI 框架，支持差分渲染和同步输出

**核心功能**:
- 差分渲染 (只更新变化的部分)
- 同步输出 (无闪烁)
- 组件化 (Text, Editor, Markdown, SelectList 等)
- 主题支持
- 内联图片渲染 (Kitty/iTerm2 协议)

**内置组件**:
- `Text` — 多行文本
- `Editor` — 多行编辑器
- `Markdown` — Markdown 渲染
- `SelectList` — 选择列表
- `SettingsList` — 设置面板
- `Loader` — 加载动画

---

#### `packages/orchestrator/` — 编排器 (实验性)

**作用**: 多代理编排 (实验性，尚未稳定)

---

### 工具和配置

| 文件 | 作用 |
|------|------|
| `biome.json` | 代码格式化和检查 (替代 ESLint + Prettier) |
| `tsconfig.base.json` | 基础 TypeScript 配置 |
| `vitest.config.ts` | 测试配置 (Vitest) |
| `.husky/` | Git hooks |
| `.pi/` | 项目本地配置和扩展 |

---

## 2. `picoagents-0.4.0/` — Python 多代理框架

**定位**: 教学用的多代理框架，配合《Designing Multi-Agent Systems》一书

**技术栈**: Python 3.10+ + Pydantic + OpenAI

### 项目结构

```
picoagents-0.4.0/
├── src/picoagents/
│   ├── agents/           # Agent 实现 (推理循环、工具调用、记忆)
│   ├── workflow/         # 工作流编排 (DAG 执行)
│   ├── orchestration/    # 多代理协调 (轮询、AI 驱动、计划)
│   ├── tools/            # 工具系统 (15+ 内置工具)
│   ├── eval/             # 评估框架 (LLM-as-judge)
│   ├── webui/            # Web 界面 (FastAPI)
│   ├── llm/              # LLM 客户端 (OpenAI, Azure)
│   ├── memory/           # 记忆实现
│   └── termination/      # 终止条件
├── tests/                # 测试套件
└── pyproject.toml        # 项目配置
```

### 核心功能

- **Agents**: 推理循环、工具调用、记忆、中间件、流式输出
- **Workflows**: 类型安全的 DAG 执行
- **Orchestration**: 多代理协调模式
- **Tools**: 文件操作、代码执行、网页搜索、规划等
- **Evaluation**: LLM-as-judge 评估模式
- **Web UI**: 自动发现、流式聊天、会话管理

### 可选依赖

| 可选组 | 用途 |
|--------|------|
| `web` | FastAPI Web 服务 |
| `computer-use` | Playwright 浏览器自动化 |
| `rag` | ChromaDB 向量数据库 |
| `research` | arxiv、YouTube 等研究工具 |
| `mcp` | MCP 协议支持 |
| `anthropic` | Anthropic Claude API |

---

## 3. `ts/` — TypeScript 示例

```
ts/
├── hello.ts    # TypeScript 示例
└── hello.js    # 编译后的 JS
```

---

## 技术栈总结

| 层次 | 技术 |
|------|------|
| **语言** | TypeScript (主项目), Python (教学项目) |
| **运行时** | Node.js >=22.19, Python >=3.10 |
| **包管理** | npm workspaces (TS), pip/hatch (Python) |
| **测试** | Vitest (TS), pytest (Python) |
| **代码质量** | Biome (TS), Ruff/Mypy/Pyright (Python) |
| **LLM 集成** | 自研统一 API 层 (支持 30+ 提供商) |
| **UI** | 自研终端 UI 框架 (TUI) |
| **构建** | TypeScript 编译, esbuild |

---

## 核心概念 (Agent 开发入门)

### Agent 的基本循环

```
用户输入 → LLM 推理 → 工具调用 → 工具结果 → LLM 继续推理 → ... → 最终回复
```

### 三层架构

1. **AI 层** (`packages/ai`) — 对接各种 LLM 提供商
2. **Agent 层** (`packages/agent`) — 有状态的代理循环
3. **应用层** (`packages/coding-agent`) — 终端 UI 和工具集

### 工具系统

工具是 Agent 与外部世界交互的方式：
- `read` — 读取文件
- `write` — 写入文件
- `edit` — 编辑文件
- `bash` — 执行命令

每个工具定义：
- 名称和描述 (给 LLM 看)
- 参数 Schema (TypeBox)
- 执行函数

### 事件流

Agent 通过事件通知 UI 更新：
- `agent_start` / `agent_end`
- `turn_start` / `turn_end`
- `message_start` / `message_update` / `message_end`
- `tool_execution_start` / `tool_execution_end`
