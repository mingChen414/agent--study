"""
金融 Agent 检索分析系统 - 后端 API 服务

使用 FastAPI 提供 REST API 和 SSE 流式接口。
集成用户认证和权限检查。
"""

import asyncio
import json
import os
import sys
from datetime import datetime
from typing import AsyncGenerator, Dict, Optional

from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

# 添加 backend 目录到路径
sys.path.append("D:\\pi agent\\金融Agent检索分析系统\\backend")

from auth import (
    create_token, verify_token, revoke_token,
    get_current_user, require_auth, check_tool_permission
)
from database.sql_db import get_db
from config import QWEN_API_KEY, QWEN_BASE_URL, QWEN_MODEL, BOCHA_API_KEY

# 导入 Agent 和工具
from picoagents import Agent
from picoagents.llm import OpenAIChatCompletionClient
from tools.search_tool import create_search_tool

# ==================== 模拟数据 ====================

STOCK_DATA = {
    "600519": {"name": "贵州茅台", "price": 1850.00, "change": 45.00, "change_percent": "+2.5%"},
    "000858": {"name": "五粮液", "price": 168.50, "change": 3.00, "change_percent": "+1.8%"},
    "002594": {"name": "比亚迪", "price": 265.80, "change": -2.15, "change_percent": "-0.8%"},
    "300750": {"name": "宁德时代", "price": 210.50, "change": 3.12, "change_percent": "+1.5%"},
    "601318": {"name": "中国平安", "price": 52.30, "change": 0.85, "change_percent": "+1.65%"},
    "000001": {"name": "平安银行", "price": 12.85, "change": 0.25, "change_percent": "+1.98%"},
}

# ==================== 初始化 Agent ====================

# 创建 LLM 客户端
llm_client = OpenAIChatCompletionClient(
    model=QWEN_MODEL,
    api_key=QWEN_API_KEY,
    base_url=QWEN_BASE_URL,
)

# 创建搜索工具
search_tool = create_search_tool(BOCHA_API_KEY)

# 系统提示词
SYSTEM_PROMPT = """你是一个专业的金融分析师助手。

## 核心规则
1. 涉及实时数据（股价、新闻、研报）时，必须调用 search 工具获取，绝对不要编造
2. 先获取数据，再给出分析结论
3. 回答简洁专业

## 工具使用指南
- 用户问股票价格/行情 → 调用 search
- 用户问新闻/研报/公告 → 调用 search
- 用户问分析/建议 → 先调用 search 获取数据，再基于数据回答"""

# 创建主 Agent
finance_agent = Agent(
    name="financial_analyst",
    description="金融分析师助手，能够搜索网络信息、查询股票行情、进行金融计算",
    instructions=SYSTEM_PROMPT,
    model_client=llm_client,
    tools=[search_tool],
    max_iterations=3,
)

# ==================== 任务管理 ====================

# 活跃任务 {session_id: {"cancelled": False, "content": ""}}
active_tasks: Dict[str, Dict] = {}

# ==================== 数据模型 ====================

class LoginRequest(BaseModel):
    """登录请求"""
    username: str
    password: str

class RegisterRequest(BaseModel):
    """注册请求"""
    username: str
    password: str
    role: str = "user"
    display_name: Optional[str] = None
    email: Optional[str] = None

class LoginResponse(BaseModel):
    """登录响应"""
    token: str
    user: dict

class ChatRequest(BaseModel):
    """聊天请求"""
    message: str
    session_id: Optional[str] = None

class ChatResponse(BaseModel):
    """聊天响应"""
    role: str
    content: str
    timestamp: str
    tool_calls: Optional[list] = None

class StockResponse(BaseModel):
    """股票响应"""
    code: str
    name: str
    price: float
    change: float
    change_percent: str
    timestamp: str

# ==================== FastAPI 应用 ====================

app = FastAPI(title="金融 Agent API", version="1.0.0")

# CORS 配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ==================== 基础 API ====================

@app.get("/")
async def root():
    """根路径"""
    return {"message": "金融 Agent 检索分析系统 API", "version": "1.0.0"}

