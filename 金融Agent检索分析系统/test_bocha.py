"""
测试博查搜索 API 两种模式
"""

import asyncio
import httpx
import json

API_KEY = "sk-749a94d53d4848349acfd6be7487f437"
QUERY = "贵州茅台 2024年财报"


async def test_web_search():
    """测试 Web Search API（基础搜索）"""
    print("=" * 60)
    print("【模式1】Web Search API - 基础搜索")
    print("=" * 60)

    url = "https://api.bochaai.com/v1/web-search"
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "query": QUERY,
        "count": 3,
        "freshness": "oneMonth",
        "summary": True,
    }

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(url, headers=headers, json=payload, timeout=30)
            response.raise_for_status()

        data = response.json()

        # 解析结果
        web_pages = data.get("webPages", {})
        results = web_pages.get("value", [])

        print(f"\n查询: {QUERY}")
        print(f"返回结果数: {len(results)}")
        print()

        for i, item in enumerate(results, 1):
            print(f"[{i}] {item.get('name', '无标题')}")
            print(f"    链接: {item.get('url', '无链接')}")
            print(f"    来源: {item.get('siteName', '未知')}")
            print(f"    摘要: {item.get('snippet', '无摘要')[:100]}...")
            print()

        return data

    except Exception as e:
        print(f"错误: {e}")
        return None


async def test_agent_search():
    """测试 Agent Search API（智能搜索）"""
    print("=" * 60)
    print("【模式2】Agent Search API - 智能搜索")
    print("=" * 60)

    url = "https://api.bochaai.com/v1/agent-search"
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "query": QUERY,
        "count": 3,
        "freshness": "oneMonth",
    }

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(url, headers=headers, json=payload, timeout=30)
            response.raise_for_status()

        data = response.json()

        # 解析结果（Agent Search 返回格式可能不同）
        print(f"\n查询: {QUERY}")
        print(f"返回数据: {json.dumps(data, ensure_ascii=False, indent=2)[:500]}...")

        return data

    except Exception as e:
        print(f"错误: {e}")
        return None


async def main():
    print("博查搜索 API 测试")
    print("查询内容: " + QUERY)
    print()

    # 测试两种模式
    result1 = await test_web_search()
    print()
    result2 = await test_agent_search()

    print()
    print("=" * 60)
    print("测试完成")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
