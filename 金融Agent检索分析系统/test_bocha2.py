"""
测试博查搜索 API - 调试版本
"""

import asyncio
import httpx
import json

API_KEY = "sk-749a94d53d4848349acfd6be7487f437"
QUERY = "贵州茅台"


async def test_web_search():
    """测试 Web Search API"""
    print("=" * 60)
    print("【测试】Web Search API")
    print("=" * 60)

    url = "https://api.bochaai.com/v1/web-search"
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
    }

    # 尝试不同的参数组合
    payloads = [
        {"query": QUERY, "count": 5, "summary": True},
        {"query": QUERY, "count": 5, "freshness": "noLimit", "summary": True},
        {"query": QUERY},
    ]

    for i, payload in enumerate(payloads, 1):
        print(f"\n--- 尝试 {i} ---")
        print(f"请求体: {json.dumps(payload, ensure_ascii=False)}")

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(url, headers=headers, json=payload, timeout=30)
                print(f"状态码: {response.status_code}")

                if response.status_code == 200:
                    data = response.json()
                    web_pages = data.get("webPages", {})
                    results = web_pages.get("value", [])
                    print(f"返回结果数: {len(results)}")

                    for j, item in enumerate(results[:3], 1):
                        print(f"  [{j}] {item.get('name', '无标题')}")
                else:
                    print(f"响应: {response.text[:200]}")

        except Exception as e:
            print(f"错误: {e}")

    return None


async def main():
    print("博查搜索 API 调试测试")
    print()

    await test_web_search()

    print()
    print("=" * 60)
    print("测试完成")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
