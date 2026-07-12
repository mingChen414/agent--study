"""
核心数据类型 (带中文注释的学习版)

这个文件定义了整个框架使用的基础数据类型
理解这些类型是理解整个框架的基础
"""

from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Union

from pydantic import BaseModel, Field


# ==================== 1. 使用统计 ====================

class Usage(BaseModel):
    """
    执行统计 - 记录 Agent 运行时的资源消耗

    Python 语法说明:
    - BaseModel: Pydantic 的基类，自动提供数据验证和序列化
    - Field(...): ... 表示必填字段
    - Field(default=0): 有默认值的字段
    """

    # 必填字段 (没有 default)
    duration_ms: int = Field(..., description="执行时间 (毫秒)")

    # 可选字段 (有 default)
    llm_calls: int = Field(default=0, description="LLM 调用次数")
    tokens_input: int = Field(default=0, description="输入 token 数")
    tokens_output: int = Field(default=0, description="输出 token 数")
    tool_calls: int = Field(default=0, description="工具调用次数")
    memory_operations: int = Field(default=0, description="记忆操作次数")
    cost_estimate: Optional[float] = Field(default=None, description="预估成本 (美元)")

    def __add__(self, other: "Usage") -> "Usage":
        """
        合并两个 Usage 统计

        Python 语法说明:
        - __add__: 重载 + 运算符
        - 可以这样用: usage1 + usage2
        """
        return Usage(
            duration_ms=max(self.duration_ms, other.duration_ms),  # 取最大值
            llm_calls=self.llm_calls + other.llm_calls,           # 求和
            tokens_input=self.tokens_input + other.tokens_input,
            tokens_output=self.tokens_output + other.tokens_output,
            tool_calls=self.tool_calls + other.tool_calls,
            memory_operations=self.memory_operations + other.memory_operations,
            cost_estimate=(self.cost_estimate or 0) + (other.cost_estimate or 0) or None,
        )

    class Config:
        frozen = True  # 不可变: 创建后不能修改


# ==================== 2. 工具结果 ====================

class ToolResult(BaseModel):
    """
    工具执行结果

    当 Agent 调用工具时，工具返回这个对象
    """

    success: bool = Field(..., description="是否成功")
    result: Any = Field(..., description="实际结果数据")
    error: Optional[str] = Field(None, description="错误信息 (失败时)")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="元数据")

    class Config:
        frozen = True


# ==================== 3. Agent 响应 ====================

class AgentResponse(BaseModel):
    """
    Agent 最终响应

    当调用 agent.run() 时返回这个对象，包含完整对话历史和统计
    """

    context: Optional["AgentContext"] = Field(None, description="完整上下文")
    source: str = Field(..., description="产生响应的 Agent 名称")
    usage: Usage = Field(..., description="使用统计")
    timestamp: datetime = Field(default_factory=datetime.now, description="创建时间")
    finish_reason: str = Field(
        ...,
        description="停止原因: stop/approval_needed/max_iterations/error/cancelled",
    )

    class Config:
        frozen = False  # 可变: 允许修改 context

    @property
    def messages(self) -> List[Message]:
        """
        获取消息列表 (便捷属性)

        Python 语法说明:
        - @property: 将方法变成属性，可以像访问属性一样调用
        - response.messages 等价于 response.messages()
        """
        return self.context.messages if self.context else []

    @property
    def final_content(self) -> str:
        """获取最后一条消息的内容 (截断显示)"""
        if self.messages:
            content = self.messages[-1].content
            return content[:50] + "..." if len(content) > 50 else content
        return "无消息"


# ==================== 4. LLM 响应 ====================

class ChatCompletionResult(BaseModel):
    """
    LLM 单次调用的响应

    由 BaseChatCompletionClient.create() 返回
    """

    message: "AssistantMessage" = Field(..., description="LLM 的回复")
    usage: Usage = Field(..., description="token 消耗")
    model: str = Field(..., description="使用的模型")
    finish_reason: str = Field(..., description="停止原因")
    structured_output: Optional[BaseModel] = Field(default=None, description="结构化输出")

    class Config:
        frozen = True


