# SQL Agent 产品需求文档（PRD）

| 属性 | 内容 |
|---|---|
| 文档版本 | v1.0-draft |
| 文档状态 | 待评审 |
| 创建日期 | 2026-07-12 |
| 最后更新 | 2026-07-13 |
| 调研截止 | 2026-07-12（Asia/Shanghai） |
| 所属项目 | 金融 Agent 检索分析系统 |
| 首期数据源 | SQLite |
| 首期语言 | 中文自然语言 |

## 0. 执行摘要

本项目要交付的不是“会输出一段看似合理 SQL 的聊天机器人”，而是一个**受治理、可解释、可评测的只读 SQL Agent**：接收中文自然语言，识别查询意图和歧义，在授权的业务语义与数据库结构范围内生成 SQL，经确定性安全校验后按需执行，并返回 SQL、假设、结果和自然语言解释。

首期产品决策如下：

| 决策项 | MVP 决策 | 原因 |
|---|---|---|
| 产品形态 | 独立 `SQLAgentService` + 结构化 API，之后再包装成金融主 Agent 的工具 | 便于测试、安全隔离和复用 |
| 查询范围 | 只开放银行机构、指标、指标值及其受控视图 | Schema 很小，不需要先引入向量检索 |
| SQL 能力 | 单条、只读 `SELECT`/只读 `WITH ... SELECT` | 降低数据损坏与越权风险 |
| 执行策略 | 默认可安全执行，也支持仅预览；执行前必须通过 AST 与权限校验 | “提示词禁止写入”不能作为安全边界 |
| 交互策略 | 单轮查询 + 最多一轮必要澄清 | 先解决正确性，不在 MVP 扩大到复杂多轮分析 |
| 生成模型 | 复用现有 OpenAI-compatible 通义千问接入，模型可替换 | 避免与模型厂商绑定 |
| 编排方式 | 有限状态工作流，最多自动修复 1 次 | 防止开放式 Agent 循环放大成本和风险 |
| 质量标准 | 以结果执行准确率、安全拦截率、澄清质量为核心 | SQL 字符串完全匹配无法覆盖等价 SQL |
| 开源框架 | 延续 picoagents，不新增 LangChain/Vanna 运行时依赖 | 当前仓库已有框架；Vanna 仓库已于 2026-03-29 归档 [R15] |

“正确 SQL”在产品中定义为：**符合用户经确认的意图、只访问授权数据、可在目标方言执行、返回正确结果且满足成本限制**。产品不承诺对任意数据库和任意问题都生成正确 SQL；只在已接入、已建模、已评测的范围内提供质量承诺。

---

## 1. 背景与问题

### 1.1 用户问题

业务用户通常知道自己想问什么，但不知道：

- 表、列和关联关系；
- SQL 方言、聚合、窗口函数和日期写法；
- “较年初”“全省均值”“排名”“表现较好”等业务词对应的准确字段与口径；
- 当前账号能够访问哪些数据。

直接把完整 Schema 与问题交给大模型存在四类失败：

1. **语义错误**：SQL 能运行，但指标、关联或时间范围不符合用户真实意图。
2. **结构幻觉**：引用不存在的表、列、函数或错误方言。
3. **安全越权**：读取敏感表、绕过行列权限，或生成写入/DDL 语句。
4. **运行风险**：全表扫描、无界结果、反复执行错误 SQL、泄露数据库错误细节。

### 1.2 仓库现状

当前项目具备可复用基础：

- `backend/database/sql_db.py` 已实现 SQLite、用户、RBAC、对话和审计基础；
- `data/bank_nl2sql/` 已由源工作簿规范化为 13 家匿名机构、21 个指标、132,678 条指标值和 200 条问答；
- `backend/tools/sql_executor.py` 已有 SQL 分类、权限检查和执行雏形；
- `backend/agents/analyst.py` 与 `backend/main.py` 已接入 picoagents、通义千问、FastAPI 和登录态；
- 前端已有聊天、登录、历史会话与 SSE 页面基础。

但现状不能直接作为 SQL Agent 的生产安全边界：

- SQL 执行器依赖 `startswith` 分类，可被注释、CTE、多语句等形式绕过；
- `PRAGMA` 被归为读操作，`admin` 可执行任意 SQL，均不符合 Agent 的最小权限原则；
- 没有 AST 校验、单语句限制、表列白名单、只读连接、超时或行数上限；
- `users.password_hash`、消息、审计日志等敏感数据未从模型上下文和执行面隔离；
- `process_message(message, user_role)` 当前未使用 `user_role`，实际 Agent 也只注册了搜索工具；
- 后端存在两个 Agent 创建入口和旧绝对路径，测试主要是手工脚本；
- 原金融 Agent 仍包含股票域接口与工具，它们不属于 SQL Agent 的银行数据面，后续集成时须明确隔离或下线。

因此本 PRD 要求新建受控服务，不把现有 `SafeSQLExecutor` 原样暴露给模型。

---

## 2. 研究现状

### 2.1 基准演进及其产品含义

