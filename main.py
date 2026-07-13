"""
金融 Agent 检索分析系统 - 主入口

这是一个学习项目，用于掌握 picoagents 框架的核心功能。
"""

import asyncio

from picoagents import Agent, OpenAIChatCompletionClient

from backend.dependencies import get_permission_gateway
from backend.security import Principal, Role
from backend.tools.sql_query_tool import create_sql_query_tool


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

    # CLI 没有 HTTP 登录流程，因此使用服务端固定的教学主体。模型不能修改
    # user_id 或 role；所有 SQL 仍会经过角色策略、AST 校验、审计和只读执行器。
    local_principal = Principal(
        user_id=1,
        username="local_demo_analyst",
        role=Role.ANALYST,
    )
    sql_query_tool = create_sql_query_tool(
        local_principal,
        get_permission_gateway(),
    )

    # 创建 Agent
    agent = Agent(
        name="bank_data_analyst",
        instructions="""你是一个银行经营数据分析助手。
请把用户问题转换为参数化 SQLite SELECT，并调用 query_bank_data 工具。
可查询视图 v_metric_values，字段包括 data_date、organization_code、
organization_name、metric_code、metric_name、metric_definition、unit、
is_ratio、ranking_direction、supports_growth_rate、metric_value。
禁止 SELECT *；值必须使用 ? 占位符并放进 params；缺少关键条件时先澄清。
只能依据工具返回的数据作答，不得编造数据，也不要尝试写入或修改数据库。""",
        model_client=client,
        tools=[sql_query_tool],
    )

    # 测试对话
    print("测试：查询银行指标")
    print("-" * 40)
    question = "江苏省A市农商行在2025年6月15日的各项存款余额是多少？"
    response = await agent.run(question)
    print(f"用户：{question}")
    print(f"助手：{response.messages[-1].content}")
    print()

    print("=" * 60)
    print("  环境搭建成功！可以开始开发了。")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
