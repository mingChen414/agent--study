"""
金融 Agent 检索分析系统 - 主入口

这是一个学习项目，用于掌握 picoagents 框架的核心功能。
"""

import asyncio
from picoagents import Agent, OpenAIChatCompletionClient, tool


# ==================== 工具定义 ====================

@tool
def get_stock_price(stock_code: str) -> str:
    """查询股票价格（模拟数据）"""
    # 模拟数据，实际项目中会调用真实 API
    stock_data = {
        "600519": {"name": "贵州茅台", "price": 1850.00, "change": "+2.5%"},
        "000858": {"name": "五粮液", "price": 168.50, "change": "+1.8%"},
        "002594": {"name": "比亚迪", "price": 265.80, "change": "-0.8%"},
        "300750": {"name": "宁德时代", "price": 210.50, "change": "+1.5%"},
    }
    stock = stock_data.get(stock_code)
    if stock:
        return f"{stock['name']}({stock_code}): 现价 {stock['price']} 元，涨跌幅 {stock['change']}"
    return f"未找到股票 {stock_code} 的数据"


@tool
def calculate(expression: str) -> str:
    """计算数学表达式"""
    try:
        result = eval(expression)
        return f"{expression} = {result}"
    except Exception as e:
        return f"计算错误：{str(e)}"


# ==================== 主函数 ====================

async def main():
    print("=" * 60)
    print("  金融 Agent 检索分析系统 - 学习项目")
    print("=" * 60)
    print()

    # 注意：你需要设置 OPENAI_API_KEY 环境变量
    # 或者在这里直接传入 api_key
    import os
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("错误：请设置 OPENAI_API_KEY 环境变量")
        print("Windows: set OPENAI_API_KEY=你的key")
        print("Linux/Mac: export OPENAI_API_KEY=你的key")
        return

    # 创建 LLM 客户端
    client = OpenAIChatCompletionClient(
        model="gpt-4",
        api_key=api_key,
    )

    # 创建 Agent
    agent = Agent(
        name="financial_analyst",
        instructions="""你是一个金融分析师助手。
你可以使用工具来查询股票信息和进行计算。
回答问题时要简洁专业。""",
        model_client=client,
        tools=[get_stock_price, calculate],
    )

    # 测试对话
    print("测试1：查询股票")
    print("-" * 40)
    response = await agent.run("查询贵州茅台的股价")
    print(f"用户：查询贵州茅台的股价")
    print(f"助手：{response.messages[-1].content}")
    print()

    print("测试2：计算")
    print("-" * 40)
    response = await agent.run("帮我算一下 1850 * 1.025")
    print(f"用户：帮我算一下 1850 * 1.025")
    print(f"助手：{response.messages[-1].content}")
    print()

    print("=" * 60)
    print("  环境搭建成功！可以开始开发了。")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