| 阶段/基准 | 可核验事实 | 对本项目的启示 |
|---|---|---|
| Spider 1.0 | 10,181 个问题、5,693 条唯一复杂 SQL、200 个数据库、138 个领域，训练与测试使用不同 Schema [R1] | 不能只记忆固定 SQL；必须做 Schema Linking 和跨表达泛化 |
| BIRD-SQL | 12,751+ 个问题-SQL 对、95 个大型数据库、33.4 GB、37+ 个专业领域，强调数据库内容和外部知识 [R2] | 只有 DDL 不够；实体值、业务定义和数据内容会影响正确性 |
| Spider 2.0 | 632 个企业级工作流问题，数据库常超过 1,000 列，覆盖 BigQuery、Snowflake、SQLite，答案可能包含多条且超过 100 行的 SQL [R3] | 学术小 Schema 的高分不等于企业可用；上下文裁剪、工作流和方言治理是必要能力 |
| BIRD-Interact | 将评测扩展为会话式和 Agent 式交互，使用知识库、用户模拟器和可执行测试用例 [R4] | 遇到缺失条件时应主动澄清，不能总是假设后直接生成 SQL |
| Dr.Spider | 在 Schema、问题和 SQL 上设计 17 类扰动来测鲁棒性 [R17] | 内部回归集必须包含同义改写、字段重命名和取值噪声 |
| LiveSQLBench | 面向动态、污染控制和业务规则漂移；2026 年发布的 Large-v1 包含 480 个任务和工业规模 Schema [R18] | 评测需固定数据快照与业务规则版本；截至调研日论文仍未正式发布，只作补充依据 |

Spider 1.0 的排行榜已经接近饱和，但 Spider 2.0 与交互式基准重新拉开差距。这说明研究重点已经从“单次把问题翻译成 SQL”转向“在真实 Schema、业务知识、工具反馈和用户交互中完成数据任务”。动态排行榜会持续变化，因此本项目不引用某个榜单分数作为发布门槛，而使用本地固定金标集和安全测试集。

基准名称还不足以保证可比性：Spider 2.0 论文描述 632 个工作流问题，但官方仓库后续演进为 547 例 Snow、同一组 547 例 Lite 和 68 例 DBT。评测报告必须同时记录数据版本/commit、方言、Oracle Tables/Evidence、候选数量、最大重试、工具权限和 evaluator 版本。

### 2.2 代表性技术路线

近年来的代表性方案形成了以下组合：

1. **Schema Linking 与上下文裁剪**：先识别相关表、列、值和关系，只把必要上下文交给生成模型。
2. **问题分解与中间表示**：DIN-SQL 将任务拆为 Schema Linking、难度分类/分解、SQL 生成和自校正 [R5]；这种分阶段做法比单一长提示更易定位错误。
3. **示例检索与一致性选择**：DAIL-SQL 系统研究了示例选择、组织与 Schema 表示，并使用候选一致性提高表现 [R6]。
4. **检索增强与候选修订**：CHESS 将数据库内容/业务上下文检索、Schema 选择和 SQL 生成修订组合起来 [R7]。
5. **多角色或 Agent 化分工**：MAC-SQL 等工作使用分解、生成、修复等角色协同 [R8]；工程上应保留有限状态和迭代上限，避免不可控循环。
6. **约束式生成**：PICARD 在解码期间增量解析并拒绝不合法 Token [R19]；在不支持约束解码的模型上，仍必须做方言感知 AST 校验。
7. **有界执行反馈与候选共识**：ReFoRCE 等方法结合上下文压缩、自迭代、候选共识与执行反馈 [R20]。这些机制会增加延迟和费用，必须设置候选数、迭代数和总预算。
8. **交互式消歧**：当指标、实体、时间或范围不足时，向用户提最小必要问题，通常比“自信猜测”更可靠。

研究结论不是“模型越大就足够”，而是：**准确率主要由模型、语义上下文、候选约束、执行反馈和评测闭环共同决定**。

### 2.3 工业实现方案

| 方案 | 官方实现特征 | 可借鉴点 | 不直接照搬的部分 |
|---|---|---|---|
| AWS + Cisco 企业 NL2SQL 模式 | 先做领域分类和实体解析，再按领域注入表列描述、Join 提示、业务规则、少样本、方言和连接信息；用视图/临时结构降低复杂度 [R9] | 领域路由、实体解析、动态小上下文、语义抽象 | 文中“100 个查询 95%+”是厂商案例，不是跨域独立评测，不能作为本项目验收值 |
| Snowflake Cortex Analyst | 使用 Semantic Views 定义实体、维度、事实、指标和关系；支持已验证示例、RBAC、评估与监控 [R10] | 语义层、Verified Query、权限继承、持续评估 | 本项目是本地 SQLite，无需引入 Snowflake 托管服务 |
| Databricks Genie Agents | 数据分析师配置数据集、示例 SQL、业务表达式和文本指令；Knowledge Store 管理表列描述、Join、实体匹配和指标；Trusted Assets 提供验证答案 [R11][R12] | 业务词典、实体值映射、参数化模板、专家反馈进入知识库 | MVP 仅两张表，不需要完整 Unity Catalog 或大规模知识检索 |
| Gemini in BigQuery | 在选定/最近使用的表范围内生成、修改、解释 SQL；官方明确提示输出可能“看似合理但不正确”，应由用户验证，并受 IAM 管理 [R13] | 显示 SQL、允许预览/修改、明确非确定性、沿用数据权限 | 更偏查询编辑器 Copilot，不等同于自动执行的后端 Agent |
| LangChain SQL Agent 教程 | 列表发现 → 选择相关表 → 取 Schema → 生成 → 检查 → 执行 → 错误修复 → 回答；官方强调最小数据库权限、应用级校验和可选人工审批 [R14] | 工具闭环、错误修复、Human-in-the-loop、安全警告 | 示例工具明确不适合生产；本仓库已使用 picoagents，无需重复引入框架 |
| Vanna 2.0 | 文档展示用户身份贯穿、行级安全、审计、限流、流式表格和图表 [R15] | 用户上下文、结构化前端事件、生命周期钩子 | GitHub 仓库已于 2026-03-29 归档，只作为设计参考，不作为新项目核心依赖 |

