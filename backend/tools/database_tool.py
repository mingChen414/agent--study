"""
数据库查询工具

让 Agent 能够查询 SQLite 数据库中的金融数据。
"""

import json
from typing import Any, Dict

from picoagents.tools._base import BaseTool
from picoagents.types import ToolResult
from backend.database.sql_db import get_db
from backend.security import Principal


class StockQueryTool(BaseTool):
    """
    股票查询工具

    从数据库查询股票基本信息和行情数据。
    """

    def __init__(self):
        super().__init__(
            name="query_stock",
            description="查询股票基本信息和行情数据。支持按代码或名称查询。",
        )

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "stock_code": {
                    "type": "string",
                    "description": "股票代码，例如：600519",
                },
                "stock_name": {
                    "type": "string",
                    "description": "股票名称，例如：贵州茅台（可选，按名称搜索）",
                },
            },
            "required": [],
        }

    async def execute(self, parameters: Dict[str, Any]) -> ToolResult:
        stock_code = parameters.get("stock_code", "")
        stock_name = parameters.get("stock_name", "")

        db = get_db()

        try:
            # 按代码查询
            if stock_code:
                stock = db.get_stock(stock_code)
                if stock:
                    # 获取最新行情
                    price = db.get_latest_price(stock_code)
                    result = {
                        "stock_info": stock,
                        "latest_price": price,
                    }
                    return ToolResult(
                        success=True,
                        result=json.dumps(result, ensure_ascii=False, indent=2),
                        error=None,
                        metadata={"tool_name": self.name, "query": stock_code},
                    )
                else:
                    return ToolResult(
                        success=False,
                        result=None,
                        error=f"未找到股票 {stock_code}",
                        metadata={"tool_name": self.name, "query": stock_code},
                    )

            # 按名称搜索
            elif stock_name:
                stocks = db.search_stocks(stock_name)
                return ToolResult(
                    success=True,
                    result=json.dumps(stocks, ensure_ascii=False, indent=2),
                    error=None,
                    metadata={"tool_name": self.name, "query": stock_name, "count": len(stocks)},
                )

            else:
                return ToolResult(
                    success=False,
                    result=None,
                    error="请提供股票代码或名称",
                    metadata={"tool_name": self.name},
                )

        except Exception as e:
            return ToolResult(
                success=False,
                result=None,
                error=f"查询失败: {str(e)}",
                metadata={"tool_name": self.name},
            )


class QueryHistoryTool(BaseTool):
    """
    查询历史工具

    查询用户的搜索历史和分析记录。
    """

    def __init__(self, principal: Principal):
        if not isinstance(principal, Principal):
            raise TypeError("principal must be an authenticated Principal")
        super().__init__(
            name="query_history",
            description="查询当前登录用户自己的搜索历史和分析记录。",
        )
        # 主体在服务端创建工具时绑定，模型参数中没有 user_id 或 role。
        self._principal = principal

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "返回数量，范围 1-50，默认10",
                    "minimum": 1,
                    "maximum": 50,
                },
            },
            "required": [],
            "additionalProperties": False,
        }

    async def execute(self, parameters: Dict[str, Any]) -> ToolResult:
        limit = max(1, min(int(parameters.get("limit", 10)), 50))

        db = get_db()

        try:
            history = db.get_query_history(
                user_id=self._principal.user_id,
                limit=limit,
            )

            if not history:
                return ToolResult(
                    success=True,
                    result="暂无查询历史",
                    error=None,
                    metadata={"tool_name": self.name},
                )

            return ToolResult(
                success=True,
                result=json.dumps(history, ensure_ascii=False, indent=2),
                error=None,
                metadata={"tool_name": self.name, "count": len(history)},
            )

        except Exception as e:
            return ToolResult(
                success=False,
                result=None,
                error=f"查询历史失败: {str(e)}",
                metadata={"tool_name": self.name},
            )


# ==================== 创建工具实例 ====================

def create_stock_query_tool() -> StockQueryTool:
    """创建股票查询工具"""
    return StockQueryTool()


def create_query_history_tool(principal: Principal) -> QueryHistoryTool:
    """创建与当前服务端主体绑定的查询历史工具。"""
    return QueryHistoryTool(principal)


# ==================== 测试 ====================

if __name__ == "__main__":
    import asyncio

    async def test():
        print("=" * 50)
        print("测试数据库查询工具")
        print("=" * 50)

        # 测试股票查询
        tool = create_stock_query_tool()
        result = await tool.execute({"stock_code": "600519"})
        print(f"\n股票查询:")
        print(f"成功: {result.success}")
        if result.success:
            print(result.result[:200])

        # 测试历史查询
        from backend.security import Role

        demo_principal = Principal(1, "local_demo", Role.USER)
        tool2 = create_query_history_tool(demo_principal)
        result2 = await tool2.execute({})
        print(f"\n历史查询:")
        print(f"成功: {result2.success}")
        print(result2.result)

    asyncio.run(test())