@app.get("/api/health")
async def health():
    """健康检查"""
    return {"status": "ok", "timestamp": datetime.now().isoformat()}

# ==================== 认证 API ====================

@app.post("/api/auth/login")
async def login(request: LoginRequest):
    """用户登录"""
    db = get_db()
    user = db.authenticate_user(request.username, request.password)

    if not user:
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    # 创建 token
    token = create_token(user["id"], user["username"], user["role"])

    # 记录审计日志
    db.log_audit(user["id"], "login", details=f"用户 {user['username']} 登录")

    return LoginResponse(
        token=token,
        user={
            "id": user["id"],
            "username": user["username"],
            "role": user["role"],
            "display_name": user["display_name"],
        }
    )

@app.post("/api/auth/register")
async def register(request: RegisterRequest):
    """用户注册"""
    db = get_db()

    # 验证角色
    valid_roles = ["user", "analyst", "trader"]
    if request.role not in valid_roles:
        raise HTTPException(status_code=400, detail=f"无效的角色，可选: {', '.join(valid_roles)}")

    # 创建用户
    success = db.create_user(
        username=request.username,
        password=request.password,
        role=request.role,
        display_name=request.display_name or request.username,
        email=request.email,
    )

    if not success:
        raise HTTPException(status_code=400, detail="用户名已存在")

    # 自动登录
    user = db.authenticate_user(request.username, request.password)
    token = create_token(user["id"], user["username"], user["role"])

    # 记录审计日志
    db.log_audit(user["id"], "register", details=f"新用户 {user['username']} 注册，角色: {user['role']}")

    return LoginResponse(
        token=token,
        user={
            "id": user["id"],
            "username": user["username"],
            "role": user["role"],
            "display_name": user["display_name"],
        }
    )

@app.post("/api/auth/logout")
async def logout(request: Request):
    """用户登出"""
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header[7:]
        revoke_token(token)

    return {"message": "已登出"}

@app.get("/api/auth/me")
async def get_me(user: dict = Depends(require_auth)):
    """获取当前用户信息"""
    return {
        "id": user["user_id"],
        "username": user["username"],
        "role": user["role"],
    }

# ==================== 聊天 API（需要登录）====================

class ChatRequest(BaseModel):
    """聊天请求"""
    message: str
    conversation_id: Optional[int] = None

@app.post("/api/chat")
async def chat(request: ChatRequest, user: dict = Depends(require_auth)):
    """非流式聊天接口（需要登录）"""
    role = user["role"]
    db = get_db()

    # 如果没有对话ID，创建新对话
    conv_id = request.conversation_id
    if not conv_id:
        # 用消息前20个字符作为标题
        title = request.message[:20] + ("..." if len(request.message) > 20 else "")
        conv_id = db.create_conversation(user["user_id"], title)

    # 保存用户消息
    db.add_message(conv_id, "user", request.message)

    # Agent 处理
    response_content = await process_message(request.message, role)

    # 保存助手消息
    db.add_message(conv_id, "assistant", response_content)

    return {
        "conversation_id": conv_id,
        "role": "assistant",
        "content": response_content,
        "timestamp": datetime.now().isoformat(),
    }

@app.post("/api/chat/stream")
async def chat_stream(request: ChatRequest, user: dict = Depends(require_auth)):
    """流式聊天接口（需要登录）"""
    role = user["role"]
    db = get_db()

    # 如果没有对话ID，创建新对话
    conv_id = request.conversation_id
    if not conv_id:
        title = request.message[:20] + ("..." if len(request.message) > 20 else "")
        conv_id = db.create_conversation(user["user_id"], title)

    # 保存用户消息
    db.add_message(conv_id, "user", request.message)

    # 创建任务会话ID
    session_id = f"{user['user_id']}_{conv_id}"
    active_tasks[session_id] = {"cancelled": False, "content": ""}

    async def event_generator() -> AsyncGenerator[str, None]:
        try:
            # 发送对话ID
            yield f"data: {json.dumps({'type': 'conversation_id', 'content': str(conv_id)})}\n\n"
            yield f"data: {json.dumps({'type': 'start', 'content': '正在思考...'})}\n\n"

            response_content = await process_message(request.message, role)

            # 保存完整回复
            active_tasks[session_id]["content"] = response_content

            # 流式输出，检查是否被取消
            for char in response_content:
                if active_tasks.get(session_id, {}).get("cancelled"):
                    # 被取消，输出已有的内容并结束
                    break
                yield f"data: {json.dumps({'type': 'token', 'content': char})}\n\n"
                await asyncio.sleep(0.02)

            # 保存助手消息（保存已输出的内容）
            saved_content = active_tasks[session_id]["content"]
            db.add_message(conv_id, "assistant", saved_content)

            yield f"data: {json.dumps({'type': 'done', 'content': ''})}\n\n"
        finally:
            # 清理任务
            active_tasks.pop(session_id, None)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )

@app.post("/api/chat/cancel")
async def cancel_chat(request: Request, user: dict = Depends(require_auth)):
    """取消当前任务"""
    body = await request.json()
    conv_id = body.get("conversation_id")

    if conv_id:
        session_id = f"{user['user_id']}_{conv_id}"
        if session_id in active_tasks:
            active_tasks[session_id]["cancelled"] = True
            return {"message": "任务已取消"}

    return {"message": "未找到活跃任务"}

# ==================== 对话管理 API ====================

@app.get("/api/conversations")
async def list_conversations(user: dict = Depends(require_auth)):
    """获取用户的所有对话"""
    db = get_db()
    conversations = db.get_user_conversations(user["user_id"])
    return {"conversations": conversations}

@app.post("/api/conversations")
async def create_conversation(user: dict = Depends(require_auth)):
    """创建新对话"""
    db = get_db()
    conv_id = db.create_conversation(user["user_id"])
    return {"id": conv_id, "title": "新对话"}

@app.get("/api/conversations/{conv_id}/messages")
async def get_messages(conv_id: int, user: dict = Depends(require_auth)):
    """获取对话的所有消息"""
    db = get_db()
    messages = db.get_conversation_messages(conv_id)
    return {"messages": messages}

@app.delete("/api/conversations/{conv_id}")
async def delete_conversation(conv_id: int, user: dict = Depends(require_auth)):
    """删除对话"""
    db = get_db()
    db.delete_conversation(conv_id)
    return {"message": "已删除"}

# ==================== 股票 API ====================

@app.get("/api/stock/{code}")
async def get_stock(code: str, user: dict = Depends(require_auth)):
    """获取股票行情（需要登录）"""
    db = get_db()
    stock = db.get_stock(code)

    if not stock:
        raise HTTPException(status_code=404, detail=f"未找到股票 {code}")

    price = db.get_latest_price(code)

    return {
        "code": stock["code"],
        "name": stock["name"],
        "market": stock["market"],
        "industry": stock["industry"],
        "price": price.get("price") if price else None,
        "pe_ratio": price.get("pe_ratio") if price else None,
    }

@app.get("/api/stock/search")
async def search_stock(q: str, user: dict = Depends(require_auth)):
    """搜索股票（需要登录）"""
    db = get_db()
    results = db.search_stocks(q)
    return {"results": results}

# ==================== 管理 API（需要管理员权限）====================

@app.get("/api/admin/users")
async def list_users(user: dict = Depends(require_auth)):
    """获取用户列表（需要 admin 权限）"""
    db = get_db()

    # 检查权限
    if not db.check_permission(user["role"], "admin:manage"):
        raise HTTPException(status_code=403, detail="需要管理员权限")

    conn = db._get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, username, role, display_name, email, is_active, created_at FROM users")
    users = [dict(row) for row in cursor.fetchall()]
    conn.close()

    return {"users": users}

# ==================== 辅助函数 ====================

async def process_message(message: str, user_role: str = "user") -> str:
    """
    处理用户消息，生成回复。

    使用真实的 picoagents Agent 处理消息。
    """
    try:
        # 使用 Agent 处理消息
        response = await finance_agent.run(message)
        return response.messages[-1].content
    except Exception as e:
        return f"处理消息时出错: {str(e)}"

# ==================== 启动 ====================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