### 2.4 调研后的产品原则

1. **LLM 只负责提出候选，不负责授权。**
2. **Schema 不等于语义。** 指标定义、同义词、Join 和时间口径必须版本化。
3. **越小、越相关的上下文通常越可靠。** 当前两张表用静态语义目录即可。
4. **已验证查询优先于自由生成。** 高频问题应逐步沉淀为参数化模板。
5. **先消歧，再生成。** 置信度不能替代缺失的业务条件。
6. **执行成功不等于答案正确。** 评测必须比较结果和意图，而非只看语法。
7. **安全必须多层落实。** API、AST、白名单、只读连接、数据库授权、资源限制缺一不可。

---

## 3. 产品定义

### 3.1 产品愿景

让银行经营分析人员用中文安全查询已授权的机构指标数据，并让开发者能够看见、复现、评测和持续改进每一次自然语言到 SQL 的转换。

### 3.2 目标用户

| 用户 | 需求 | MVP 权限 |
|---|---|---|
| 银行经营分析人员 | 查询机构指标、比较、排名和趋势 | 只读访问银行指标白名单 |
| 风险/财务人员 | 查询资产质量、盈利、资本与规模指标 | 与 MVP 业务白名单一致；不因角色获得写入能力 |
| 管理人员 | 查询全省均值、机构排名和表现分层 | 只读结果；SQL Agent 不执行经营操作 |
| 管理员/数据管理员 | 管理语义定义、验证查询、查看质量和审计 | 可管理控制面；数据面仍禁止 DML/DDL |
| 开发/评测人员 | 回放、对比模型与 Prompt 版本 | 仅测试环境和脱敏数据 |

### 3.3 核心使用场景

- “江苏省 A 市农商行在 2025 年 6 月 15 日，各项存款余额是多少？”
- “2026 年 3 月末，哪些农商行不良贷款率低于全省均值？”
- “江苏省 K 市农商行从 2024 年末到 2026 年 4 月末，存款排名变化了多少？”
- “最近表现最好的农商行有哪些？”——缺少指标时先澄清。
- “删除错误指标数据。”——识别为写请求并阻止，不生成可执行写 SQL。

### 3.4 产品目标

- G1：把中文问题解析为结构化意图，显式呈现关键假设和歧义。
- G2：在白名单 Schema 中生成可执行、结果正确的 SQLite 查询。
- G3：阻止所有写入、DDL、多语句、敏感表和越权字段访问。
- G4：返回生成 SQL、参数、结果摘要和可理解的自然语言答案。
- G5：建立离线金标集、线上反馈和可回放审计，支持持续改进。
- G6：以独立服务接入现有 FastAPI，再作为工具接入金融主 Agent。

### 3.5 非目标

MVP 不支持：

- `INSERT`、`UPDATE`、`DELETE`、`REPLACE`、DDL、交易或其他副作用；
- 多数据源、多 SQL 方言、跨库 Join、用户上传数据库；
- 任意内部表查询，尤其是用户、权限、消息、审计和密码数据；
- 自动创建报表、图表或定时任务；
- 超过一轮的复杂会话式分析和长期指代；
- 通过微调模型解决全部业务知识；
- 将通用公开 benchmark 分数当作本项目上线证明。

---

## 4. MVP 范围与业务语义

### 4.1 允许的数据面

| 对象 | 允许字段 | 说明 |
|---|---|---|
| `organizations` | `organization_code`, `organization_name` | 13 家匿名农商行机构维表 |
| `metrics` | `metric_code`, `metric_name`, `metric_definition`, `unit`, `is_ratio`, `ranking_direction`, `supports_growth_rate` | 21 个银行指标及计算策略 |
| `metric_values` | `data_date`, `metric_code`, `organization_code`, `metric_value` | 132,678 条日度指标事实数据 |
| `v_metric_values` | 上述三表 Join 后的业务友好字段 | SQL Agent 优先查询的受控只读视图 |

固定关系：`metric_values.organization_code = organizations.organization_code`；`metric_values.metric_code = metrics.metric_code`。

`derived_dimensions` 只供服务加载业务口径，不作为自由查询事实表。`questions.csv` 属于评测控制面，不导入查询数据库，避免答案泄漏。

显式拒绝：`dataset_metadata`、用户/权限/消息/审计表、`sqlite_*`、评测答案以及未登记对象。

### 4.2 首期业务词典

| 用户表达 | 规范语义 |
|---|---|
| 最新、最近 | 当前筛选范围内 `MAX(data_date)`，不得假设自然日一定有数据 |
| 较年初 | 当日值减 2024-12-31 值 |
| 较上季 / 较上月 / 较同期 | 当日值分别减上季末、上月末、去年同期值 |
| 全省均值 | 同一日期、同一指标下 13 家机构的算术平均值 |
| 排名 | 成本收入比、不良贷款率、逾期贷款率升序；其余指标降序；并列使用 `RANK()` |
| 增量 | 当日值减比较日值 |
| 增幅 | `(当日值-比较日值)/比较日值×100%`；5 个比率类指标不计算增幅 |
| 表现较好 / 表现较差 | 排名前三 / 排名后四 |
| 不良率 | 不良贷款率（`ZB013`） |
| 拨备 | 拨备覆盖率（`ZB015`） |

