"""
Agent 基类实现

定义所有 Agent 必须继承的抽象基类，提供核心接口
"""

# Python 语法说明:
# from abc import ABC, abstractmethod
# ABC = Abstract Base Class (抽象基类)，不能直接实例化
# abstractmethod = 标记方法为抽象方法，子类必须实现

from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator  # 异步生成器类型
from datetime import datetime
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Type, Union

# Python 语法说明:
# TYPE_CHECKING 是一个特殊常量，只在类型检查时为 True
# 这样可以避免循环导入，同时获得类型提示支持
if TYPE_CHECKING:
    from ._agent_as_tool import AgentAsTool

from pydantic import BaseModel  # Pydantic 数据模型基类

from .._cancellation_token import CancellationToken  # 取消令牌，用于中断执行
from .._component_config import ComponentBase  # 组件配置基类
from .._middleware import BaseMiddleware, MiddlewareChain  # 中间件系统
from ..context import AgentContext  # Agent 上下文，管理消息历史
from ..compaction import CompactionStrategy  # 上下文压缩策略
from ..llm import BaseChatCompletionClient  # LLM 客户端基类
from ..memory import BaseMemory  # 记忆系统基类
from ..messages import Message, SystemMessage, UserMessage  # 消息类型
from ..tools import BaseTool, FunctionTool  # 工具基类
from ..types import AgentEvent, AgentResponse, ChatCompletionChunk, Usage


# Python 语法说明:
# class BaseAgent(ComponentBase[BaseModel], ABC):
# 这是多重继承: BaseAgent 同时继承 ComponentBase 和 ABC
# ComponentBase[BaseModel] 表示 ComponentBase 使用 BaseModel 作为泛型参数
# ABC 表示这是一个抽象基类

