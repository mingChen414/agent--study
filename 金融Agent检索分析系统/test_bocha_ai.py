"""
测试博查 AI Search API（Agent 模式）
"""

import asyncio
import httpx
import json

API_KEY = "sk-749a94d53d4848349acfd6be7487f437"
QUERY = "贵州茅台"


async def test_web_search():
    """测试 /v1/web-search"""
    print("=" * 60)
    print("【模式1】/v1/web-search（基础搜索）")
    print("=" * 60)

    url = "https://api.bochaai.com/v1/web-search"
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "query": QUERY,
        "count": 3,
        "summary": True,
    }

    async with httpx.AsyncClient() as client:
        response = await client.post(url, headers=headers, json=payload, timeout=30)

    data = response.json()
    inner_data = data.get("data", {})
    web_pages = inner_data.get("webPages", {})
    results = web_pages.get("value", [])

    print(f"返回结果数: {len(results)}")
    for i, item in enumerate(results[:2], 1):
        print(f"\n[{i}] {item.get('name', '无标题')}")
        print(f"    摘要: {item.get('snippet', '无')[:100]}...")
        print(f"    完整摘要: {item.get('summary', '无')[:150]}...")


async def test_ai_search():
    """测试 /v1/ai-search"""
    print("\n" + "=" * 60)
    print("【模式2】/v1/ai-search（AI 搜索 / Agent 模式）")
    print("=" * 60)

    url = "https://api.bochaai.com/v1/ai-search"
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "query": QUERY,
        "count": 3,
        "answer": True,   # 开启 AI 回答
        "stream": False,
    }

    async with httpx.AsyncClient() as client:
        response = await client.post(url, headers=headers, json=payload, timeout=60)

    print(f"状态码: {response.status_code}")
    data = response.json()
    print(f"\n完整响应:")
    print(json.dumps(data, ensure_ascii=False, indent=2)[:2000])


async def main():
    print("博查搜索 API 对比测试")
    print(f"查询: {QUERY}")
    print()

    await test_web_search()
    await test_ai_search()


if __name__ == "__main__":
    asyncio.run(main())