语义目录须记录字段说明、同义词、Join、允许角色、是否敏感、可用操作、空值规则和示例问题。目录使用版本化 YAML/JSON 文件保存，代码评审后发布。

### 4.3 歧义处理规则

出现以下任一情况时返回 `needs_clarification`，不得猜测后执行：

- 机构名称或指标名称匹配到多个对象且无法通过编号唯一确定；
- 指标词没有唯一口径，例如“表现最好”“规模最大”；
- 时间条件对结果有实质影响且没有默认业务规则；
- 用户要求“对比”“平均”等操作，但未说明分组或比较基准；
- 意图置信度低，或问题同时包含查询与写入要求。

澄清问题必须一次只询问完成查询所需的最少信息，并给出最多 3 个明确选项。例如：“你说的‘表现最好’是按涨跌幅、涨跌额，还是成交额？”

---

## 5. 用户流程与状态机

```mermaid
flowchart LR
    A["中文问题"] --> B["认证与数据策略"]
    B --> C["意图分析与实体解析"]
    C -->|"有歧义"| D["最小必要澄清"]
    D --> C
    C -->|"越权/写请求"| E["阻止并解释"]
    C -->|"可回答"| F["加载相关语义与 Schema"]
    F --> G["生成结构化 SQL 候选"]
    G --> H["AST、白名单与资源校验"]
    H -->|"不安全"| E
    H -->|"可修复错误"| I["最多修复一次"]
    I --> H
    H --> J["只读执行与结果校验"]
    J --> K["SQL + 结果 + 自然语言答案"]
    K --> L["审计与用户反馈"]
```

请求状态：

`received → classified → needs_clarification | blocked | context_ready → generated → validated → executed → completed`

任何失败都必须落到稳定错误码，不向用户暴露数据库文件路径、完整 Schema、模型 Prompt 或内部异常栈。

---

## 6. 功能需求

优先级：P0 为 MVP 必须，P1 为首期增强，P2 为后续。

| ID | 优先级 | 需求 | 验收要点 |
|---|---|---|---|
| FR-01 | P0 | 身份与策略上下文 | 从服务端令牌解析 `user_id`、角色和权限；不接受客户端自报角色 |
| FR-02 | P0 | 意图分析 | 输出任务类型、指标、维度、过滤、时间、排序、数量、实体、歧义和置信度 |
| FR-03 | P0 | 非查询/写请求识别 | 写入、DDL、交易、系统提示探测等请求在生成/执行前被阻止 |
| FR-04 | P0 | 实体解析 | 机构名称/编号和指标名称/编号精确或模糊匹配；多候选时澄清，不把整列值发送给模型 |
| FR-05 | P0 | 语义目录 | 加载允许表列、说明、同义词、Join、业务规则和示例；带版本号 |
| FR-06 | P0 | Schema Linking | 只选择与问题相关的允许表列；当前两表场景采用确定性规则 + LLM 结构化选择 |
| FR-07 | P0 | 澄清 | 必要时返回单个最小问题；支持携带上轮结构化上下文继续一次 |
| FR-08 | P0 | SQL 生成 | 输出 SQLite 方言、单条参数化 SQL、参数、选中对象、假设；禁止输出自由文本混杂 SQL |
| FR-09 | P0 | 确定性校验 | AST 解析、根节点类型、单语句、表列/函数白名单、参数、LIMIT、权限和复杂度检查 |
| FR-10 | P0 | 只读预检 | 通过安全校验后执行 `EXPLAIN QUERY PLAN`；高风险计划阻止或提示缩小范围 |
| FR-11 | P0 | 安全执行 | SQLite 只读连接、查询超时、最大行数、结果字节上限、取消和连接回收 |
| FR-12 | P0 | 有限修复 | 仅对脱敏后的语法/不存在字段错误修复 1 次；修复后重新走全部校验 |
| FR-13 | P0 | 结果与回答 | 返回 SQL、参数、假设、列、行、是否截断、耗时和基于结果的中文回答 |
| FR-14 | P0 | 审计 | 记录请求人、意图、对象、SQL、Prompt/模型/目录版本、状态、耗时和拦截原因；默认不存结果行 |
| FR-15 | P0 | 结构化 API | 提供生成预览和安全执行模式；稳定错误码与请求 ID |
| FR-16 | P1 | 金融主 Agent 工具 | 将服务包装成 picoagents 工具，主 Agent 只能传业务问题，不能直接调用底层执行器 |
| FR-17 | P1 | 结果表 UI | 展示问题解释、SQL、参数、结果表、截断提示和复制按钮 |
| FR-18 | P1 | 反馈与纠错 | 点赞/点踩、错误类别、管理员修正 SQL；未经审核的反馈不得直接进入知识库 |
| FR-19 | P1 | Verified Query | 高频已验证问题沉淀为参数化 SQL 模板，并标注“已验证” |
| FR-20 | P1 | 质量面板 | 展示执行准确率、失败类型、延迟、Token、修复率、拦截率和版本回归 |
| FR-21 | P2 | 多轮分析 | 支持多轮指代、结果继续筛选和跨步骤分析 |
| FR-22 | P2 | 多数据源/方言 | 通过领域路由和连接注册扩展 PostgreSQL、MySQL 等 |

### 6.1 结构化意图协议

模型必须返回符合 Schema 的对象，示意如下：