class BaseAgent(ComponentBase[BaseModel], ABC):
    """
    Agent 抽象基类

    所有 Agent 都必须继承这个类并实现其抽象方法
    """

    def __init__(
        self,
        name: str,                              # Agent 的唯一名称
        description: str,                       # Agent 的描述 (给其他 Agent 看)
        instructions: str,                      # 系统提示词 (给 LLM 看)
        model_client: BaseChatCompletionClient,  # LLM 客户端实例
        tools: Optional[List[Union[BaseTool, Callable]]] = None,  # 工具列表
        memory: Optional[BaseMemory] = None,    # 记忆系统
        context: Optional[AgentContext] = None,  # 上下文 (消息历史)
        middlewares: Optional[List[BaseMiddleware]] = None,  # 中间件列表
        max_iterations: int = 10,               # 最大循环次数 (防止死循环)
        output_format: Optional[Type[BaseModel]] = None,  # 结构化输出格式
        summarize_tool_result: bool = True,     # 是否让 LLM 总结工具结果
        required_tools: Optional[List[str]] = None,  # 必须使用的工具
        example_tasks: Optional[List[str]] = None,   # 示例任务 (给用户看)
        compaction: Optional[CompactionStrategy] = None,  # 上下文压缩策略
        start_hooks: Optional[List] = None,     # 开始钩子 (循环前执行)
        end_hooks: Optional[List] = None,       # 结束钩子 (循环后执行)
        **kwargs: Any,                          # 其他参数
    ):
        """
        初始化 Agent

        Args:
            name: Agent 名称
            description: 描述
            instructions: 系统提示词
            model_client: LLM 客户端
            tools: 工具列表
            memory: 记忆系统
            context: 上下文
            middlewares: 中间件
            max_iterations: 最大循环次数
            output_format: 输出格式
            summarize_tool_result: 是否总结工具结果
            required_tools: 必需工具
            example_tasks: 示例任务
            compaction: 压缩策略
            start_hooks: 开始钩子
            end_hooks: 结束钩子
        """
        # Python 语法说明:
        # self.xxx = xxx 将参数值保存为实例属性
        # 这样在类的其他方法中可以通过 self.xxx 访问
        self.name = name
        self.description = description
        self.instructions = instructions
        self.model_client = model_client

        # Python 语法说明:
        # self.tools = self._process_tools(tools or [])
        # tools or [] 表示: 如果 tools 为 None 或空列表，使用空列表
        # 然后调用 _process_tools 方法处理工具列表
        self.tools: List[BaseTool] = self._process_tools(tools or [])

        self.memory = memory
        self.context = context or AgentContext()  # 如果 context 为 None，创建新的
        self.middleware_chain = MiddlewareChain(middlewares)
        self.max_iterations = max_iterations
        self.output_format = output_format
        self.summarize_tool_result = summarize_tool_result
        self.required_tools = required_tools or []
        self.example_tasks = example_tasks or []
        self.compaction = compaction
        self.start_hooks = start_hooks or []
        self.end_hooks = end_hooks or []

        # 验证配置
        self._validate_configuration()

    def _validate_configuration(self) -> None:
        """验证 Agent 配置是否有效"""
        # Python 语法说明:
        # if not xxx 表示: 如果 xxx 为空、None、False、0 等
        if not self.name or not isinstance(self.name, str):
            # raise 语句: 抛出异常，中断程序执行
            raise AgentConfigurationError("Agent 名称必须是非空字符串")

        if not self.description:
            raise AgentConfigurationError("Agent 描述不能为空")

        if not self.instructions:
            raise AgentConfigurationError("Agent 指令不能为空")

        if self.model_client is None:
            raise AgentConfigurationError("必须提供模型客户端")

    def _process_tools(self, tools: List[Union[BaseTool, Callable]]) -> List[BaseTool]:
        """
        将混合类型的工具转换为 BaseTool 实例

        Args:
            tools: BaseTool 实例或可调用函数的列表

        Returns:
            BaseTool 实例列表
        """
        processed = []
        for tool in tools:
            if isinstance(tool, BaseTool):
                # 如果已经是 BaseTool，直接添加
                processed.append(tool)
            elif callable(tool):
                # 如果是可调用函数，用 FunctionTool 包装
                processed.append(FunctionTool(tool))
            else:
                raise AgentConfigurationError(
                    f"无效的工具类型: {type(tool)}，必须是 BaseTool 或可调用对象"
                )
        return processed

    def _find_tool(self, name: str) -> Optional[BaseTool]:
        """
        根据名称查找工具

        Args:
            name: 工具名称

        Returns:
            工具实例，如果未找到则返回 None
        """
        # Python 语法说明:
        # next((x for x in list if condition), default)
        # 这是一个生成器表达式，找到第一个满足条件的元素
        return next((tool for tool in self.tools if tool.name == name), None)

    def _get_tools_for_llm(self) -> List[Dict[str, Any]]:
        """
        将工具转换为 OpenAI function calling 格式

        Returns:
            OpenAI 格式的工具列表
        """
        # Python 语法说明:
        # [tool.to_llm_format() for tool in self.tools]
        # 列表推导式: 对每个 tool 调用 to_llm_format() 方法
        return [tool.to_llm_format() for tool in self.tools]

    @abstractmethod  # 抽象方法装饰器: 子类必须实现
    async def run(
        self,
        task: Union[str, UserMessage, List[Message]],
        cancellation_token: Optional[CancellationToken] = None,
    ) -> AgentResponse:
        """
        执行 Agent 的主推理循环

        Args:
            task: 任务或查询
            cancellation_token: 取消令牌

        Returns:
            AgentResponse 包含消息和使用统计
        """
        pass  # 抽象方法体用 pass，子类必须实现具体逻辑

    @abstractmethod
    def run_stream(
        self,
        task: Union[str, UserMessage, List[Message]],
        cancellation_token: Optional[CancellationToken] = None,
        verbose: bool = False,
        stream_tokens: bool = False,
    ) -> AsyncGenerator[
        Union[Message, AgentEvent, AgentResponse, ChatCompletionChunk], None
    ]:
        """
        流式执行 Agent

        Args:
            task: 任务
            cancellation_token: 取消令牌
            verbose: 是否输出详细事件
            stream_tokens: 是否流式输出 token

        Yields:
            消息、事件、ChatCompletionChunk、AgentResponse
        """
        pass

    def _convert_task_to_messages(
        self, task: Union[str, UserMessage, List[Message]]
    ) -> List[Message]:
        """
        将任务输入转换为消息格式

        Args:
            task: 任务 (字符串、UserMessage 或消息列表)

        Returns:
            消息列表
        """
        # Python 语法说明:
        # isinstance(obj, Type) 检查 obj 是否是 Type 的实例
        if isinstance(task, str):
            return [UserMessage(content=task, source="user")]
        elif isinstance(task, UserMessage):
            return [task]
        elif isinstance(task, list):
            return task
        else:
            raise AgentExecutionError(f"不支持的任务类型: {type(task)}")

    async def _prepare_llm_messages(
        self, task_messages: List[Message]
    ) -> List[Message]:
        """
        准备发送给 LLM 的消息列表

        包括: 系统提示、记忆上下文、历史消息、当前任务消息

        Args:
            task_messages: 当前任务的消息

        Returns:
            完整的消息列表
        """
        messages = []

        # 添加系统提示
        system_content = self.instructions

        # 如果设置了必需工具，添加强制使用提示
        if self.required_tools:
            tool_list = ", ".join(self.required_tools)
            system_content += f"\n\n重要: 你必须使用这些工具: {tool_list}。不要在不调用这些工具的情况下回复。"

        # 添加记忆上下文
        if self.memory:
            try:
                current_task = task_messages[0].content if task_messages else ""
                memory_result = await self.memory.get_context(max_items=5)

                # 处理新旧两种接口
                if hasattr(memory_result, "results"):
                    # 新的 MemoryQueryResult 接口
                    context_items = []
                    for memory_content in memory_result.results:
                        if isinstance(memory_content.content, str):
                            context_items.append(memory_content.content)
                        else:
                            import json
                            context_items.append(json.dumps(memory_content.content))
                    context = context_items
                else:
                    # 旧的 List[str] 接口 (向后兼容)
                    context = memory_result

                if context and isinstance(context, list):
                    system_content += "\n\n记忆中的相关上下文:\n" + "\n".join(context)
            except Exception:
                # 记忆访问失败不影响执行
                pass

        # 添加系统消息
        messages.append(SystemMessage(content=system_content, source="system"))

        # 添加历史消息
        messages.extend(self.context.messages)

        # 添加当前任务消息
        messages.extend(task_messages)

        return messages

    async def reset(self) -> None:
        """重置 Agent 到初始状态，清空对话历史"""
        self.context.reset()

    def get_info(self) -> Dict[str, Any]:
        """获取 Agent 信息 (用于调试和协调)"""
        return {
            "name": self.name,
            "description": self.description,
            "type": self.__class__.__name__,  # 类名
            "model": getattr(self.model_client, "model", "unknown"),
            "tools_count": len(self.tools),
            "has_memory": self.memory is not None,
            "has_middlewares": len(self.middleware_chain.middlewares) > 0,
            "message_history_length": self.context.message_count,
        }

    def get_conversation_data(self) -> Dict[str, Any]:
        """获取当前对话数据 (用于应用层记忆存储)"""
        from ..messages import AssistantMessage, ToolMessage, UserMessage

        # Python 语法说明:
        # [msg for msg in list if isinstance(msg, Type)]
        # 列表推导式 + 条件过滤: 筛选出特定类型的消息
        user_messages = [
            msg for msg in self.context.messages if isinstance(msg, UserMessage)
        ]
        assistant_messages = [
            msg for msg in self.context.messages if isinstance(msg, AssistantMessage)
        ]
        tool_messages = [
            msg for msg in self.context.messages if isinstance(msg, ToolMessage)
        ]

        return {
            "agent_name": self.name,
            "total_messages": self.context.message_count,
            "user_messages": len(user_messages),
            "assistant_messages": len(assistant_messages),
            "tool_messages": len(tool_messages),
            "tools_used": list(
                set([msg.tool_name for msg in tool_messages if msg.success])
            ),
            "last_user_message": user_messages[-1].content if user_messages else None,
            "last_assistant_message": assistant_messages[-1].content
            if assistant_messages
            else None,
            "session_id": self.context.session_id,
            "metadata": self.context.metadata,
        }

    def as_tool(
        self,
        task_parameter_name: str = "task",
        result_strategy: "Union[str, Callable[[List[Message]], str]]" = "last",
    ) -> "AgentAsTool":
        """
        将此 Agent 转换为工具，供其他 Agent 使用

        Args:
            task_parameter_name: 任务参数名称
            result_strategy: 结果提取策略 ("last", "last:N", "all", 或自定义函数)

        Returns:
            AgentAsTool 实例
        """
        from ._agent_as_tool import AgentAsTool
        return AgentAsTool(self, task_parameter_name, result_strategy)

    def __str__(self) -> str:
        """字符串表示"""
        return f"{self.__class__.__name__}(name='{self.name}')"

    def __repr__(self) -> str:
        """详细字符串表示"""
        return f"{self.__class__.__name__}(name='{self.name}', description='{self.description[:50]}...')"

    # Python 语法说明:
    # __aenter__ 和 __aexit__ 是异步上下文管理器协议
    # 允许使用 async with 语句: async with Agent() as agent:
    async def __aenter__(self):
        """进入异步上下文"""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """退出异步上下文，执行清理"""
        return False  # 不抑制异常


# ==================== 异常类 ====================

# Python 语法说明:
# 自定义异常类继承 Exception，用于表示特定类型的错误
# 这样可以在 except 中精确捕获不同类型的异常

class AgentError(Exception):
    """Agent 相关错误的基类"""

    def __init__(self, message: str, agent_name: Optional[str] = None):
        self.agent_name = agent_name  # 出错的 Agent 名称
        super().__init__(message)     # 调用父类构造函数

    def __str__(self) -> str:
        if self.agent_name:
            return f"Agent '{self.agent_name}': {super().__str__()}"
        return super().__str__()


class AgentExecutionError(AgentError):
    """Agent 执行任务时出错"""
    pass


class AgentConfigurationError(AgentError):
    """Agent 配置错误"""
    pass


class AgentToolError(AgentError):
    """Agent 工具执行失败"""
    pass


class AgentMemoryError(AgentError):
    """Agent 记忆操作失败"""
    pass


class AgentTimeoutError(AgentError):
    """Agent 执行超时"""
    pass
