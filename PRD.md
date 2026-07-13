# 金融 Agent 检索分析系统 - 产品需求文档

## 1. 项目概述

### 1.1 项目背景
基于 picoagents 框架，构建一个金融领域的 AI Agent 系统，能够检索金融数据、分析市场趋势、生成分析报告。

### 1.2 学习目标
通过这个项目，掌握以下主流技术：

| 技术领域 | 学习内容 | 对应 picoagents 模块 |
|---------|---------|---------------------|
| Agent 核心 | 创建 Agent、工具调用、消息循环 | agents/, tools/ |
| 工具系统 | 自定义工具、MCP 集成 | tools/_base.py, _mcp/ |
| 记忆系统 | 对话历史、长期记忆 | memory/ |
| 多 Agent 编排 | Agent 协作、任务分工 | orchestration/ |
| 流式输出 | 实时响应、事件流 | types.py (Events) |
| 评估系统 | 测试 Agent 表现 | eval/ |
| 中间件 | 日志、限流、监控 | _middleware.py |
| 前后端交互 | API 接口、WebUI | webui/ |

### 1.3 技术栈

```
核心框架：Python + picoagents
LLM 服务：OpenAI API (GPT-4)
数据源：Tavily 搜索 API + 东方财富 API
数据库：SQLite（轻量级，学习用）
前端：命令行交互（第一阶段）→ Vue + TypeScript（第二阶段）
```

---

## 2. 功能模块

### 2.1 模块总览

```
金融 Agent 系统
├── 核心 Agent
│   ├── 金融分析师 Agent（主 Agent）
│   ├── 数据检索 Agent（子 Agent）
│   └── 报告生成 Agent（子 Agent）
│
├── 工具集
│   ├── 搜索工具：TavilySearchTool
│   ├── 数据查询工具：StockQueryTool
│   ├── 计算工具：FinancialCalculatorTool
│   └── 图表工具：ChartGeneratorTool
│
├── 记忆系统
│   ├── 短期记忆：ListMemory（当前对话）
│   └── 长期记忆：FileMemory（历史分析）
│
├── 编排系统
│   ├── RoundRobin：轮询执行
│   └── 自定义编排：按任务分配
│
└── 评估系统
    ├── 测试数据集：金融问答对
    └── 评分器：LLM-as-Judge
```

---

### 2.2 核心 Agent 设计

#### 2.2.1 金融分析师 Agent（主 Agent）

```
角色：协调者，接收用户请求，分配任务给子 Agent
工具：search_web, query_stock, generate_report
指令：
  - 你是金融分析师，负责协调团队完成分析任务
  - 收到用户请求后，先判断需要哪些数据
  - 调用数据检索 Agent 获取数据
  - 调用报告生成 Agent 生成报告
  - 最终回复用户
```

#### 2.2.2 数据检索 Agent（子 Agent）

```
角色：专门负责数据收集
工具：search_web, query_stock, fetch_news
指令：
  - 你是数据检索专家
  - 负责从各种来源收集金融数据
  - 返回结构化的数据结果
```

#### 2.2.3 报告生成 Agent（子 Agent）

```
角色：专门负责生成分析报告
工具：calculate, generate_chart
指令：
  - 你是报告撰写专家
  - 基于提供的数据，生成专业的金融分析报告
  - 包含：摘要、数据分析、风险提示、投资建议
```

---

### 2.3 工具集设计

#### 2.3.1 搜索工具 (TavilySearchTool)

```python
# 功能：使用 Tavily API 搜索金融信息
# 输入：query (搜索关键词), category (新闻/研报/公告)
# 输出：搜索结果列表 (标题、链接、摘要)
# 依赖：Tavily API Key
```

#### 2.3.2 股票查询工具 (StockQueryTool)

```python
# 功能：查询股票实时行情
# 输入：stock_code (股票代码), market (A股/港股/美股)
# 输出：价格、涨跌幅、成交量、市盈率等
# 依赖：东方财富 API（免费）
```

#### 2.3.3 金融计算器 (FinancialCalculatorTool)

```python
# 功能：计算金融指标
# 输入：formula_type (PE/ROE/ROI/CAGR), data (原始数据)
# 输出：计算结果 + 公式说明
# 特点：纯本地计算，无需外部依赖
```

#### 2.3.4 图表生成工具 (ChartGeneratorTool)

```python
# 功能：生成数据可视化图表
# 输入：chart_type (line/bar/pie), data, title
# 输出：图表文件路径 (PNG)
# 依赖：matplotlib
```

---

### 2.4 记忆系统设计

