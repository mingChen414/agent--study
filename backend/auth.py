"""
认证与授权模块

处理用户登录、token 验证、权限检查。
"""

import secrets
import time
from typing import Optional

from fastapi import HTTPException, Request
from fastapi.security import HTTPBearer

from backend.database.sql_db import get_db
from backend.security import Principal, Role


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
    # 教学 MVP 使用密码学随机不透明 token；生产环境应替换为行内 SSO/OIDC。
    token = secrets.token_urlsafe(32)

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


async def require_principal(request: Request) -> Principal:
    """从 token 定位用户，并用数据库中的当前状态构建可信 Principal。

    token 中缓存的角色不参与最终授权，确保用户停用或降权后立即生效。
    """

    token_user = await require_auth(request)
    current_user = get_db().get_user(token_user["user_id"])
    if not current_user or not current_user.get("is_active"):
        raise HTTPException(status_code=401, detail="用户已停用或不存在")

    try:
        role = Role(current_user["role"])
    except (KeyError, ValueError) as error:
        raise HTTPException(status_code=403, detail="用户角色不受支持") from error

    return Principal(
        user_id=current_user["id"],
        username=current_user["username"],
        role=role,
        # 当前教学用户表没有机构字段；真实 SSO/权限平台接入后由服务端注入。
        organization_id=None,
    )
