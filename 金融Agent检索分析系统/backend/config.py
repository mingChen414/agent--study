"""
配置管理模块

从 .env 文件读取环境变量，统一管理所有配置。

使用方法：
    from config import QWEN_API_KEY, BOCHA_API_KEY
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# ==================== 加载 .env 文件 ====================
# 查找 backend 目录下的 .env 文件
backend_dir = Path(__file__).parent
env_path = backend_dir / ".env"

# 加载环境变量
if env_path.exists():
    load_dotenv(env_path)
    print(f"[配置] 已加载 .env 文件: {env_path}")
else:
    print(f"[配置] 未找到 .env 文件: {env_path}")


# ==================== 通义千问配置 ====================

# API Key
QWEN_API_KEY = os.getenv("QWEN_API_KEY", "")

# API 地址
QWEN_BASE_URL = os.getenv("QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")

# 模型名称
QWEN_MODEL = os.getenv("QWEN_MODEL", "qwen-plus")


# ==================== 博查搜索配置 ====================

# API Key
BOCHA_API_KEY = os.getenv("BOCHA_API_KEY", "")


# ==================== 后端服务配置 ====================

# 服务地址
BACKEND_HOST = os.getenv("BACKEND_HOST", "127.0.0.1")

# 服务端口
BACKEND_PORT = int(os.getenv("BACKEND_PORT", "8000"))


# ==================== 配置验证 ====================

def validate_config():
    """验证必要配置是否已设置"""
    errors = []

    if not QWEN_API_KEY:
        errors.append("QWEN_API_KEY 未设置")
    if not BOCHA_API_KEY:
        errors.append("BOCHA_API_KEY 未设置")

    if errors:
        print("[配置] 警告: 以下配置未设置:")
        for error in errors:
            print(f"  - {error}")
        return False

    print("[配置] 所有必要配置已就绪")
    return True


# 运行时验证
if __name__ == "__main__":
    print("=" * 50)
    print("配置信息:")
    print("=" * 50)
    print(f"通义千问模型: {QWEN_MODEL}")
    print(f"通义千问地址: {QWEN_BASE_URL}")
    print(f"通义千问 Key: {QWEN_API_KEY[:10]}..." if QWEN_API_KEY else "通义千问 Key: 未设置")
    print(f"博查 Key: {BOCHA_API_KEY[:10]}..." if BOCHA_API_KEY else "博查 Key: 未设置")
    print()
    validate_config()
