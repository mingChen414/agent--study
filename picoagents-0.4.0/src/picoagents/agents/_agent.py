"""
Agent 具体实现

完整的 Agent 实现，支持:
- 使用 LLM 进行推理
- 通过工具执行动作
- 记忆管理
- 消息历史通信
- 流式输出
"""

import asyncio  # 异步编程库
import os       # 操作系统接口
import time     # 时间相关函数
from collections.abc import AsyncGenerator  # 异步生成器
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, Field  # Pydantic 数据模型

from .._cancellation_token import CancellationToken
from .._component_config import Component, ComponentModel
from ..context import AgentContext
from ..messages import (
    AssistantMessage,
    Message,
    ToolCallRequest,
    ToolMessage,
    UserMessage,
)
from ..types import (
    AgentEvent,
    AgentResponse,
    ChatCompletionChunk,
    ErrorEvent,
    ModelCallEvent,
    ModelResponseEvent,
    TaskCompleteEvent,
    TaskStartEvent,
    ToolCallEvent,
    ToolCallResponseEvent,
    Usage,
)
from ._base import AgentToolError, BaseAgent


# ==================== 配置类 ====================

class AgentConfig(BaseModel):
    """Agent 配置 (用于序列化/反序列化)"""

    name: str                    # Agent 名称
    description: str             # 描述
    instructions: str            # 系统提示词
    model_client: ComponentModel # 序列化的模型客户端
    tools: List[ComponentModel] = Field(
        default_factory=list     # 默认空列表
    )  # 序列化的工具 (不包括 FunctionTool，因为它不能序列化)
    memory: Optional[ComponentModel] = None  # 序列化的记忆
    max_iterations: int = 10     # 最大循环次数
    output_format_schema: Optional[
        Dict[str, Any]
    ] = None  # 输出格式的 JSON Schema
    summarize_tool_result: bool = (
        True  # 如果为 False，工具执行后不调用 LLM 总结
    )


# ==================== Agent 类 ====================

# Python 语法说明:
# class Agent(Component[AgentConfig], BaseAgent):
# Agent 同时继承 Component (用于序列化) 和 BaseAgent (核心逻辑)
# Component[AgentConfig] 表示使用 AgentConfig 作为配置类型