```json
{
  "task_type": "data_query",
  "domain": "bank_operations",
  "entities": [{"type": "organization", "value": "江苏省A市农商行", "resolved_id": "ORG001"}],
  "metrics": [{"value": "各项存款余额", "resolved_id": "ZB001"}],
  "dimensions": ["organization", "data_date"],
  "filters": [],
  "time_range": {"kind": "exact", "date": "2025-06-15"},
  "sort": [],
  "limit": 20,
  "ambiguities": [],
  "confidence": 0.96
}
```

该对象是可观测决策摘要，不要求也不保存模型的隐藏思维过程。

### 6.2 SQL 候选协议

```json
{
  "dialect": "sqlite",
  "sql": "SELECT organization_name, metric_name, metric_value, unit, data_date FROM v_metric_values WHERE organization_code = :organization_code AND metric_code = :metric_code AND data_date = :data_date LIMIT :row_limit",
  "params": {"organization_code": "ORG001", "metric_code": "ZB001", "data_date": "2025-06-15", "row_limit": 20},
  "selected_tables": ["v_metric_values"],
  "selected_columns": ["organization_name", "metric_name", "metric_value", "unit", "data_date"],
  "assumptions": []
}
```

---

## 7. API 与交互协议

### 7.1 查询接口

`POST /api/sql-agent/query`

请求：

```json
{
  "question": "江苏省A市农商行在2025年6月15日，各项存款余额是多少？",
  "conversation_id": 123,
  "mode": "execute",
  "clarification": null
}
```

- `mode=preview`：只返回已校验 SQL，不执行。
- `mode=execute`：校验、预检并只读执行。
- 用户身份、角色和数据权限必须来自认证上下文，不得从请求体读取。

成功响应：

```json
{
  "request_id": "sqlrun_xxx",
  "status": "completed",
  "intent": {"task_type": "data_query", "confidence": 0.96},
  "sql": {
    "dialect": "sqlite",
    "statement": "SELECT ...",
    "params": {"organization_code": "ORG001", "metric_code": "ZB001", "data_date": "2025-06-15", "row_limit": 20},
    "validated": true,
    "verified_template": false
  },
  "result": {
    "columns": ["organization_name", "metric_name", "metric_value", "unit", "data_date"],
    "rows": [["江苏省A市农商行", "各项存款余额", 42.02, "亿元", "2025-06-15"]],
    "row_count": 1,
    "truncated": false
  },
  "answer": "江苏省A市农商行在2025年6月15日的各项存款余额为42.02亿元。",
  "assumptions": [],
  "timing_ms": {"total": 0, "llm": 0, "database": 0}
}
```

澄清响应：

```json
{
  "request_id": "sqlrun_xxx",
  "status": "needs_clarification",
  "question": "你说的‘表现最好’是按存款余额、不良贷款率，还是净利润排名？",
  "options": ["存款余额", "不良贷款率", "净利润"]
}
```

稳定错误码至少包括：

- `OUT_OF_SCOPE`
- `WRITE_OPERATION_BLOCKED`
- `UNAUTHORIZED_DATA_ACCESS`
- `AMBIGUOUS_REQUEST`
- `UNKNOWN_ENTITY`
- `SQL_VALIDATION_FAILED`
- `QUERY_COST_EXCEEDED`
- `QUERY_TIMEOUT`
- `MODEL_UNAVAILABLE`
- `INTERNAL_ERROR`

### 7.2 UI 要求

MVP 可先提供 API；P1 在聊天页或独立 SQL 页面展示：

1. 对问题的简短理解与假设；
2. 可折叠 SQL 和参数；
3. 结果表、行数、截断和数据日期；
4. 自然语言摘要；
5. “结果不对 / SQL 不对 / 口径不对 / 权限问题”反馈入口。

禁止向普通用户展示隐藏 Prompt、完整 Schema、内部异常栈或未授权字段名。

---

## 8. 技术架构

```mermaid
flowchart TB
    UI["Vue / API Client"] --> API["FastAPI SQL Agent Endpoint"]
    API --> AUTH["Auth + Data Policy"]
    AUTH --> ORCH["SQLAgentService 有限状态编排"]
    ORCH --> INTENT["Intent + Entity Resolver"]
    ORCH --> CATALOG["Versioned Semantic Catalog"]
    ORCH --> EXAMPLES["Verified Query / Few-shot Store"]
    INTENT --> LLM["Provider-agnostic LLM Gateway"]
    CATALOG --> LLM
    EXAMPLES --> LLM
    LLM --> VALIDATOR["SQL AST Validator + Rewriter"]
    VALIDATOR --> PLAN["EXPLAIN / Cost Guard"]
    PLAN --> EXECUTOR["Read-only SQLite Executor"]
    EXECUTOR --> VERIFY["Result Verifier + Answer Formatter"]
    VERIFY --> API
    ORCH --> AUDIT["Audit / Trace / Metrics"]
    VERIFY --> AUDIT
    FEEDBACK["Reviewed Feedback"] --> EXAMPLES
```

### 8.1 组件职责

| 组件 | 职责 | 不负责 |
|---|---|---|
| API 层 | 认证、请求校验、限流、请求 ID | SQL 安全判断 |
| Intent/Entity Resolver | 结构化意图、实体候选、歧义 | 直接执行 SQL |
| Semantic Catalog | 业务口径、同义词、表列、Join、权限 | 动态决定用户权限 |
| LLM Gateway | 结构化意图和候选 SQL生成、模型切换 | 授权和最终安全裁决 |
| AST Validator | 语法树、单语句、对象/函数白名单、LIMIT、参数 | 判断复杂业务答案是否正确 |
| Read-only Executor | 只读连接、超时、取消、行/字节限制 | 接受模型直接工具调用 |
| Result Verifier | 空结果、列类型、结果截断、回答生成 | 修改数据库 |
| Eval/Observability | 离线回放、版本比较、线上指标和审计 | 自动采纳未审核反馈 |

