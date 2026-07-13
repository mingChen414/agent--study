"""从项目根目录启动后端服务。"""

import uvicorn

if __name__ == "__main__":
    print("启动后端服务...")
    print("访问地址: http://localhost:8000")
    print("API 文档: http://localhost:8000/docs")
    print()
    uvicorn.run("backend.main:app", host="127.0.0.1", port=8000)
