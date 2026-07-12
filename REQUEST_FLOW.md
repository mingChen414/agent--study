# 前端发问到后端推理的完整流程

## 一句话总结

```
前端 → _server.py (接收请求) → _execution.py (执行引擎) → _agent.py (Agent 推理循环) → _openai.py (调用 LLM)
```

---

## 完整调用链

```
┌─────────────────────────────────────────────────────────────────────────────┐
│  1. 前端发送问题                                                            │
│     POST /api/entities/{id}/run/stream                                     │
│     Body: { "messages": [{"role":"user","content":"你好"}] }               │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  2. _server.py 接收请求 (第 194-278 行)                                     │
│     @app.post("/api/entities/{entity_id}/run/stream")                      │
│     │                                                                      │
│     ├─ 从 registry 获取 Agent 对象                                          │
│     ├─ 创建 CancellationToken (用于取消)                                    │
│     └─ 调用 execution_engine.execute_agent_stream()                        │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  3. _execution.py 执行引擎 (第 33-117 行)                                   │
│     execute_agent_stream()                                                 │
│     │                                                                      │
│     ├─ 创建/获取会话 (SessionManager)                                       │
│     ├─ 将消息添加到 AgentContext                                             │
│     └─ 调用 agent.run_stream() 并流式返回事件                                │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  4. _agent.py Agent 核心循环 (第 182-500+ 行)                               │
│     run_stream()                                                           │
│     │                                                                      │
│     ├─ 4.1 准备消息 (系统提示 + 历史 + 用户输入)                              │
│     │      _prepare_llm_messages()                                         │
│     │                                                                      │
│     ├─ 4.2 while 循环 (最多 max_iterations 次)                              │
│     │      │                                                               │
│     │      ├─ 调用 LLM ──────────────────────────────────┐                │
│     │      │   model_client.create_stream(messages, tools)│                │
│     │      │                                             │                │
│     │      ├─ 收到 LLM 响应 ◄────────────────────────────┘                │
│     │      │                                                               │
│     │      ├─ 如果有 tool_calls:                                            │
│     │      │   ├─ 执行工具 _execute_tool_call()                            │
│     │      │   ├─ 将结果加入消息历史                                         │
│     │      │   └─ continue (继续循环)                                       │
│     │      │                                                               │
│     │      └─ 如果没有 tool_calls:                                          │
│     │          └─ break (退出循环)                                          │
│     │                                                                      │
│     └─ 返回 AgentResponse (包含所有消息和统计)                               │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  5. _openai.py 调用 OpenAI API                                              │
│     create_stream()                                                        │
│     │                                                                      │
│     ├─ 将消息转换为 OpenAI 格式                                              │
│     ├─ 调用 OpenAI SDK: client.chat.completions.create(stream=True)        │
│     └─ 流式返回 ChatCompletionChunk                                         │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 关键文件和行号

### 1. 接收请求: `_server.py`

**文件位置**: `src/picoagents/webui/_server.py`

```python
# 第 194-278 行
@app.post("/api/entities/{entity_id}/run/stream")
async def run_entity_stream(entity_id: str, request: RunEntityRequest):
    """执行实体并流式返回响应"""
    
    # 1. 获取 Agent 对象
    entity_obj = self.registry.get_entity_object(entity_id)
    
    # 2. 创建取消令牌
    cancellation_token = CancellationToken()
    
    # 3. 调用执行引擎
    event_generator = self.execution_engine.execute_agent_stream(
        agent=entity_obj,
        messages=request.messages,
        session_id=request.session_id,
        stream_tokens=request.stream_tokens,
        cancellation_token=cancellation_token,
    )
    
    # 4. 返回流式响应 (SSE)
    return StreamingResponse(
        cancellable_generator(),
        media_type="text/event-stream",
    )
```

### 2. 执行引擎: `_execution.py`

**文件位置**: `src/picoagents/webui/_execution.py`

```python
# 第 33-117 行
async def execute_agent_stream(self, agent, messages, session_id, ...):
    """流式执行 Agent"""
    
    # 1. 创建/获取会话
    context = await self.session_manager.get_or_create(session_id, entity_id, "agent")
    
    # 2. 添加用户消息到上下文
    for msg in messages:
        context.add_message(msg)
    
    # 3. 调用 Agent 的 run_stream 方法
    async for event in agent.run_stream(
        task=None,           # 消息已在上下文中
        context=context,
        stream_tokens=True,
        cancellation_token=cancellation_token,
    ):
        # 4. 包装事件并返回
        yield f"data: {wrapped_event.model_dump_json()}\n\n"
    
    # 5. 更新会话
    await self.session_manager.update(session_id, context)