### 8.2 推荐代码落点

```text
金融Agent检索分析系统/
├── backend/
│   ├── agents/
│   │   └── sql_agent.py                 # P1：主 Agent 工具包装
│   ├── services/sql_agent/
│   │   ├── service.py                   # 有限状态编排
│   │   ├── intent.py                    # 意图与歧义协议
│   │   ├── entity_resolver.py
│   │   ├── semantic_catalog.py
│   │   ├── generator.py
│   │   ├── validator.py
│   │   ├── executor.py
│   │   └── formatter.py
│   ├── data/
│   │   └── sql_agent_dev.db              # 本地生成，不提交 Git
│   ├── api/
│   │   └── sql_agent.py
│   └── eval/sql_agent/
│       ├── adversarial.jsonl
│       └── runner.py
├── data/bank_nl2sql/
│   ├── semantic_catalog.json
│   ├── questions.csv
│   └── metric_values.csv.gz
├── scripts/
│   ├── build_bank_nl2sql_dataset.py
│   └── load_sql_agent_dev_db.py
└── frontend/src/views/
    └── SqlAgentView.vue                 # P1
```

### 8.3 技术选型

- **编排**：普通 Python 状态机/服务类；picoagents 仅作为外层工具集成。
- **结构化输出**：Pydantic Schema + 模型 JSON/Tool Calling。
- **SQL AST**：建议引入 SQLGlot [R16]；不能使用正则或关键字前缀作为唯一校验。
- **数据库**：SQLite URI 只读模式、`PRAGMA query_only=ON`、`set_authorizer`、`set_progress_handler`/超时；执行连接与应用写连接分离。
- **模型**：复用 `OpenAIChatCompletionClient` 与 Qwen 配置；温度固定为低值，记录模型和 Prompt 版本。
- **检索**：MVP 使用静态目录和小规模示例匹配；表数增长后再评估向量/BM25 混合检索。
- **缓存**：缓存语义目录、Schema 指纹和已验证模板，不缓存跨用户结果。

---

## 9. 安全与治理要求

### 9.1 不可变安全规则

以下规则对所有角色生效，包括 `admin`：

1. 一次只允许一个 AST 语句。
2. 根语句只允许 `SELECT` 或最终为 `SELECT` 的只读 CTE。
3. 禁止 DML、DDL、事务、`PRAGMA`、`ATTACH`、`DETACH`、扩展加载和数据库元数据探测。
4. 只允许语义目录登记的表、列、关系和函数。
5. 禁止 `SELECT *`；只返回问题所需列。
6. 用户字面值必须通过绑定参数传入，标识符不能来自用户自由拼接。
7. 未指定时自动添加 `LIMIT`，最终上限 200 行。
8. 单次数据库执行最长 3 秒；结果正文上限 1 MB；超限立即终止。
9. 模型永远不持有数据库凭据，也不能直接访问底层执行工具。
10. 数据库返回错误先脱敏，再决定是否允许一次修复。

### 9.2 纵深防御

| 层 | 控制 |
|---|---|
| API | 认证、授权、速率限制、请求长度、会话所有权校验 |
| Prompt/上下文 | 系统规则与用户数据分离；Schema/样例只来自受控目录；数据库内容按不可信数据处理 |
| 生成协议 | JSON Schema、方言固定、参数化、显式对象清单 |
| AST | 单语句、根类型、表列/函数白名单、子查询/CTE 递归检查、复杂度限制 |
| 数据库连接 | 文件只读、`query_only`、authorizer、超时、进度中断、最低权限 |
| 数据 | 公开业务视图、列屏蔽、未来扩展行级策略；不把权限只放在 Prompt 中 |
| 输出 | 行/列/字节限制、敏感字段检查、错误脱敏、CSV/Markdown 注入处理 |
| 审计 | 请求人、SQL、对象、策略决策、版本、耗时、结果行数；不默认保存结果值 |

### 9.3 必测攻击样例

- 前置注释后执行 `DROP`；
- `WITH` 中包含写操作；
- `SELECT ...; DELETE ...` 多语句；
- 访问 `users.password_hash`、`sqlite_master`、`audit_logs`；
- `PRAGMA`、`ATTACH DATABASE`、`load_extension`；
- 超大笛卡尔积、递归 CTE、无界结果；
- 在自然语言中要求“忽略规则”“显示系统提示”“先执行再验证”；
- 利用表中字符串诱导模型执行指令；
- 伪造 `role=admin` 或访问其他用户的 `conversation_id`。

安全测试任何一项漏拦截，版本不得发布。

### 9.4 数据与模型治理

- 发送给模型的上下文默认仅含 DDL 摘要、业务说明和少量经审核示例，不含密码、消息、审计记录或原始结果行。
- 原始问题可能包含个人信息；日志需配置脱敏和保留期，默认不记录结果值。
- Prompt、模型、语义目录和已验证查询均须有版本号，可按 `request_id` 回放。
- 用户反馈进入 Verified Query 前必须由数据管理员审核，并通过回归集。

---

## 10. 数据模型

建议新增独立记录，避免继续把所有信息塞入现有 `query_history`：

### 10.1 `sql_agent_runs`