```
短期记忆 (ListMemory)
├── 存储当前对话的上下文
├── 容量：50 条消息
└── 生命周期：单次对话

长期记忆 (FileMemory)
├── 存储历史分析结果
├── 文件：data/analysis_history.json
├── 容量：1000 条
└── 生命周期：永久

记忆用途：
├── Agent 可以查询之前的分析结果
├── 避免重复分析同一股票
└── 提供历史对比数据
```

---

### 2.5 多 Agent 编排设计

#### 2.5.1 RoundRobin 编排（基础）

```
用户请求 → Agent A → Agent B → Agent C → 结果汇总
  ↑                                              ↓
  └──────────────── 继续对话 ←─────────────────────┘
```

#### 2.5.2 自定义编排（进阶）

```python
# 根据任务类型分配 Agent
if task_type == "查询":
    # 直接调用数据检索 Agent
    result = await data_agent.run(task)
elif task_type == "分析":
    # 先检索，再分析
    data = await data_agent.run(extract_query(task))
    result = await analyst_agent.run(data)
elif task_type == "报告":
    # 完整流程：检索 → 分析 → 生成报告
    data = await data_agent.run(task)
    analysis = await analyst_agent.run(data)
    report = await report_agent.run(analysis)
```

---

### 2.6 评估系统设计

#### 2.6.1 测试数据集

```json
{
  "tasks": [
    {
      "id": "stock_query",
      "input": "查询贵州茅台的最新股价",
      "expected_contains": ["茅台", "600519"],
      "category": "数据查询"
    },
    {
      "id": "market_analysis",
      "input": "分析今天A股市场整体走势",
      "expected_contains": ["涨", "跌", "成交量"],
      "category": "市场分析"
    },
    {
      "id": "report_generation",
      "input": "生成一份比亚迪的投资分析报告",
      "expected_contains": ["比亚迪", "新能源", "建议"],
      "category": "报告生成"
    }
  ]
}
```

#### 2.6.2 评分标准

| 维度 | 权重 | 评分方法 |
|------|------|---------|
| 准确性 | 30% | 关键词匹配 + LLM 评判 |
| 完整性 | 25% | 检查必要信息是否包含 |
| 专业性 | 25% | LLM-as-Judge |
| 响应速度 | 20% | 时间统计 |

---

## 3. 数据流设计

### 3.1 单次查询流程

```
用户输入："查询贵州茅台的最新股价"
    │
    ▼
主 Agent 接收请求
    │
    ├──→ 判断任务类型：股票查询
    │
    ▼
调用 StockQueryTool(stock_code="600519", market="A股")
    │
    ▼
获取返回数据：{price: 1850.00, change: +2.5%, ...}
    │
    ▼
主 Agent 整理数据，回复用户
    │
    ▼
存储到记忆系统
```

### 3.2 复杂分析流程

```
用户输入："分析贵州茅台的投资价值"
    │
    ▼
主 Agent 接收请求
    │
    ├──→ 分解任务
    │    ├── 查询股价数据
    │    ├── 查询财务数据
    │    ├── 搜索研报信息
    │    └── 搜索新闻动态
    │
    ▼
并行调用多个工具
    │
    ▼
汇总所有数据
    │
    ▼
生成分析报告（包含：基本面、技术面、风险提示）
    │
    ▼
回复用户
    │
    ▼
存储到长期记忆
```

---

## 4. 技术实现要点

### 4.1 picoagents 模块映射

```
项目模块          →  picoagents 模块
────────────────────────────────────
金融分析师 Agent   →  Agent (agents/_agent.py)
数据检索 Agent     →  Agent + AgentAsTool
报告生成 Agent     →  Agent + AgentAsTool
搜索工具          →  BaseTool (tools/_base.py)
股票查询工具       →  FunctionTool + @tool
记忆系统          →  ListMemory + FileMemory (memory/)
多 Agent 编排     →  BaseOrchestrator (orchestration/)
评估系统          →  EvalRunner + LLMEvalJudge (eval/)
事件流            →  AgentEvent (types.py)
中间件            →  LoggingMiddleware (_middleware.py)
```

### 4.2 目录结构