class ChatCompletionChunk(BaseModel):
    """
    LLM 流式响应的单个 chunk

    由 BaseChatCompletionClient.create_stream() 逐步返回
    """

    content: str = Field(..., description="部分文本内容")
    is_complete: bool = Field(..., description="是否是最后一个 chunk")
    tool_call_chunk: Optional[Dict[str, Any]] = Field(None, description="部分工具调用数据")
    usage: Optional["Usage"] = Field(None, description="使用统计 (只在最后一个 chunk)")

    class Config:
        frozen = True


# ==================== 5. 事件类型 ====================

class BaseEvent(BaseModel):
    """
    事件基类

    Agent 执行过程中会产出各种事件，用于 UI 显示和调试
    """

    timestamp: datetime = Field(default_factory=datetime.now)
    source: str = Field(..., description="事件来源 (Agent 名称)")
    event_type: str = Field(..., description="事件类型")


# 任务事件
class TaskStartEvent(BaseEvent):
    """任务开始事件"""
    event_type: str = Field(default="task_start")
    task: str = Field(..., description="任务内容")


class TaskCompleteEvent(BaseEvent):
    """任务完成事件"""
    event_type: str = Field(default="task_complete")
    result: str = Field(..., description="任务结果")


# LLM 事件
class ModelCallEvent(BaseEvent):
    """LLM 调用事件"""
    event_type: str = Field(default="model_call")
    input_messages: Sequence[Message] = Field(..., description="发送给模型的消息")
    model: str = Field(..., description="调用的模型")


class ModelResponseEvent(BaseEvent):
    """LLM 响应事件"""
    event_type: str = Field(default="model_response")
    response: str = Field(..., description="模型响应")
    has_tool_calls: bool = Field(default=False, description="是否包含工具调用")


# 工具事件
class ToolCallEvent(BaseEvent):
    """工具调用开始事件"""
    event_type: str = Field(default="tool_call")
    tool_name: str = Field(..., description="工具名称")
    parameters: Dict[str, Any] = Field(..., description="工具参数")
    call_id: str = Field(..., description="调用 ID")


class ToolCallResponseEvent(BaseEvent):
    """工具调用完成事件"""
    event_type: str = Field(default="tool_call_response")
    call_id: str = Field(..., description="调用 ID")
    result: Optional[ToolResult] = Field(None, description="工具结果")


# 错误事件
class ErrorEvent(BaseEvent):
    """错误事件"""
    event_type: str = Field(default="error")
    error_message: str = Field(..., description="错误信息")
    error_type: str = Field(..., description="错误类型")
    is_recoverable: bool = Field(default=True, description="是否可恢复")


# ==================== 6. 事件联合类型 ====================

# Python 语法说明:
# Union[A, B, C] 表示: 类型可以是 A、B 或 C 中的任意一个
AgentEvent = Union[
    TaskStartEvent,
    TaskCompleteEvent,
    ModelCallEvent,
    ModelResponseEvent,
    ToolCallEvent,
    ToolCallResponseEvent,
    ErrorEvent,
]


# ==================== 7. 编排类型 ====================

class StopMessage(BaseModel):
    """停止原因"""
    content: str = Field(..., description="可读的停止原因")
    source: str = Field(..., description="导致停止的条件名称")


class OrchestrationResponse(BaseModel):
    """编排器最终响应"""
    messages: Sequence[Message] = Field(..., description="完整对话历史")
    final_result: str = Field(..., description="最终结果")
    usage: Usage = Field(..., description="总使用统计")
    stop_message: StopMessage = Field(..., description="停止详情")


# ==================== 前向引用修复 ====================
# Python 语法说明:
# 当类 A 引用类 B，而类 B 还没定义时，需要前向引用
# 这些 model_rebuild() 调用解决循环引用问题

from .context import AgentContext, ToolApprovalRequest
from .messages import AssistantMessage

ChatCompletionResult.model_rebuild()
AgentResponse.model_rebuild()
AssistantMessage.model_rebuild()