class Agent(Component[AgentConfig], BaseAgent):
    """
    Agent 具体实现

    核心功能:
    1. 调用 LLM 进行推理
    2. 执行工具调用
    3. 管理消息历史
    4. 流式输出事件
    """

    # 组件配置
    component_config_schema = AgentConfig
    component_type = "agent"
    component_provider_override = "picoagents.agents.Agent"

    def _should_create_span(self) -> bool:
        """检查是否应该创建 OpenTelemetry 追踪 span"""
        return os.getenv("PICOAGENTS_ENABLE_OTEL", "false").lower() in (
            "true", "1", "yes",
        )

    async def run(
        self,
        task: Optional[Union[str, UserMessage, List[Message]]] = None,
        context: Optional[AgentContext] = None,
        cancellation_token: Optional[CancellationToken] = None,
    ) -> AgentResponse:
        """
        执行 Agent 主循环 (非流式)

        Args:
            task: 新任务 (如果为 None，从上下文继续)
            context: 现有上下文 (如果为 None，创建新的)
            cancellation_token: 取消令牌

        Returns:
            AgentResponse 包含所有状态和消息
        """
        # 如果启用了 OpenTelemetry，创建追踪 span
        if self._should_create_span():
            try:
                from opentelemetry import trace
                tracer = trace.get_tracer("picoagents")
                with tracer.start_as_current_span(f"agent {self.name}"):
                    return await self._run_internal(task, context, cancellation_token)
            except Exception:
                return await self._run_internal(task, context, cancellation_token)
        else:
            return await self._run_internal(task, context, cancellation_token)

    async def _run_internal(
        self,
        task: Optional[Union[str, UserMessage, List[Message]]] = None,
        context: Optional[AgentContext] = None,
        cancellation_token: Optional[CancellationToken] = None,
    ) -> AgentResponse:
        """run() 的内部实现"""
        # 使用提供的上下文或创建新的
        # Python 语法说明:
        # context if context else xxx 表示: 如果 context 存在就用它，否则用 xxx
        # model_copy(deep=True) 创建深拷贝，避免修改原始上下文
        working_context = context if context else self.context.model_copy(deep=True)

        # 将新任务添加到上下文
        if task:
            if isinstance(task, str):
                working_context.add_message(UserMessage(content=task, source="user"))
            elif isinstance(task, UserMessage):
                working_context.add_message(task)
            elif isinstance(task, list):
                for msg in task:
                    working_context.add_message(msg)

        final_response = None
        start_time = time.time()

        try:
            # 调用流式方法，但不输出 token
            async for item in self.run_stream(None, working_context, cancellation_token, False, False):
                if isinstance(item, AgentResponse):
                    final_response = item

            if final_response:
                return final_response
            else:
                # 没有收到响应，创建兜底响应
                duration_ms = int((time.time() - start_time) * 1000)
                return AgentResponse(
                    context=working_context,
                    source=self.name,
                    finish_reason="no_response",
                    usage=Usage(duration_ms=duration_ms),
                )

        except asyncio.CancelledError:
            raise  # 重新抛出取消异常
        except Exception as e:
            duration_ms = int((time.time() - start_time) * 1000)
            usage_stats = Usage(duration_ms=duration_ms)

            # 创建错误消息
            error_message = AssistantMessage(
                content=f"错误: {str(e)}", source=self.name
            )
            working_context.add_message(error_message)
            return AgentResponse(
                context=working_context,
                source=self.name,
                finish_reason="error",
                usage=usage_stats,
            )

    async def run_stream(
        self,
        task: Optional[Union[str, UserMessage, List[Message]]] = None,
        context: Optional[AgentContext] = None,
        cancellation_token: Optional[CancellationToken] = None,
        verbose: bool = False,
        stream_tokens: bool = False,
    ) -> AsyncGenerator[
        Union[Message, AgentEvent, AgentResponse, ChatCompletionChunk], None
    ]:
        """
        流式执行 Agent

        这是 Agent 的核心方法，实现完整的推理-行动循环

        Args:
            task: 任务
            context: 上下文
            cancellation_token: 取消令牌
            verbose: 是否输出详细事件
            stream_tokens: 是否流式输出 token

        Yields:
            消息、事件、ChatCompletionChunk、AgentResponse
        """
        start_time = time.time()
        messages_yielded = []  # 已输出的消息
        llm_calls = 0          # LLM 调用次数
        tokens_input = 0       # 输入 token 数
        tokens_output = 0      # 输出 token 数

        effective_stream_tokens = stream_tokens

        # 使用提供的上下文或创建新的
        working_context = context if context else self.context.model_copy(deep=True)

        # 保存原始上下文，运行结束后恢复
        original_context = self.context
        self.context = working_context

        try:
            # 检查是否已取消
            if cancellation_token and cancellation_token.is_cancelled():
                raise asyncio.CancelledError()

            # 1. 将任务添加到上下文
            if task:
                task_messages = self._convert_task_to_messages(task)
                for msg in task_messages:
                    working_context.add_message(msg)

                # 输出初始用户消息
                user_message = task_messages[0]
                yield user_message
                messages_yielded.append(user_message)

                # 输出任务开始事件
                if verbose:
                    yield TaskStartEvent(source=self.name, task=user_message.content)

            # 1a. 检查是否是恢复执行 (有待处理的工具调用)
            if not task and working_context.messages:
                last_message = working_context.messages[-1]
                if isinstance(last_message, AssistantMessage) and last_message.tool_calls:
                    # 检查是否有审批响应
                    has_approvals = any(
                        working_context.approval_responses.get(tc.call_id) is not None
                        for tc in last_message.tool_calls
                    )

                    if has_approvals:
                        # 处理待处理的工具调用
                        llm_messages_temp = await self._prepare_llm_messages([])

                        for tool_call in last_message.tool_calls:
                            async for item in self._execute_tool_call(
                                tool_call, llm_messages_temp, cancellation_token
                            ):
                                yield item
                                if isinstance(
                                    item, (UserMessage, AssistantMessage, ToolMessage)
                                ):
                                    messages_yielded.append(item)

            # 2. 准备 LLM 消息 (系统提示 + 记忆 + 历史)
            llm_messages = await self._prepare_llm_messages([])

            # === 确定性开始钩子 ===
            # 在第一次 LLM 调用前运行，可以注入 UserMessage (如 "先制定计划")
            loop_ctx = None
            if self.start_hooks or self.end_hooks:
                from .._hooks import LoopContext

                loop_ctx = LoopContext(
                    agent_context=working_context,
                    llm_messages=llm_messages,
                    agent_name=self.name,
                )
                for hook in self.start_hooks:
                    injection = await hook.on_start(loop_ctx)
                    if injection:
                        hook_msg = UserMessage(content=injection, source="hook")
                        working_context.add_message(hook_msg)
                        llm_messages.append(hook_msg)

            # 3. 初始化 LLM 调用
            if verbose:
                yield ModelCallEvent(
                    source=self.name,
                    input_messages=llm_messages,
                    model=getattr(self.model_client, "model", "unknown"),
                )

            assistant_message = AssistantMessage(
                content="任务完成", source=self.name
            )
            llm_finish_reason = "stop"

            # ==================== 主循环 ====================
            # Python 语法说明:
            # while iteration < self.max_iterations:
            # 这是 Agent 的核心循环，最多执行 max_iterations 次
            # 每次循环: 调用 LLM → 如果有工具调用则执行 → 继续循环
            iteration = 0
            while iteration < self.max_iterations:
                try:
                    # 检查取消
                    if cancellation_token and cancellation_token.is_cancelled():
                        raise asyncio.CancelledError()

                    # === 上下文压缩 ===
                    # 在每次 LLM 调用前压缩上下文，防止超出 token 限制
                    if self.compaction:
                        llm_messages = self.compaction.compact(llm_messages)

                    # 获取工具定义
                    tools = self._get_tools_for_llm() if self.tools else None

                    # ==================== 调用 LLM ====================
                    if effective_stream_tokens:
                        # 流式路径: 逐 token 流式输出
                        accumulated_content = ""
                        accumulated_tool_calls = {}
                        last_call_id = None
                        structured_output = None
                        streaming_usage = None

                        async for chunk in self.model_client.create_stream(
                            llm_messages, tools=tools, output_format=self.output_format
                        ):
                            if cancellation_token and cancellation_token.is_cancelled():
                                raise asyncio.CancelledError()

                            if not chunk.is_complete:
                                yield chunk  # 流式输出 token

                                if chunk.content:
                                    accumulated_content += chunk.content

                                # 累积工具调用数据
                                if chunk.tool_call_chunk:
                                    call_id = chunk.tool_call_chunk.get("id")
                                    if call_id:
                                        last_call_id = call_id
                                    effective_call_id = call_id or last_call_id

                                    if effective_call_id:
                                        accumulated_tool_calls[effective_call_id] = {
                                            "id": effective_call_id,
                                            "function": chunk.tool_call_chunk.get("function", {}),
                                        }
                            else:
                                # 流式完成
                                if chunk.usage:
                                    streaming_usage = chunk.usage
                                llm_finish_reason = "stop"
                                break

                        # 从累积数据构建工具调用
                        tool_calls = []
                        if accumulated_tool_calls:
                            import json

                            for call_id, tc_data in accumulated_tool_calls.items():
                                try:
                                    if (
                                        tc_data["function"]["name"]
                                        and tc_data["function"]["arguments"]
                                    ):
                                        tool_calls.append(
                                            ToolCallRequest(
                                                tool_name=tc_data["function"]["name"],
                                                parameters=json.loads(
                                                    tc_data["function"]["arguments"]
                                                ),
                                                call_id=tc_data["id"],
                                            )
                                        )
                                except (json.JSONDecodeError, KeyError) as e:
                                    print(f"警告: 跳过格式错误的工具调用 {call_id}: {e}")
                                    continue

                        # 创建完成结果
                        from ..types import ChatCompletionResult

                        accumulated_message = AssistantMessage(
                            content=accumulated_content,
                            source="llm",
                            tool_calls=tool_calls if tool_calls else None,
                        )
                        completion_result = ChatCompletionResult(
                            message=accumulated_message,
                            usage=Usage(
                                duration_ms=streaming_usage.duration_ms if streaming_usage else 0,
                                llm_calls=1,
                                tokens_input=streaming_usage.tokens_input if streaming_usage else 0,
                                tokens_output=streaming_usage.tokens_output if streaming_usage else 0,
                                tool_calls=len(tool_calls),
                            ),
                            model=getattr(self.model_client, "model", "unknown"),
                            finish_reason=llm_finish_reason,
                            structured_output=structured_output,
                        )

                        original_message = completion_result.message

                    else:
                        # 非流式路径: 通过中间件执行
                        from ..types import ChatCompletionResult

                        async def _model_call(messages):
                            task = asyncio.create_task(
                                self.model_client.create(
                                    messages,
                                    tools=tools,
                                    output_format=self.output_format,
                                )
                            )
                            if cancellation_token:
                                cancellation_token.link_future(task)
                            return await task

                        model_metadata = {}
                        if hasattr(self.model_client, "model"):
                            model_metadata["model"] = self.model_client.model

                        # 通过中间件链执行
                        completion_result = None
                        async for item in self.middleware_chain.execute_stream(
                            operation="model_call",
                            agent_name=self.name,
                            agent_context=self.context,
                            data=llm_messages,
                            func=_model_call,
                            metadata=model_metadata,
                        ):
                            if isinstance(item, ChatCompletionResult):
                                completion_result = item
                            else:
                                yield item
                                if isinstance(item, ToolApprovalEvent):
                                    return  # 暂停等待审批

                        if completion_result is None:
                            return

                        original_message = completion_result.message
                        llm_finish_reason = completion_result.finish_reason

                    # 创建 AssistantMessage
                    assistant_message = AssistantMessage(
                        content=original_message.content,
                        source=self.name,
                        tool_calls=original_message.tool_calls,
                        structured_content=completion_result.structured_output
                        if completion_result.structured_output
                        else None,
                        usage=completion_result.usage if hasattr(completion_result, "usage") else None,
                    )

                    llm_calls += 1

                    # 追踪 token 使用量
                    if hasattr(completion_result, "usage"):
                        tokens_input += getattr(
                            completion_result.usage, "tokens_input", 0
                        )
                        tokens_output += getattr(
                            completion_result.usage, "tokens_output", 0
                        )

                    # 只输出没有工具调用的消息
                    if not assistant_message.tool_calls:
                        yield assistant_message
                        messages_yielded.append(assistant_message)

                    if verbose:
                        yield ModelResponseEvent(
                            source=self.name,
                            response=assistant_message.content,
                            has_tool_calls=assistant_message.tool_calls is not None,
                        )

                    # 将 assistant 消息添加到上下文
                    self.context.add_message(assistant_message)
                    llm_messages.append(assistant_message)

                    # 4. 处理工具调用
                    if assistant_message.tool_calls:
                        approval_needed = False

                        if len(assistant_message.tool_calls) > 1:
                            # 多个工具调用: 并行执行
                            async for item in self._execute_tool_calls_parallel(
                                assistant_message.tool_calls,
                                llm_messages,
                                cancellation_token,
                            ):
                                yield item
                                if isinstance(
                                    item, (UserMessage, AssistantMessage, ToolMessage)
                                ):
                                    messages_yielded.append(item)
                                from ..types import ToolApprovalEvent
                                if isinstance(item, ToolApprovalEvent):
                                    approval_needed = True
                        else:
                            # 单个工具调用: 顺序执行
                            for tool_call in assistant_message.tool_calls:
                                async for item in self._execute_tool_call(
                                    tool_call, llm_messages, cancellation_token
                                ):
                                    yield item
                                    if isinstance(
                                        item,
                                        (UserMessage, AssistantMessage, ToolMessage),
                                    ):
                                        messages_yielded.append(item)
                                    from ..types import ToolApprovalEvent
                                    if isinstance(item, ToolApprovalEvent):
                                        approval_needed = True

                        if approval_needed:
                            llm_finish_reason = "approval_needed"
                            break

                        # 检查是否跳过 LLM 总结
                        if not self.summarize_tool_result:
                            break

                        # 继续循环
                        iteration += 1
                        continue

                    # 没有工具调用: 检查结束钩子
                    should_continue = False
                    if loop_ctx is not None:
                        loop_ctx.iteration = iteration
                        loop_ctx.llm_messages = llm_messages

                        for hook in self.end_hooks:
                            injection = await hook.on_end(loop_ctx)
                            if injection:
                                resume_msg = UserMessage(
                                    content=injection,
                                    source="hook",
                                )
                                working_context.add_message(resume_msg)
                                llm_messages.append(resume_msg)
                                loop_ctx.restart_count += 1
                                should_continue = True
                                break

                    if should_continue:
                        iteration += 1
                        continue
                    break

                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    error_event = ErrorEvent(
                        source=self.name,
                        error_message=str(e),
                        error_type=type(e).__name__,
                    )
                    yield error_event

                    error_message = AssistantMessage(
                        content=f"遇到错误: {str(e)}", source=self.name
                    )
                    yield error_message
                    messages_yielded.append(error_message)
                    break

            # 输出任务完成事件
            if verbose:
                yield TaskCompleteEvent(
                    source=self.name, result=assistant_message.content
                )

            # 确定停止原因
            if iteration >= self.max_iterations:
                finish_reason = "max_iterations"
            else:
                finish_reason = llm_finish_reason

            # 输出最终 AgentResponse
            duration_ms = int((time.time() - start_time) * 1000)
            tool_calls = sum(
                1 for msg in messages_yielded if isinstance(msg, ToolMessage)
            )

            response_context = working_context

            final_response = AgentResponse(
                context=response_context,
                source=self.name,
                finish_reason=finish_reason,
                usage=Usage(
                    duration_ms=duration_ms,
                    llm_calls=llm_calls,
                    tokens_input=tokens_input,
                    tokens_output=tokens_output,
                    tool_calls=tool_calls,
                ),
            )
            yield final_response

        except asyncio.CancelledError:
            yield ErrorEvent(
                source=self.name,
                error_message="Agent 执行被取消",
                error_type="CancelledError",
                is_recoverable=False,
            )

            cancel_message = AssistantMessage(
                content="Agent 执行被取消", source=self.name
            )
            yield cancel_message
            messages_yielded.append(cancel_message)

            duration_ms = int((time.time() - start_time) * 1000)
            tool_calls = sum(
                1 for msg in messages_yielded if isinstance(msg, ToolMessage)
            )

            cancel_response = AgentResponse(
                context=working_context,
                source=self.name,
                finish_reason="cancelled",
                usage=Usage(
                    duration_ms=duration_ms,
                    llm_calls=llm_calls,
                    tokens_input=tokens_input,
                    tokens_output=tokens_output,
                    tool_calls=tool_calls,
                ),
            )
            yield cancel_response

            raise

        except Exception as e:
            yield ErrorEvent(
                source=self.name,
                error_message=str(e),
                error_type=type(e).__name__,
                is_recoverable=False,
            )

            error_message = AssistantMessage(
                content=f"致命错误: {str(e)}", source=self.name
            )
            yield error_message
            messages_yielded.append(error_message)

            duration_ms = int((time.time() - start_time) * 1000)
            tool_calls = sum(
                1 for msg in messages_yielded if isinstance(msg, ToolMessage)
            )

            error_response = AgentResponse(
                context=working_context,
                source=self.name,
                finish_reason="error",
                usage=Usage(
                    duration_ms=duration_ms,
                    llm_calls=llm_calls,
                    tokens_input=tokens_input,
                    tokens_output=tokens_output,
                    tool_calls=tool_calls,
                ),
            )
            yield error_response

        finally:
            # 恢复原始上下文
            self.context = original_context

    # ==================== 工具执行 ====================

    async def _execute_tool_calls_parallel(
        self,
        tool_calls: List[ToolCallRequest],
        llm_messages: List[Message],
        cancellation_token: Optional[CancellationToken] = None,
    ) -> AsyncGenerator[Union[Message, AgentEvent], None]:
        """
        并行执行多个工具调用

        使用 asyncio.gather 并发执行独立的工具调用，提高性能

        Args:
            tool_calls: 要执行的工具调用列表
            llm_messages: 当前消息历史
            cancellation_token: 取消令牌

        Yields:
            所有工具执行的事件和结果消息
        """
        if cancellation_token and cancellation_token.is_cancelled():
            raise asyncio.CancelledError()

        async def collect_tool_results(tool_call):
            """收集单个工具执行的所有输出"""
            items = []
            async for item in self._execute_tool_call(
                tool_call, llm_messages, cancellation_token
            ):
                items.append(item)
            return items

        try:
            # 并行执行所有工具调用
            results = await asyncio.gather(
                *[collect_tool_results(tc) for tc in tool_calls], return_exceptions=True
            )

            # 按顺序输出所有结果
            for items in results:
                if isinstance(items, Exception):
                    error_event = ErrorEvent(
                        source=self.name,
                        error_message=str(items),
                        error_type=type(items).__name__,
                    )
                    yield error_event
                    continue

                for item in items:
                    yield item

        except asyncio.CancelledError:
            raise
        except Exception as e:
            error_event = ErrorEvent(
                source=self.name,
                error_message=f"并行工具执行失败: {str(e)}",
                error_type=type(e).__name__,
            )
            yield error_event
            raise

    async def _execute_tool_call(
        self,
        tool_call: ToolCallRequest,
        llm_messages: List[Message],
        cancellation_token: Optional[CancellationToken] = None,
    ) -> AsyncGenerator[Union[Message, AgentEvent], None]:
        """
        执行单个工具调用

        Args:
            tool_call: 工具调用请求
            llm_messages: 当前消息历史
            cancellation_token: 取消令牌

        Yields:
            事件和最终的 ToolMessage
        """
        if cancellation_token and cancellation_token.is_cancelled():
            raise asyncio.CancelledError()

        # 输出工具调用事件
        tool_event = ToolCallEvent(
            source=self.name,
            tool_name=tool_call.tool_name,
            parameters=tool_call.parameters,
            call_id=tool_call.call_id,
        )
        yield tool_event

        try:
            # 查找工具
            tool = self._find_tool(tool_call.tool_name)
            if tool is None:
                # 工具未找到
                result = ToolMessage(
                    content=f"工具 '{tool_call.tool_name}' 未找到",
                    source=self.name,
                    tool_call_id=tool_call.call_id,
                    tool_name=tool_call.tool_name,
                    success=False,
                    error=f"工具 '{tool_call.tool_name}' 未找到",
                )
                tool_response_event = ToolCallResponseEvent(
                    source=self.name, call_id=tool_call.call_id, result=None
                )
                yield tool_response_event
                self.context.add_message(result)
                llm_messages.append(result)
                yield result
                return

            # 检查是否需要审批
            from ..tools._base import ApprovalMode

            if tool.approval_mode == ApprovalMode.ALWAYS:
                existing_approval = self.context.get_approval_response(tool_call.call_id)

                if existing_approval is None:
                    # 需要审批，暂停执行
                    approval_request = self.context.add_approval_request(
                        tool_call=tool_call,
                        tool_name=tool_call.tool_name
                    )
                    from ..types import ToolApprovalEvent
                    approval_event = ToolApprovalEvent(
                        source=self.name,
                        approval_request=approval_request
                    )
                    yield approval_event
                    return

                if not existing_approval.approved:
                    # 审批被拒绝
                    result = ToolMessage(
                        content=f"工具执行被拒绝: {existing_approval.reason or '用户拒绝审批'}",
                        source=self.name,
                        tool_call_id=tool_call.call_id,
                        tool_name=tool_call.tool_name,
                        success=False,
                        error="审批被拒绝"
                    )
                    tool_response_event = ToolCallResponseEvent(
                        source=self.name, call_id=tool_call.call_id, result=None
                    )
                    yield tool_response_event
                    self.context.add_message(result)
                    llm_messages.append(result)
                    yield result
                    return

            # 检查工具是否支持流式执行
            if tool.supports_streaming():
                tool_result = None
                async for item in tool.execute_stream(
                    tool_call.parameters, cancellation_token
                ):
                    from ..messages import Message
                    from ..types import ToolResult

                    if isinstance(item, ToolResult):
                        tool_result = item
                        result = ToolMessage(
                            content=str(item.result)
                            if item.success
                            else f"错误: {item.error}",
                            source=self.name,
                            tool_call_id=tool_call.call_id,
                            tool_name=tool_call.tool_name,
                            success=item.success,
                            error=item.error,
                        )
                        self.context.add_message(result)
                        llm_messages.append(result)
                        yield result
                    elif isinstance(item, Message):
                        yield item
                    else:
                        yield item

                tool_response_event = ToolCallResponseEvent(
                    source=self.name, call_id=tool_call.call_id, result=tool_result
                )
                yield tool_response_event
            else:
                # 通过中间件执行工具
                from ..types import ToolResult

                async def _tool_call(data):
                    task = asyncio.create_task(tool.execute(data.parameters))
                    if cancellation_token:
                        cancellation_token.link_future(task)
                    return await task

                tool_result = None
                async for item in self.middleware_chain.execute_stream(
                    operation="tool_call",
                    agent_name=self.name,
                    agent_context=self.context,
                    data=tool_call,
                    func=_tool_call,
                ):
                    if isinstance(item, ToolResult):
                        tool_result = item
                    else:
                        yield item
                        if isinstance(item, ToolApprovalEvent):
                            return

                if tool_result is None:
                    return

                result = ToolMessage(
                    content=str(tool_result.result)
                    if tool_result.success
                    else f"错误: {tool_result.error}",
                    source=self.name,
                    tool_call_id=tool_call.call_id,
                    tool_name=tool_call.tool_name,
                    success=tool_result.success,
                    error=tool_result.error,
                )

                tool_response_event = ToolCallResponseEvent(
                    source=self.name, call_id=tool_call.call_id, result=tool_result
                )
                yield tool_response_event

                self.context.add_message(result)
                llm_messages.append(result)

                yield result

        except asyncio.CancelledError:
            error_msg = "工具执行被取消"
            error_result = ToolMessage(
                content=error_msg,
                source=self.name,
                tool_call_id=tool_call.call_id,
                tool_name=tool_call.tool_name,
                success=False,
                error=error_msg,
            )
            self.context.add_message(error_result)
            llm_messages.append(error_result)
            yield error_result
            raise

        except Exception as e:
            error_msg = f"工具执行失败: {str(e)}"
            error_result = ToolMessage(
                content=error_msg,
                source=self.name,
                tool_call_id=tool_call.call_id,
                tool_name=tool_call.tool_name,
                success=False,
                error=error_msg,
            )
            self.context.add_message(error_result)
            llm_messages.append(error_result)
            yield error_result

    # ==================== 序列化 ====================

    def _to_config(self) -> AgentConfig:
        """将 Agent 转换为配置 (用于序列化)"""
        from ..tools import FunctionTool

        model_client_config = self.model_client.dump_component()

        tool_configs = []
        for tool in self.tools:
            if isinstance(tool, FunctionTool):
                continue  # FunctionTool 不能序列化
            try:
                tool_configs.append(tool.dump_component())
            except NotImplementedError:
                continue

        memory_config = None
        if self.memory:
            try:
                memory_config = self.memory.dump_component()
            except NotImplementedError:
                pass

        output_format_schema = None
        if self.output_format:
            try:
                output_format_schema = self.output_format.model_json_schema()
            except Exception:
                pass

        return AgentConfig(
            name=self.name,
            description=self.description,
            instructions=self.instructions,
            model_client=model_client_config,
            tools=tool_configs,
            memory=memory_config,
            max_iterations=self.max_iterations,
            output_format_schema=output_format_schema,
            summarize_tool_result=self.summarize_tool_result,
        )

    @classmethod  # 类方法装饰器: 第一个参数是类本身 (cls)
    def _from_config(cls, config: AgentConfig) -> "Agent":
        """从配置创建 Agent (用于反序列化)"""
        from pydantic import create_model

        from ..llm import BaseChatCompletionClient
        from ..memory import BaseMemory
        from ..tools import BaseTool

        model_client = BaseChatCompletionClient.load_component(config.model_client)

        tools = []
        for tool_config in config.tools:
            try:
                tool = BaseTool.load_component(tool_config)
                tools.append(tool)
            except Exception:
                continue

        memory = None
        if config.memory:
            try:
                memory = BaseMemory.load_component(config.memory)
            except Exception:
                pass

        output_format = None
        if config.output_format_schema:
            try:
                properties = config.output_format_schema.get("properties", {})
                field_definitions = {}
                for field_name, field_schema in properties.items():
                    from typing import Any
                    field_definitions[field_name] = (Any, None)

                if field_definitions:
                    schema_title = config.output_format_schema.get("title", "OutputFormat")
                    output_format = create_model(schema_title, **field_definitions)
            except Exception:
                pass

        return cls(
            name=config.name,
            description=config.description,
            instructions=config.instructions,
            model_client=model_client,
            tools=tools,
            memory=memory,
            max_iterations=config.max_iterations,
            output_format=output_format,
            summarize_tool_result=config.summarize_tool_result,
        )
