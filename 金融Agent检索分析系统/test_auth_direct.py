"""
直接测试认证和权限（不需要启动服务器）
"""

import sys
sys.path.append("D:\\pi agent\\金融Agent检索分析系统\\backend")

from database.sql_db import get_db
from auth import create_token, verify_token, check_tool_permission


def main():
    print("=" * 60)
    print("认证和权限系统测试（直接测试）")
    print("=" * 60)

    # 1. 创建用户
    print("\n1. 创建测试用户")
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

    # 2. 测试登录
    print("\n2. 测试登录")
    user = db.authenticate_user("analyst1", "analyst123")
    if user:
        print(f"  analyst1 登录成功: {user['username']} (role={user['role']})")
    else:
        print("  登录失败")

    # 3. 测试 Token
    print("\n3. 测试 Token 生成和验证")
    if user:
        token = create_token(user["id"], user["username"], user["role"])
        print(f"  生成 Token: {token[:20]}...")

        token_info = verify_token(token)
        if token_info:
            print(f"  验证 Token: user_id={token_info['user_id']}, role={token_info['role']}")
        else:
            print("  Token 验证失败")

    # 4. 测试权限
    print("\n4. 测试权限检查")

    print("\n  analyst1 的权限:")
    print(f"    能用 search: {check_tool_permission('analyst', 'search')}")
    print(f"    能用 calculate: {check_tool_permission('analyst', 'calculate')}")
    print(f"    能用 database_read: {check_tool_permission('analyst', 'database_read')}")
    print(f"    能用 database_write: {check_tool_permission('analyst', 'database_write')}")
    print(f"    能用 report_write: {check_tool_permission('analyst', 'report_write')}")

    print("\n  user1 的权限:")
    print(f"    能用 search: {check_tool_permission('user', 'search')}")
    print(f"    能用 calculate: {check_tool_permission('user', 'calculate')}")
    print(f"    能用 database_read: {check_tool_permission('user', 'database_read')}")
    print(f"    能用 database_write: {check_tool_permission('user', 'database_write')}")
    print(f"    能用 report_write: {check_tool_permission('user', 'report_write')}")

    print("\n  admin 的权限:")
    print(f"    能用 search: {check_tool_permission('admin', 'search')}")
    print(f"    能用 database_write: {check_tool_permission('admin', 'database_write')}")
    print(f"    能用 report_write: {check_tool_permission('admin', 'report_write')}")

    # 5. 模拟越权测试
    print("\n5. 模拟越权测试")
    print("  user1 尝试使用 database_write 工具:")
    if check_tool_permission("user", "database_write"):
        print("    结果: 允许（错误！）")
    else:
        print("    结果: 拒绝（正确！）")

    print("  analyst1 尝试使用 database_write 工具:")
    if check_tool_permission("analyst", "database_write"):
        print("    结果: 允许（正确！）")
    else:
        print("    结果: 拒绝（错误！）")

    print()
    print("=" * 60)
    print("测试完成")
    print("=" * 60)


if __name__ == "__main__":
    main()
