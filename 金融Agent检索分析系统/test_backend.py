"""
测试后端 API
"""
import requests
import time

# 等待后端启动
print("等待后端启动...")
time.sleep(2)

try:
    # 测试健康检查
    response = requests.get("http://localhost:8000/api/health")
    print(f"健康检查: {response.json()}")
except Exception as e:
    print(f"错误: {e}")
    print("后端可能未启动，请先运行: python backend/main.py")
