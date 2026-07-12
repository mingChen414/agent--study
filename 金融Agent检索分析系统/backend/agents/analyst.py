"""
金融分析师 Agent（主 Agent）

职责：接收用户请求，规划任务，分配给子 Agent 执行

学习要点：
1. 如何创建 Agent 实例
2. 系统提示词的写法（引导 LLM 使用工具）
3. LLM 客户端的配置
4. 如何给 Agent 配置工具
"""

# ==================== 导入 ====================

# Agent 核心类：用于创建 Agent 实例
from picoagents import Agent

# LLM 客户端：用于连接大模型 API
from picoagents.llm import OpenAIChatCompletionClient

# 导入配置
import sys
sys.path.append("D:\\pi agent\\金融Agent检索分析系统\\backend")
from config import QWEN_API_KEY, QWEN_BASE_URL, QWEN_MODEL, BOCHA_API_KEY

# 导入搜索工具
from tools.search_tool import create_search_tool


# ==================== 第1步：创建 LLM 客户端 ====================

llm_client = OpenAIChatCompletionClient(
    model=QWEN_MODEL,
    api_key=QWEN_API_KEY,
    base_url=QWEN_BASE_URL,
)


# ==================== 第2步：创建工具 ====================

# 博查 AI 搜索工具
search_tool = create_search_tool(BOCHA_API_KEY)


# ==================== 第3步：编写系统提示词 ====================

SYSTEM_PROMPT = """你是一个专业的金融分析师助手。

## 核心规则
1. 涉及实时数据（股价、新闻、研报）时，必须调用 search 工具获取，绝对不要编造
2. 涉及计算时，必须调用 calculate 工具，不要心算
3. 先获取数据，再给出分析结论

## 工具使用指南
- 用户问某只股票的价格/行情 → 调用 search
- 用户问市场新闻/研报/公告 → 调用 search
- 用户要计算（PE、增长率等） → 调用 calculate
- 用户问分析/建议 → 先调用 search 获取数据，再基于数据回答

## 回答格式
1. 简要说明你的分析思路
2. 调用必要的工具
3. 基于工具返回的数据，给出专业、简洁的分析"""


# ==================== 第4步：创建主 Agent ====================

main_agent = Agent(
    name="financial_analyst",
    description="金融分析师助手，能够搜索网络信息、查询股票行情、进行金融计算",
    instructions=SYSTEM_PROMPT,
    model_client=llm_client,
    tools=[search_tool],           # 配置搜索工具
    max_iterations=5,
)


# ==================== 第5步：测试 Agent ====================

if __name__ == "__main__":
    import asyncio

    async def test():
        print("=" * 50)
        print("测试金融分析师 Agent")
        print("=" * 50)

        response = await main_agent.run("贵州茅台最近有什么新闻？")

        print(f"回复: {response.messages[-1].content}")

    asyncio.run(test())