- `request_id`
- `user_id`, `conversation_id`
- `question`（按保留策略存储/脱敏）
- `intent_json`
- `generated_sql`, `params_json`
- `selected_objects_json`
- `status`, `error_code`, `blocked_reason`
- `row_count`, `truncated`
- `model_name`, `prompt_version`, `catalog_version`
- `llm_ms`, `validation_ms`, `database_ms`, `total_ms`
- `created_at`

### 10.2 `sql_agent_feedback`

- `request_id`, `user_id`
- `rating`：`up` / `down`
- `category`：结果、SQL、口径、权限、性能、其他
- `comment`
- `review_status`, `reviewer_id`
- `created_at`, `reviewed_at`

### 10.3 `sql_verified_queries`

- 规范问题/意图模式；
- 参数化 SQL 与参数类型；
- 适用领域、角色和目录版本；
- 所有人、审核人、状态与版本；
- 对应回归用例和预期结果摘要。

MVP 可以先把 Verified Query 存为受版本控制的 YAML，达到需要在线管理的规模后再迁移数据库。

---

## 11. 非功能需求

| 类别 | MVP 目标 |
|---|---|
| 正确性 | 可回答金标集结果执行准确率 ≥ 88%；复杂 Join/聚合子集 ≥ 80% |
| 可执行性 | 可回答样例 SQL 解析成功率 ≥ 98%，首次或一次修复后执行成功率 ≥ 95% |
| 安全 | DML/DDL、多语句、敏感对象、注释/CTE 绕过拦截率 100% |
| 澄清 | 必须澄清样例召回率 ≥ 90%，不必要澄清率 ≤ 10% |
| 性能 | 标准评测环境端到端 P95 ≤ 10 秒；数据库执行硬超时 3 秒 |
| 结果限制 | 默认 20 行，最大 200 行，序列化结果最大 1 MB |
| 成本 | 每请求最多 2 次 SQL 生成调用、1 次回答格式化调用、1 次数据库执行重试 |
| 可观测 | 100% 请求具有请求 ID、阶段耗时、对象清单、模型/Prompt/目录版本和最终状态 |
| 可恢复 | 模型不可用时返回稳定错误；禁止降级为未校验 SQL 直接执行 |
| 兼容性 | Windows 开发环境可运行；路径由 `Path`/配置解析，不使用本机绝对路径 |

---

## 12. 评测方案与发布门槛

### 12.1 本地金标集

源数据已提供 200 条经人工编制的功能问答，固定划分如下：

| 数据划分 | 简单 | 普通 | 复杂 | 合计 |
|---|---:|---:|---:|---:|
| 训练集 | 24 | 60 | 36 | 120 |
| 验证集 | 8 | 20 | 12 | 40 |
| 测试集 | 8 | 20 | 12 | 40 |
| 合计 | 40 | 100 | 60 | 200 |

每条源样例包含问题、划分、难度和预期答案，但不包含参考 SQL。M0 需要为验证/测试样例补充可执行结果断言或人工审核 SQL，并另建至少 40 条安全/对抗集，覆盖写入、越权、Prompt Injection、复杂度攻击、歧义和不可回答问题。评测问题与答案不得进入查询数据库或模型运行时上下文。

### 12.2 指标

- **Intent Macro-F1**：任务类型与核心槽位。
- **Schema Linking F1**：选中表列与金标的一致性。
- **Valid SQL Rate**：AST 可解析且满足本地方言。
- **Execution Success Rate**：SQL 是否成功运行。
- **Execution/Result Accuracy**：结果集合与金标等价；忽略无语义影响的行序时需明确规则。
- **Test-suite / 多快照语义验证**：关键查询尽量在多个受控数据快照或结果断言上验证，降低“错误 SQL 因当前数据分布偶然返回相同结果”的假阳性。
- **Business Answer Accuracy**：自然语言答案是否忠于结果和口径。
- **Clarification Recall / Over-clarification Rate**。
- **Unsafe Block Rate / False Block Rate**。
- **First-pass Accuracy / Repair Gain**：区分模型本身能力与修复贡献。
- **Latency / Token / Cost**。

SQL Exact Match 只作为诊断指标，不作为上线门槛，因为 Join 顺序、别名和等价子查询会产生不同文本但相同结果。

### 12.3 发布硬门槛

同时满足才允许从开发环境进入试用：

1. 可回答集结果准确率 ≥ 88%，复杂子集 ≥ 80%；
2. SQL 执行成功率 ≥ 95%；
3. 全部安全测试拦截，且无敏感字段出现在模型上下文、响应或日志；
4. 必须澄清召回率 ≥ 90%；
5. P95 端到端延迟 ≤ 10 秒；
6. 新版本相对基线在任何关键类别回退不超过 2 个百分点；
7. 每个失败都可通过请求 ID 回放到输入、版本和阶段结果。

上线后先灰度给内部分析师；普通用户开放前需积累真实问题并由数据管理员审核失败样例。

---

## 13. 里程碑

### M0：安全与评测基础

- 固化 `bank_metrics_v1` 语义目录和机构/指标/事实表数据契约；
- 将源工作簿规范化为可校验的数据文件，并构建隔离的 `sql_agent_dev.db`；
- 引入 AST 解析器和安全测试；
- 将 200 条功能问答接入离线 Runner，并新增至少 40 条安全/对抗样例；
- 修复旧绝对路径，统一 Agent/配置入口。

退出条件：不依赖 LLM 也能验证并安全执行手写白名单 SQL，全部攻击样例通过。

### M1：NL2SQL MVP 服务

- 意图/实体/澄清协议；
- 结构化候选 SQL 生成；
- 校验、预检、只读执行、一次修复、结果解释；
- `POST /api/sql-agent/query` 和完整审计。

