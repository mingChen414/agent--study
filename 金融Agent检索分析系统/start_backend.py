"""
启动后端服务
"""
import sys
import uvicorn

sys.path.insert(0, 'D:\\pi agent\\金融Agent检索分析系统\\backend')
from main import app

print("启动后端服务...")
print("访问地址: http://localhost:8000")
print("API 文档: http://localhost:8000/docs")
print()

uvicorn.run(app, host="127.0.0.1", port=8000)
