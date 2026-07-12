"""
测试认证和权限系统
"""

import sys
sys.path.append("D:\\pi agent\\金融Agent检索分析系统\\backend")

import requests

BASE_URL = "http://localhost:8000"

# ==================== 1. 创建测试用户 ====================

def create_test_users():
    """创建测试用户"""
    print("=" * 60)
    print("1. 创建测试用户")
    print("=" * 60)

    from database.sql_db import get_db
    db = get_db()

    users = [
        ("admin", "admin123", "admin", "管理员"),
        ("analyst1", "analyst123", "analyst", "分析师张三"),
        ("user1", "user123", "user", "普通用户李四"),
    ]

    for username, password, role, display_name in users:
        success = db.create_user(username, password, role, display_name)
        status = "成功" if success else "已存在"
        print(f"  创建用户 {username} ({role}): {status}")

    # 插入测试股票
    db.insert_stock("600519", "贵州茅台", "A股", "白酒")
    db.insert_stock("000858", "五粮液", "A股", "白酒")
    db.insert_stock("002594", "比亚迪", "A股", "新能源汽车")
    print("  插入测试股票: 3只")


# ==================== 2. 测试登录 ====================

def test_login(username, password):
    """测试登录"""
    response = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"username": username, "password": password}
    )

    if response.status_code == 200:
        data = response.json()
        return data["token"], data["user"]
    else:
        print(f"  登录失败: {response.status_code} {response.json().get('detail', '')}")
        return None, None


# ==================== 3. 测试 API 访问 ====================

def test_api(token, endpoint, method="GET", data=None):
    """测试 API 访问"""
    headers = {"Authorization": f"Bearer {token}"}

    if method == "GET":
        response = requests.get(f"{BASE_URL}{endpoint}", headers=headers)
    else:
        response = requests.post(f"{BASE_URL}{endpoint}", headers=headers, json=data)

    return response.status_code, response.json()


# ==================== 主测试 ====================

def main():
    print("=" * 60)
    print("认证和权限系统测试")
    print("=" * 60)

    # 1. 创建用户
    create_test_users()

    print()
    print("=" * 60)
    print("2. 测试登录")
    print("=" * 60)

    # 测试登录
    token_admin, user_admin = test_login("admin", "admin123")
    token_analyst, user_analyst = test_login("analyst1", "analyst123")
    token_user, user_user = test_login("user1", "user123")

    if token_admin:
        print(f"  admin 登录成功: {user_admin['role']}")
    if token_analyst:
        print(f"  analyst1 登录成功: {user_analyst['role']}")
    if token_user:
        print(f"  user1 登录成功: {user_user['role']}")

    print()
    print("=" * 60)
    print("3. 测试权限限制")
    print("=" * 60)

    # 测试1：查询股票（所有角色都可以）
    print("\n--- 测试1：查询股票（所有角色都可以）---")
    if token_user:
        status, data = test_api(token_user, "/api/stock/600519")
        print(f"  user1 查询股票: {status} {'成功' if status == 200 else '失败'}")

    # 测试2：聊天（需要登录）
    print("\n--- 测试2：聊天（需要登录）---")
    if token_user:
        status, data = test_api(token_user, "/api/chat", "POST", {"message": "你好"})
        print(f"  user1 聊天: {status} {'成功' if status == 200 else '失败'}")

    # 测试3：管理员列表（需要 admin 权限）
    print("\n--- 测试3：管理员列表（需要 admin 权限）---")
    if token_user:
        status, data = test_api(token_user, "/api/admin/users")
        print(f"  user1 访问管理员列表: {status} {'成功' if status == 200 else '失败'}")
        if status == 403:
            print(f"    正确拦截: {data.get('detail', '')}")

    if token_analyst:
        status, data = test_api(token_analyst, "/api/admin/users")
        print(f"  analyst1 访问管理员列表: {status} {'成功' if status == 200 else '失败'}")
        if status == 403:
            print(f"    正确拦截: {data.get('detail', '')}")

    if token_admin:
        status, data = test_api(token_admin, "/api/admin/users")
        print(f"  admin 访问管理员列表: {status} {'成功' if status == 200 else '失败'}")

    # 测试4：未登录访问
    print("\n--- 测试4：未登录访问 ---")
    status, data = test_api("invalid_token", "/api/stock/600519")
    print(f"  无效 token 访问: {status} {'成功' if status == 200 else '失败'}")
    if status == 401:
        print(f"    正确拦截: {data.get('detail', '')}")

    print()
    print("=" * 60)
    print("测试完成")
    print("=" * 60)


if __name__ == "__main__":
    main()
