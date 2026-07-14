# SQL Loop 内核设计

## 定位

SQL Loop 只处理“必须依赖前序结果才能完成”的多步骤只读分析。若现有
`QueryPlanner` 能生成一个受控 `QueryPlan`，必须继续走单轮
`SqlAgentService`，不能因为问题措辞较长就启动 Loop。

Loop 不等于跨表 Join。跨表仍必须由版本化 `RelationCatalog` 和受控
`JoinPlanner` 根据登记关系生成，Loop 不允许模型提供表名、Join 条件或 SQL。

## 启动顺序

```text
认证 Principal
→ 意图解析和最小必要澄清
→ 尝试单个 QueryPlan
→ CapabilityRouter
    → single_query：现有单轮 Service
    → loop：TaskPlanner
    → needs_clarification / unsupported：直接结束
→ LoopPlanValidator 完整预检
→ SqlAgentLoop 顺序执行
```

## 组件职责

| 组件 | 负责 | 不负责 |
|---|---|---|
| `contracts.py` | 目标、步骤、输出、绑定和状态契约 | 执行 SQL |
| `policies.py` | 步骤、查询、模型、重试、行数、字节和截止时间预算 | 接受客户端覆盖预算 |
| `routing.py` | 优先单条 SQL，仅在结果依赖时路由 Loop | 理解自然语言 |
| `planning.py` | TaskPlanner 接口、模型调用用量和目标一致性 | 权限和 SQL 安全 |
| `bank_task_planner.py` | Qwen封闭模式提取与银行步骤模板 | 生成SQL或标准编码 |
| `plan_validator.py` | 目录版本、依赖图、查询意图、类型和单位预检 | 数据库访问 |
| `scheduler.py` | 按拓扑顺序选择依赖已成功的步骤 | 并行执行 |
| `result_store.py` | 当前请求的类型化中间结果和安全引用 | 跨用户缓存 |
| `result_verifier.py` | 空结果、截断、总体数量和数据日期检查 | 猜测业务答案 |
| `step_executor.py` | 查询网关调用和受控本地计算 | 执行模型代码 |
| `engine.py` | 状态流转、步骤 Trace、重试、预算和终止 | 从自然语言生成计划 |

## 受控业务动作

```text
QUERY
RATIO
DIFFERENCE
AVERAGE
FILTER_BY_THRESHOLD
RANK
COUNT
ANSWER
```

- `RATIO`：同单位标量相除并乘100，分母为0立即失败。
- `DIFFERENCE`：同单位标量执行 `left - right`。
- `AVERAGE`：只接受类型化数值列。
- `FILTER_BY_THRESHOLD`：只接受枚举比较操作符。
- `RANK`：仅接受已解析的最高/最低方向，并使用业务 `RANK` 并列语义。
- `COUNT`：统计前序完整结果集行数。
- `ANSWER`：默认使用确定性证据格式化，不把原始结果行发送给模型。

## 中间结果

每次 `SqlAgentLoop.run()` 都创建一个新的 `ResultStore`，绑定：

- 根 `trace_id`；
- 当前 `user_id`；
- 当前 `catalog_version`；
- 当前 `ExecutionPlan`；
- 服务端 `LoopPolicy`。

结果不可覆盖，不跨请求共享。字段必须和步骤声明的 `StepOutputSpec` 完全一致，
数值统一为 `Decimal`，日期统一为 `date`。字段绑定传递的是类型化值，不是 SQL
片段。

第一版查询步骤不能消费前序动态值。需要依赖计算时，优先查询授权范围内的小型
完整集合，再通过本地受控操作处理。未来如增加动态查询绑定，必须新增显式
`QueryBindingTarget` 和服务端 Binder，不能复用自由字符串拼 SQL。

## 权限与审计

- 每个 `QUERY` 都重新经过 `QueryPlanner → SqlGenerator → PermissionGateway`。
- 根 Trace 用于整次 Loop，步骤 Trace 用于每次权限决策和数据库审计。
- `Principal` 只进入 Engine 和权限网关，不传给 TaskPlanner。
- 权限拒绝、SQL 策略拒绝和审计不可用均 fail closed。
- 默认状态快照只保存计数和错误码，不保存结果行。

## 第一版预算

```text
最多步骤                 6
最多不同查询步骤         2
最多数据库尝试           3
整次数据库重试           1
最多模型调用             3
最多模型 Schema 修复     1
最多重规划               1
单查询最大行数           200
中间结果总字节           1,000,000
Loop 截止时间            10秒
```

## 终止状态

```text
completed
needs_clarification
denied
failed
limit_exceeded
```

- 权限拒绝不重试。
- 业务歧义只追问，不修改查询条件重试。
- 临时数据库故障整次最多重试一次。
- 空结果不自动放宽机构、指标或时间条件。
- 截断结果默认不能作为完整业务答案。
- 达到时间、数据库次数或结果字节预算立即终止。

## 当前集成边界

当前已接入 `POST /api/sql-agent/loop/query`，首批开放三个已审核模式：

1. 两指标占比；
2. 两机构同指标差额；
3. 高于/低于同日全省均值的机构计数。

Qwen只输出封闭模式和自然语言提及，服务端负责语义解析、步骤图、SQL、权限和
执行。以下仍属于后续扩展，不在内核中伪实现：

1. 自动把现有单轮入口路由到 Loop；
2. 跨表 `RelationCatalog + JoinPlanner`；
3. 经审核的动态查询绑定；
4. 更多银行复杂分析模板；
5. Loop 专用审计父子 Trace 查询页面。

这些组件接入后仍必须复用本目录的契约、预算、预检和 Engine，不能直接调用
底层执行器。
