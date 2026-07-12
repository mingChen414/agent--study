"""
Agent 包 - 核心 Agent 实现

提供构建智能 Agent 所需的基础类和工具
"""

from ._agent import Agent
from ._base import (
    AgentConfigurationError,  # Agent 配置错误
    AgentError,               # Agent 基础错误
    AgentExecutionError,      # Agent 执行错误
    AgentToolError,           # Agent 工具错误
    BaseAgent,                # Agent 基类
)
from ._computer_use import ComputerUseAgent, PlaywrightWebClient

# 导出的公共 API
__all__ = [
    "BaseAgent",                # Agent 基类
    "Agent",                    # 具体 Agent 实现
    "ComputerUseAgent",         # 计算机使用 Agent
    "AgentError",               # 基础错误类
    "AgentExecutionError",      # 执行错误类
    "AgentConfigurationError",  # 配置错误类
    "AgentToolError",           # 工具错误类
    "PlaywrightWebClient",      # Playwright 网页客户端
]
