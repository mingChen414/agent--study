"""
测试博查搜索 API - 查看完整响应
"""

import asyncio
import httpx
import json

API_KEY = "sk-749a94d53d4848349acfd6be7487f437"


async def test():
    print("=" * 60)
    print("查看完整 API 响应")
    print("=" * 60)

    url = "https://api.bochaai.com/v1/web-search"
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "query": "贵州茅台",
        "count": 5,
        "summary": True,
    }

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(url, headers=headers, json=payload, timeout=30)

        print(f"状态码: {response.status_code}")
        print(f"响应头: {dict(response.headers)}")
        print()
        print("完整响应:")
        print(json.dumps(response.json(), ensure_ascii=False, indent=2))

    except Exception as e:
        print(f"错误: {e}")


if __name__ == "__main__":
    asyncio.run(test())