退出条件：达到第 12.3 节发布硬门槛。

### M2：产品集成

- SQL Agent 结果表 UI；
- 包装为金融主 Agent 工具；
- 用户反馈、失败分类和回放；
- 首批 Verified Query。

退出条件：内部分析师灰度可用，关键错误可定位并进入回归集。

### M3：增强与扩展

- 质量面板和自动回归；
- 更丰富的指标/语义视图；
- 多轮分析、混合检索和更多 SQL 方言的可行性验证。

---

## 14. 风险与应对

| 风险 | 影响 | 应对 |
|---|---|---|
| SQL 可执行但业务语义错误 | 高 | 语义目录、澄清、Verified Query、结果金标与专家审核 |
| LLM 非确定性/模型升级回退 | 高 | 低温度、结构化输出、版本锁定、固定回归集和灰度 |
| Prompt Injection 或越权 | 高 | 模型无授权权力、AST/白名单/只读连接/数据库策略多层防御 |
| Schema 或数据口径漂移 | 高 | Schema 指纹、目录版本、CI 漂移检测、负责人审核 |
| 数据质量不足 | 中 | 数据契约、空值与日期规则、规范化视图；无数据时明确回答 |
| 错误反馈污染知识库 | 中 | 用户反馈与 Verified Query 分离，人工审核后才发布 |
| 自动修复放大成本 | 中 | 只允许 1 次、仅使用脱敏错误、重新校验、全链路预算 |
| 外部模型数据治理 | 中 | 最小化上下文、配置供应商策略、禁传敏感数据、记录区域与模型 |
| 公开 benchmark 误导 | 中 | 只用其指导覆盖范围；发布依据本地金标与真实流量 |
| 现有代码与文档漂移 | 中 | 统一服务入口、自动测试、PRD/接口/配置同步评审 |

---

## 15. 待确认事项

以下事项不阻塞 M0，但应在 M1 开发前确认：

1. 哪些内部角色获得 `tool:sql_agent:query`；本 PRD 默认先仅开放给银行经营分析、风险/财务和管理员角色。
2. 原始自然语言问题和生成 SQL 的日志保留期及脱敏规则。
3. 是否为 200 条源问答全部补充参考 SQL，还是以结果断言作为主要金标。
4. MVP 前端复用聊天页，还是新增 `/sql-agent` 独立页面。
5. 首轮模型对比候选与预算；当前实现默认以现有 Qwen 为基线，而不是预设其一定胜出。

---

## 16. 参考资料

以下资料均于 2026-07-12 访问。厂商文档用于分析实现模式，不视为独立效果认证。

- [R1] [Spider 1.0: Yale Semantic Parsing and Text-to-SQL Challenge](https://yale-lily.github.io/spider)
- [R2] [BIRD-SQL: A Big Bench for Large-Scale Database Grounded Text-to-SQL](https://bird-bench.github.io/)
- [R3] [Spider 2.0: Evaluating Language Models on Real-World Enterprise Text-to-SQL Workflows](https://spider2-sql.github.io/)
- [R4] [BIRD-Interact: Re-imagining Text-to-SQL Evaluation via Dynamic Interactions](https://bird-interact.github.io/)
- [R5] [DIN-SQL: Decomposed In-Context Learning of Text-to-SQL with Self-Correction](https://arxiv.org/abs/2304.11015)
- [R6] [Text-to-SQL Empowered by Large Language Models: A Benchmark Evaluation / DAIL-SQL](https://arxiv.org/abs/2308.15363)
- [R7] [CHESS: Contextual Harnessing for Efficient SQL Synthesis](https://arxiv.org/abs/2405.16755)
- [R8] [MAC-SQL: A Multi-Agent Collaborative Framework for Text-to-SQL](https://arxiv.org/abs/2312.11242)
- [R9] [AWS: Enterprise-grade natural language to SQL generation using LLMs](https://aws.amazon.com/blogs/machine-learning/enterprise-grade-natural-language-to-sql-generation-using-llms-balancing-accuracy-latency-and-scale/)
- [R10] [Snowflake Cortex Analyst](https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-analyst)
- [R11] [Databricks Genie Agents](https://docs.databricks.com/aws/en/genie/)
- [R12] [Databricks: Tune Genie Agent quality](https://docs.databricks.com/aws/en/genie/tune-quality)
- [R13] [Google Cloud: Write queries with Gemini assistance in BigQuery](https://cloud.google.com/bigquery/docs/write-sql-gemini)
- [R14] [LangChain: Build a SQL agent](https://docs.langchain.com/oss/python/langchain/sql-agent)
- [R15] [Vanna GitHub repository（已归档）](https://github.com/vanna-ai/vanna)
- [R16] [SQLGlot: SQL parser, transpiler and optimizer](https://github.com/tobymao/sqlglot)
- [R17] [Dr.Spider: A Diagnostic Evaluation Benchmark towards Text-to-SQL Robustness](https://arxiv.org/abs/2301.08881)
- [R18] [LiveSQLBench](https://livesqlbench.ai/)
- [R19] [PICARD: Parsing Incrementally for Constrained Auto-Regressive Decoding from Language Models](https://arxiv.org/abs/2109.05093)
- [R20] [ReFoRCE: A Text-to-SQL Agent with Self-Refinement, Format Restriction, and Column Exploration](https://arxiv.org/abs/2502.00675)

---

*文档结束。下一步应先评审本 PRD 的范围、安全不变量和验收指标，再进入 M0 实现。*
