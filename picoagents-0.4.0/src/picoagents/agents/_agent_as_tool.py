"""
AgentAsTool 包装器 - 允许任何 Agent 被其他 Agent 作为工具使用

实现分层组合模式: 专业 Agent 可以被高层协调 Agent 作为工具调用
"""

from collections.abc import AsyncGenerator, Callable
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Union

from .._cancellation_token import CancellationToken
from ..messages import Message
from ..tools import BaseTool
from ..types import AgentEvent, AgentResponse, ToolResult

if TYPE_CHECKING:
    from ._base import BaseAgent

# Python 语法说明:
# Union[str, Callable] 表示: 类型可以是字符串或可调用对象
ResultStrategy = Union[str, Callable[[List[Message]], str]]


class AgentAsTool(BaseTool):
    """
    将 BaseAgent 包装为 BaseTool

    这样其他 Agent 可以像调用普通工具一样调用这个 Agent

    result_strategy 参数控制如何从 Agent 消息中提取结果:
    - "last" (默认): 只返回最后一条消息
    - "last:N": 返回最后 N 条消息
    - "all": 返回所有消息
    - Callable: 自定义函数
    """

    def __init__(
        self,
        agent: "BaseAgent",           # 要包装的 Agent
        task_parameter_name: str = "task",  # 任务参数名称
        result_strategy: ResultStrategy = "last",  # 结果提取策略
    ):
        """
        初始化 AgentAsTool

        Args:
            agent: 要包装的 Agent
            task_parameter_name: 任务参数名称
            result_strategy: 结果提取策略
        """
        from ._base import BaseAgent

        # 验证 agent 类型
        if not isinstance(agent, BaseAgent):
            raise TypeError("agent 必须是 BaseAgent 实例")

        # Python 语法说明:
        # super().__init__() 调用父类 (BaseTool) 的构造函数
        # 使用 Agent 的名称和描述作为工具的名称和描述
        super().__init__(name=agent.name, description=agent.description)

        self.agent = agent
        self.task_parameter_name = task_parameter_name
        self.result_strategy = result_strategy
        self._validate_result_strategy()

    def _validate_result_strategy(self) -> None:
        """验证 result_strategy 格式是否正确"""
        # 如果是可调用函数，直接返回
        if callable(self.result_strategy):
            return

        if not isinstance(self.result_strategy, str):
            raise TypeError("result_strategy 必须是字符串或可调用对象")

        # 验证字符串策略
        if self.result_strategy in ("all", "last"):
            return

        # 验证 "last:N" 格式
        if self.result_strategy.startswith("last:"):
            try:
                n = int(self.result_strategy.split(":")[1])
                if n <= 0:
                    raise ValueError("N 必须是正整数")
            except (IndexError, ValueError) as e:
                raise ValueError(
                    f"无效的 result_strategy 格式: {self.result_strategy}"
                ) from e
        else:
            raise ValueError(
                f"未知的 result_strategy: {self.result_strategy}"
            )

    def _extract_result(self, messages: List[Message]) -> str:
        """
        根据策略从消息中提取结果

        Args:
            messages: Agent 的消息列表

        Returns:
            提取的结果字符串
        """
        if not messages:
            return ""

        # 自定义函数策略
        if callable(self.result_strategy):
            return self.result_strategy(messages)

        # 字符串策略
        if self.result_strategy == "last":
            return messages[-1].content  # 返回最后一条消息

        if self.result_strategy == "all":
            # Python 语法说明:
            # "\n".join(...) 将列表用换行符连接成字符串
            return "\n".join(msg.content for msg in messages)

        # "last:N" 策略
        if self.result_strategy.startswith("last:"):
            n = int(self.result_strategy.split(":")[1])
            selected = messages[-n:]  # Python 切片: 取最后 N 个
            return "\n".join(msg.content for msg in selected)

        return messages[-1].content

    @property
    def parameters(self) -> Dict[str, Any]:
        """
        定义工具的参数 Schema (JSON Schema 格式)

        LLM 根据这个 Schema 来生成工具调用参数
        """
        return {
            "type": "object",
            "properties": {
                self.task_parameter_name: {
                    "type": "string",
                    "description": f"交给 {self.agent.name} 完成的任务",
                }
            },
            "required": [self.task_parameter_name],  # 必需参数
        }

    async def execute(self, parameters: Dict[str, Any]) -> ToolResult:
        """
        执行被包装的 Agent 并返回结果

        Args:
            parameters: 工具参数，包含任务内容

        Returns:
            ToolResult 包含 Agent 的最终回复
        """
        # 从参数中提取任务
        task = parameters.get(self.task_parameter_name, "")

        try:
            # 调用 Agent 的 run 方法
            response = await self.agent.run(task=task, context=None, cancellation_token=None)

            # 根据策略提取结果
            final_content = self._extract_result(response.messages)

            return ToolResult(
                success=True,
                result=final_content,
                error=None,
                metadata={
                    "agent_name": self.agent.name,
                    "message_count": len(response.messages),
                    "usage": response.usage.model_dump() if response.usage else None,
                },
            )

        except Exception as e:
            return ToolResult(
                success=False,
                result="",
                error=f"Agent 执行失败: {str(e)}",
                metadata={"agent_name": self.agent.name},
            )

    async def execute_stream(
        self,
        parameters: Dict[str, Any],
        cancellation_token: Optional[CancellationToken] = None,
    ) -> AsyncGenerator[Union[Message, "AgentEvent", ToolResult], None]:
        """
        流式执行被包装的 Agent

        Args:
            parameters: 工具参数
            cancellation_token: 取消令牌

        Yields:
            Agent 消息/事件，最后是 ToolResult
        """
        task = parameters.get(self.task_parameter_name, "")

        final_response = None
        error_occurred = False
        error_message = ""

        try:
            # 流式执行 Agent
            async for item in self.agent.run_stream(
                task=task,
                context=None,
                cancellation_token=cancellation_token,
                verbose=False,
                stream_tokens=False,
            ):
                if isinstance(item, AgentResponse):
                    final_response = item
                else:
                    # 转发 Agent 的消息和事件
                    yield item

        except Exception as e:
            error_occurred = True
            error_message = str(e)

        # 返回最终结果
        if error_occurred:
            yield ToolResult(
                success=False,
                result="",
                error=f"Agent 执行失败: {error_message}",
                metadata={"agent_name": self.agent.name},
            )
        else:
            final_content = ""
            if final_response and final_response.messages:
                final_content = self._extract_result(final_response.messages)

            yield ToolResult(
                success=True,
                result=final_content,
                error=None,
                metadata={
                    "agent_name": self.agent.name,
                    "message_count": len(final_response.messages)
                    if final_response
                    else 0,
                    "usage": final_response.usage.model_dump()
                    if final_response and final_response.usage
                    else None,
                },
            )

    def model_dump(self) -> Dict[str, Any]:
        """序列化 AgentAsTool 用于持久化"""
        return {
            "type": "agent_as_tool",
            "agent": {"name": self.agent.name},
            "task_parameter_name": self.task_parameter_name,
        }