```

### 3. Agent 核心循环: `_agent.py`

**文件位置**: `src/picoagents/agents/_agent.py`

```python
# 第 182-500+ 行
async def run_stream(self, task, context, cancellation_token, ...):
    """Agent 主推理循环"""
    
    # 1. 准备 LLM 消息 (系统提示 + 工具定义 + 历史 + 用户输入)
    llm_messages = await self._prepare_llm_messages([])
    
    # 2. 主循环
    while iteration < self.max_iterations:
        
        # 3. 调用 LLM (流式)
        async for chunk in self.model_client.create_stream(
            llm_messages, tools=tools, output_format=self.output_format
        ):
            yield chunk  # 流式返回给前端
        
        # 4. 检查是否有工具调用
        if assistant_message.tool_calls:
            # 5. 执行每个工具
            for tool_call in assistant_message.tool_calls:
                async for item in self._execute_tool_call(tool_call, ...):
                    yield item  # 返回工具执行结果
            
            # 6. 将工具结果加入消息历史
            llm_messages.append(tool_result_message)
            # 继续循环，让 LLM 看到工具结果
        
        else:
            # 7. 没有工具调用，退出循环
            break
    
    # 8. 返回最终结果
    yield AgentResponse(context=working_context, ...)
```

### 4. 调用 OpenAI API: `_openai.py`

**文件位置**: `src/picoagents/llm/_openai.py`

```python
# 第 94-200+ 行
async def create(self, messages, tools, output_format, **kwargs):
    """调用 OpenAI API"""
    
    # 1. 转换消息格式
    api_messages = self._convert_messages_to_api_format(messages)
    
    # 2. 转换工具格式
    api_tools = self._convert_tools_to_api_format(tools) if tools else None
    
    # 3. 调用 OpenAI SDK
    response = await self.client.chat.completions.create(
        model=self.model,
        messages=api_messages,
        tools=api_tools,
        **kwargs,
    )
    
    # 4. 解析响应
    return ChatCompletionResult(
        message=AssistantMessage(content=..., tool_calls=...),
        usage=Usage(tokens_input=..., tokens_output=...),
    )
```

---

## 数据流转示例

假设用户在前端输入: **"北京天气怎么样?"**

```
1. 前端发送
   POST /api/entities/agent-1/run/stream
   Body: {
     "messages": [
       {"role": "user", "content": "北京天气怎么样?", "source": "user"}
     ],
     "stream_tokens": true
   }

2. _server.py 接收
   entity_obj = registry.get_entity_object("agent-1")  # 获取 Agent 实例

3. _execution.py 准备
   context.add_message(UserMessage(content="北京天气怎么样?"))
   调用 agent.run_stream(context=context)

4. _agent.py 循环
   第 1 轮:
     LLM 输入: [SystemMessage, UserMessage("北京天气怎么样?")]
     LLM 输出: "我来查询天气" + tool_calls:[{name:"get_weather", args:{city:"北京"}}]
     
     执行工具: get_weather(city="北京") → "晴天 25°C"
     
     将工具结果加入消息历史
   
   第 2 轮:
     LLM 输入: [SystemMessage, UserMessage, AssistantMessage(工具调用), ToolMessage(结果)]
     LLM 输出: "北京今天晴天, 温度 25°C"
     
     没有工具调用 → 退出循环

5. 返回给前端
   SSE 事件流:
   data: {"type":"message","content":"我来查询天气"}
   data: {"type":"tool_call","name":"get_weather","args":{"city":"北京"}}
   data: {"type":"tool_result","result":"晴天 25°C"}
   data: {"type":"message","content":"北京今天晴天, 温度 25°C"}
   data: {"type":"response","finish_reason":"stop","usage":{...}}
```

---

## 涉及的文件清单

| 顺序 | 文件 | 作用 |
|------|------|------|
| 1 | `webui/_server.py` | 接收 HTTP 请求 |
| 2 | `webui/_execution.py` | 管理会话，调用 Agent |
| 3 | `webui/_sessions.py` | 会话存储和管理 |
| 4 | `agents/_agent.py` | Agent 推理循环 (核心!) |
| 5 | `llm/_openai.py` | 调用 OpenAI API |
| 6 | `tools/_base.py` | 工具执行基类 |
| 7 | `tools/_decorator.py` | @tool 装饰器 |
| 8 | `messages.py` | 消息类型定义 |
| 9 | `context.py` | 上下文管理 |
| 10 | `types.py` | 数据类型定义 |

---

## 关键方法调用链

```
前端请求
    │
    ▼
server.run_entity_stream()                    # _server.py:194
    │
    ▼
execution_engine.execute_agent_stream()        # _execution.py:33
    │
    ▼
agent.run_stream()                            # _agent.py:182
    │
    ├─► _prepare_llm_messages()               # _agent.py (准备消息)
    │
    ├─► [循环开始]
    │       │
    │       ├─► model_client.create_stream()  # _openai.py (调用 LLM)
    │       │       │
    │       │       └─► client.chat.completions.create(stream=True)
    │       │
    │       ├─► [如果有工具调用]
    │       │       │
    │       │       └─► _execute_tool_call()  # _agent.py (执行工具)
    │       │               │
    │       │               └─► tool.execute() # _base.py (工具执行)
    │       │
    │       └─► [循环继续或退出]
    │
    └─► yield AgentResponse                   # 返回最终结果
```