```
金融Agent检索分析系统/
├── src/
│   ├── agents/
│   │   ├── __init__.py
│   │   ├── analyst.py          # 金融分析师 Agent
│   │   ├── retriever.py        # 数据检索 Agent
│   │   └── reporter.py         # 报告生成 Agent
│   │
│   ├── tools/
│   │   ├── __init__.py
│   │   ├── search_tool.py      # 搜索工具
│   │   ├── stock_tool.py       # 股票查询工具
│   │   ├── calculator_tool.py  # 金融计算器
│   │   └── chart_tool.py       # 图表生成
│   │
│   ├── memory/
│   │   ├── __init__.py
│   │   └── finance_memory.py   # 金融记忆扩展
│   │
│   ├── orchestration/
│   │   ├── __init__.py
│   │   └── finance_orchestrator.py  # 金融编排器
│   │
│   ├── eval/
│   │   ├── __init__.py
│   │   ├── datasets/
│   │   │   └── finance_test.json    # 测试数据集
│   │   └── judges/
│   │       └── finance_judge.py     # 金融评分器
│   │
│   └── config/
│       ├── __init__.py
│       └── settings.py              # 配置文件
│
├── data/
│   ├── analysis_history.json   # 分析历史
│   └── test_results/           # 测试结果
│
├── examples/
│   ├── simple_query.py         # 简单查询示例
│   ├── multi_agent.py          # 多 Agent 示例
│   └── full_analysis.py        # 完整分析示例
│
├── tests/
│   ├── test_tools.py
│   ├── test_agents.py
│   └── test_orchestration.py
│
├── PRD.md                      # 本文档
├── requirements.txt
└── README.md
```

---

## 5. 学习路线

### 第一阶段：基础搭建（1-2天）

```
1. 安装依赖
   pip install picoagents openai tavily-python matplotlib

2. 创建第一个工具
   - 实现 StockQueryTool
   - 测试 @tool 装饰器

3. 创建第一个 Agent
   - 实现金融分析师 Agent
   - 测试基本对话
```

### 第二阶段：工具系统（2-3天）

```
1. 实现所有工具
   - TavilySearchTool
   - StockQueryTool
   - FinancialCalculatorTool
   - ChartGeneratorTool

2. 测试工具调用
   - 单工具调用
   - 多工具并行调用
```

### 第三阶段：记忆系统（1-2天）

```
1. 实现 ListMemory
   - 测试短期记忆

2. 实现 FileMemory
   - 测试长期存储
   - 测试历史查询
```

### 第四阶段：多 Agent 编排（2-3天）

```
1. 实现子 Agent
   - 数据检索 Agent
   - 报告生成 Agent

2. 测试 AgentAsTool
   - 主 Agent 调用子 Agent

3. 测试编排系统
   - RoundRobin
   - 自定义编排
```

### 第五阶段：评估系统（1-2天）

```
1. 创建测试数据集
   - finance_test.json

2. 实现评分器
   - 关键词匹配
   - LLM-as-Judge

3. 运行评估
   - 测试 Agent 表现
```

### 第六阶段：完善优化（2-3天）

```
1. 添加中间件
   - 日志记录
   - 性能监控

2. 错误处理
   - API 调用失败
   - 数据格式错误

3. 文档编写
   - README
   - API 文档
```

---

## 6. 预期产出

### 6.1 功能产出

```
✅ 一个能回答金融问题的 Agent 系统
✅ 4 个自定义工具
✅ 3 个协作的 Agent
✅ 记忆系统（短期 + 长期）
✅ 评估系统 + 测试数据集
✅ 完整的项目代码
```

### 6.2 学习产出

```
✅ 掌握 picoagents 框架核心模块
✅ 理解 Agent 设计模式
✅ 学会工具开发
✅ 学会多 Agent 编排
✅ 学会评估系统设计
✅ 掌握 Python 异步编程
✅ 了解金融领域知识
```

---

## 7. 风险与注意事项

### 7.1 技术风险

| 风险 | 应对方案 |
|------|---------|
| API 调用失败 | 添加重试机制 + 降级方案 |
| 数据格式错误 | 添加数据校验 + 异常处理 |
| Token 超限 | 使用上下文压缩 (Compaction) |
| 响应超时 | 设置超时 + 取消令牌 |

### 7.2 学习风险

| 风险 | 应对方案 |
|------|---------|
| 信息过载 | 分阶段学习，每阶段只关注一个模块 |
| 调试困难 | 先用简单示例测试，再组合 |
| 概念混淆 | 画图理解数据流 |

---

## 8. 扩展方向（可选）

```
第二阶段扩展：
├── Web UI（Vue + TypeScript）
├── 数据库存储（SQLite/PostgreSQL）
├── 用户认证系统
├── 实时数据推送（WebSocket）
└── 部署上线（Docker）

功能扩展：
├── 多股票对比分析
├── 行业分析报告
├── 风险评估模型
├── 投资组合建议
└── 定时任务（每日报告）
```

---

*文档版本：v1.0*
*创建日期：2026-07-11*
*作者：MiMoCode*
