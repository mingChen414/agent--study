"""
博查 AI 搜索工具

使用博查 AI 搜索 API（/v1/ai-search），返回 AI 整理后的结构化数据。

API 文档：https://open.bochaai.com
"""

import json
from typing import Any, Dict, Optional

import httpx
from picoagents.tools._base import BaseTool
from picoagents.types import ToolResult


class BochaAISearchTool(BaseTool):
    """
    博查 AI 搜索工具

    使用 /v1/ai-search 接口，返回 AI 整理后的结构化数据。
    """

    def __init__(self, api_key: str):
        super().__init__(
            name="search",
            description="使用博查AI搜索API搜索网络信息并获取AI整理后的结果。适用于查询新闻、研报、公告、市场动态、公司信息等。",
        )
        self.api_key = api_key
        self.api_url = "https://api.bochaai.com/v1/ai-search"

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "搜索关键词，例如：贵州茅台最新财报分析",
                },
                "count": {
                    "type": "integer",
                    "description": "返回结果数量，范围1-10，默认5",
                },
                "freshness": {
                    "type": "string",
                    "enum": ["oneDay", "oneWeek", "oneMonth", "oneYear", "noLimit"],
                    "description": "时间过滤",
                },
            },
            "required": ["query"],
        }

    async def execute(self, parameters: Dict[str, Any]) -> ToolResult:
        query = parameters.get("query", "")
        count = parameters.get("count", 5)
        freshness = parameters.get("freshness", "oneMonth")

        if not query:
            return ToolResult(
                success=False, result=None, error="搜索关键词不能为空",
                metadata={"tool_name": self.name},
            )

        try:
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
            payload = {
                "query": query, "count": count, "freshness": freshness,
                "answer": True, "stream": False,
            }

            async with httpx.AsyncClient() as client:
                response = await client.post(self.api_url, headers=headers, json=payload, timeout=60)
                response.raise_for_status()

            data = response.json()
            messages = data.get("messages", [])

            sources = []
            ai_answer = ""

            for msg in messages:
                msg_type = msg.get("type", "")
                role = msg.get("role", "")

                if msg_type == "source":
                    try:
                        source_data = json.loads(msg.get("content", "{}"))
                        for item in source_data.get("value", []):
                            sources.append({
                                "title": item.get("name", ""),
                                "url": item.get("url", ""),
                                "date": item.get("datePublished", ""),
                                "source": item.get("siteName", ""),
                            })
                    except:
                        pass
                elif role == "assistant" and msg_type != "source":
                    ai_answer += msg.get("content", "")

            output = {
                "query": query,
                "ai_answer": ai_answer,
                "sources": sources,
            }

            return ToolResult(
                success=True,
                result=json.dumps(output, ensure_ascii=False, indent=2),
                error=None,
                metadata={"tool_name": self.name, "query": query, "has_answer": bool(ai_answer)},
            )

        except Exception as e:
            return ToolResult(
                success=False, result=None, error=f"搜索失败: {str(e)}",
                metadata={"tool_name": self.name, "query": query},
            )


def create_search_tool(api_key: str) -> BochaAISearchTool:
    """创建博查 AI 搜索工具"""
    return BochaAISearchTool(api_key=api_key)


if __name__ == "__main__":
    import asyncio

    async def test():
        tool = create_search_tool("YOUR_API_KEY_HERE")
        result = await tool.execute({"query": "贵州茅台", "count": 3})
        print(f"成功: {result.success}")

    asyncio.run(test())
