"""
认证与授权模块

处理用户登录、token 验证、权限检查。
"""

import hashlib
import json
import time
from datetime import datetime
from typing import Optional

from fastapi import HTTPException, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

# 导入数据库
import sys
sys.path.append("D:\\pi agent\\金融Agent检索分析系统\\backend")
from database.sql_db import get_db


# ==================== 简易 Token 管理 ====================
# 注意：生产环境应该用 JWT（PyJWT 库）

# Token 存储（内存，重启会丢失）
_tokens = {}  # {token: {user_id, username, role, expire_time}}


def create_token(user_id: int, username: str, role: str, expire_hours: int = 24) -> str:
    """
    创建 Token

    Args:
        user_id: 用户ID
        username: 用户名
        role: 角色
        expire_hours: 过期时间（小时）

    Returns:
        token 字符串
    """
    # 生成 token（简化版，实际应用用 JWT）
    token_data = f"{user_id}:{username}:{role}:{time.time()}"
    token = hashlib.sha256(token_data.encode()).hexdigest()

    # 存储 token
    _tokens[token] = {
        "user_id": user_id,
        "username": username,
        "role": role,
        "expire_time": time.time() + expire_hours * 3600,
    }

    return token


def verify_token(token: str) -> Optional[dict]:
    """
    验证 Token

    Returns:
        用户信息 或 None
    """
    if token not in _tokens:
        return None

    token_info = _tokens[token]

    # 检查是否过期
    if time.time() > token_info["expire_time"]:
        del _tokens[token]
        return None

    return token_info


def revoke_token(token: str) -> bool:
    """撤销 Token（登出）"""
    if token in _tokens:
        del _tokens[token]
        return True
    return False


# ==================== FastAPI 安全方案 ====================

security = HTTPBearer(auto_error=False)


async def get_current_user(request: Request) -> Optional[dict]:
    """
    从请求中获取当前用户

    优先从 Header 获取 token，其次从 Cookie 获取
    """
    # 从 Header 获取 token
    auth_header = request.headers.get("Authorization")
    token = None

    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header[7:]

    # 如果 Header 没有，从 Cookie 获取
    if not token:
        token = request.cookies.get("access_token")

    if not token:
        return None

    return verify_token(token)


async def require_auth(request: Request) -> dict:
    """
    要求登录（未登录返回 401）
    """
    user = await get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="未登录或 token 已过期")
    return user


async def require_permission(permission: str):
    """
    装饰器：要求特定权限

    用法：
        @app.get("/api/admin/users")
        async def list_users(user = Depends(require_permission("admin:manage")))
    """
    async def checker(request: Request):
        user = await require_auth(request)
        db = get_db()

        if not db.check_permission(user["role"], permission):
            raise HTTPException(
                status_code=403,
                detail=f"权限不足：需要 {permission} 权限"
            )
        return user

    return checker


# ==================== 权限检查函数 ====================

def check_tool_permission(role: str, tool_name: str) -> bool:
    """
    检查角色是否有权使用某个工具

    Args:
        role: 用户角色
        tool_name: 工具名称

    Returns:
        是否有权限
    """
    db = get_db()

    # 工具到权限的映射
    tool_permission_map = {
        "search": "tool:search",
        "calculate": "tool:calculate",
        "query_stock": "query:stock:public",
        "query_stock_detail": "query:stock:detail",
        "database_read": "tool:database:read",
        "database_write": "tool:database:write",
        "report_read": "query:report:read",
        "report_write": "query:report:write",
    }

    permission = tool_permission_map.get(tool_name, f"tool:{tool_name}")
    return db.check_permission(role, permission)


def check_sql_permission(role: str, sql_operation: str) -> bool:
    """
    检查角色是否有权执行 SQL 操作

    Args:
        role: 用户角色
        sql_operation: SQL 操作类型（SELECT/INSERT/UPDATE/DELETE）

    Returns:
        是否有权限
    """
    db = get_db()

    operation_permission_map = {
        "SELECT": "tool:database:read",
        "INSERT": "tool:database:write",
        "UPDATE": "tool:database:write",
        "DELETE": "tool:database:write",  # 删除需要更高权限
    }

    permission = operation_permission_map.get(sql_operation.upper(), "")
    return db.check_permission(role, permission)


# ==================== 测试 ====================

if __name__ == "__main__":
    print("=" * 50)
    print("测试认证模块")
    print("=" * 50)

    db = get_db()

    # 创建测试用户
    db.create_user("admin", "admin123", "admin", "管理员")
    db.create_user("analyst1", "analyst123", "analyst", "分析师")

    # 测试登录
    print("\n1. 测试登录")
    user = db.authenticate_user("analyst1", "analyst123")
    print(f"用户信息: {user}")

    # 创建 token
    token = create_token(user["id"], user["username"], user["role"])
    print(f"Token: {token[:20]}...")

    # 验证 token
    token_info = verify_token(token)
    print(f"Token 验证: {token_info}")

    # 测试权限检查
    print("\n2. 测试权限检查")
    print(f"analyst 能用 search: {check_tool_permission('analyst', 'search')}")
    print(f"analyst 能用 database_write: {check_tool_permission('analyst', 'database_write')}")
    print(f"user 能用 database_write: {check_tool_permission('user', 'database_write')}")
