"""
最简单的 Agent 示例：从零开始创建并运行

运行前需要：
1. pip install picoagents openai
2. 设置环境变量 OPENAI_API_KEY=你的key
   或者在代码里直接设置 api_key
"""

import asyncio
from picoagents import Agent, OpenAIChatCompletionClient, tool


# ==================== 第1步：定义工具 ====================

@tool
def get_weather(city: str) -> str:
    """获取指定城市的天气信息"""
    # 这里是模拟数据，实际项目中会调用天气 API
    weather_data = {
        "北京": "晴天，25°C",
        "上海": "多云，22°C",
        "广州": "小雨，28°C",
        "深圳": "阴天，27°C",
    }
    return weather_data.get(city, f"{city}：晴天，20°C")


@tool
def calculate(expression: str) -> str:
    """计算数学表达式"""
    try:
        result = eval(expression)  # 注意：生产环境不要用 eval
        return str(result)
    except Exception as e:
        return f"计算错误：{str(e)}"


# ==================== 第2步：创建 LLM 客户端 ====================

client = OpenAIChatCompletionClient(
    model="gpt-4",                    # 使用的模型
    api_key="your-api-key-here",      # 替换成你的 API key
    # base_url="https://xxx",         # 如果用国内模型，取消注释并填写
)


# ==================== 第3步：创建 Agent ====================

agent = Agent(
    name="my_assistant",              # Agent 名称
    description="一个简单的助手",      # 描述（给其他 Agent 看）
    instructions="""你是一个有用的助手。
你可以使用工具来帮助用户。
回答问题时要简洁明了。""",          # 系统提示词（给 LLM 看）
    model_client=client,              # LLM 客户端
    tools=[get_weather, calculate],   # 工具列表
    max_iterations=5,                 # 最大循环次数（防死循环）
)


# ==================== 第4步：运行 Agent ====================

async def main():
    # 方式1：非流式运行（等全部完成再返回）
    print("=" * 50)
    print("测试1：非流式运行")
    print("=" * 50)
    response = await agent.run("北京天气怎么样？")
    print(f"回复：{response.messages[-1].content}")
    print(f"用量：{response.usage}")

    # 方式2：流式运行（实时输出）
    print("\n" + "=" * 50)
    print("测试2：流式运行")
    print("=" * 50)
    async for item in agent.run_stream("帮我算一下 123 * 456"):
        # 每次 yield 的 item 可能是不同类型
        if hasattr(item, "content"):
            # 这是 AssistantMessage，直接输出内容
            print(f"回复：{item.content}")
        elif hasattr(item, "tool_name"):
            # 这是 ToolCallEvent，显示工具调用
            print(f"调用工具：{item.tool_name}({item.parameters})")

    # 方式3：多轮对话
    print("\n" + "=" * 50)
    print("测试3：多轮对话")
    print("=" * 50)

    # 第一轮
    response1 = await agent.run("上海天气怎么样？")
    print(f"用户：上海天气怎么样？")
    print(f"助手：{response1.messages[-1].content}")

    # 第二轮（使用同一个 Agent，保留上下文）
    response2 = await agent.run("那广州呢？")
    print(f"用户：那广州呢？")
    print(f"助手：{response2.messages[-1].content}")

    # 第三轮
    response3 = await agent.run("帮我算一下 100 + 200")
    print(f"用户：帮我算一下 100 + 200")
    print(f"助手：{response3.messages[-1].content}")


if __name__ == "__main__":
    asyncio.run(main())
