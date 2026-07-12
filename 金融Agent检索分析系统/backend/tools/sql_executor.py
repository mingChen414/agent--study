"""
SQL 执行器（带权限检查）

在执行 SQL 之前检查用户权限，阻止越权操作。
这是安全的最后一道防线。
"""

import re
import sqlite3
from typing import Any, Dict, Optional, Tuple

import sys
sys.path.append("D:\\pi agent\\金融Agent检索分析系统\\backend")

from database.sql_db import get_db


# ==================== SQL 操作分类 ====================

# 读操作（SELECT）
READ_OPS = ["SELECT", "PRAGMA", "EXPLAIN"]

# 写操作（INSERT/UPDATE/DELETE）
WRITE_OPS = ["INSERT", "UPDATE", "DELETE", "REPLACE"]

# 危险操作（DROP/ALTER/TRUNCATE）
DANGEROUS_OPS = ["DROP", "ALTER", "TRUNCATE", "CREATE"]


def classify_sql(sql: str) -> str:
    """
    分类 SQL 操作类型

    Args:
        sql: SQL 语句

    Returns:
        操作类型：read/write/dangerous/unknown
    """
    # 去除空白，转大写
    sql_clean = sql.strip().upper()

    # 检查危险操作（优先级最高）
    for op in DANGEROUS_OPS:
        if sql_clean.startswith(op):
            return "dangerous"

    # 检查写操作
    for op in WRITE_OPS:
        if sql_clean.startswith(op):
            return "write"

    # 检查读操作
    for op in READ_OPS:
        if sql_clean.startswith(op):
            return "read"

    return "unknown"


# ==================== 权限检查 ====================

def check_sql_permission(role: str, sql: str) -> Tuple[bool, str]:
    """
    检查角色是否有权执行该 SQL

    Args:
        role: 用户角色
        sql: SQL 语句

    Returns:
        (是否允许, 原因)
    """
    db = get_db()
    op_type = classify_sql(sql)

    # 管理员可以执行任何操作
    if role == "admin":
        return True, "管理员权限"

    # 检查危险操作（任何非 admin 都不允许）
    if op_type == "dangerous":
        return False, f"禁止执行危险操作: {sql.split()[0]}"

    # 检查写操作
    if op_type == "write":
        if db.check_permission(role, "tool:database:write"):
            return True, "有写入权限"
        else:
            return False, "无写入权限，只有 analyst 和 admin 可以写入"

    # 检查读操作
    if op_type == "read":
        if db.check_permission(role, "tool:database:read"):
            return True, "有读取权限"
        else:
            return False, "无读取权限"

    # 未知操作，拒绝
    return False, f"未知的 SQL 操作类型: {op_type}"


# ==================== 安全 SQL 执行器 ====================

class SafeSQLExecutor:
    """
    安全的 SQL 执行器

    在执行前检查权限，阻止越权操作。
    """

    def __init__(self, role: str, user_id: int = None):
        """
        初始化执行器

        Args:
            role: 用户角色
            user_id: 用户ID（用于审计）
        """
        self.role = role
        self.user_id = user_id
        self.db = get_db()

    def execute(self, sql: str, params: tuple = None) -> Dict[str, Any]:
        """
        执行 SQL（带权限检查）

        Args:
            sql: SQL 语句
            params: 查询参数

        Returns:
            执行结果
        """
        # 1. 检查权限
        allowed, reason = check_sql_permission(self.role, sql)
        if not allowed:
            # 记录越权尝试
            self._log_unauthorized(sql, reason)
            return {
                "success": False,
                "error": f"权限不足: {reason}",
                "sql": sql,
                "blocked": True,
            }

        # 2. 执行 SQL
        try:
            conn = self.db._get_connection()
            cursor = conn.cursor()

            if params:
                cursor.execute(sql, params)
            else:
                cursor.execute(sql)

            # 根据操作类型返回不同结果
            op_type = classify_sql(sql)

            if op_type == "read":
                # 读操作：返回查询结果
                rows = cursor.fetchall()
                result = [dict(row) for row in rows]
                conn.close()
                return {
                    "success": True,
                    "result": result,
                    "count": len(result),
                    "sql": sql,
                }
            else:
                # 写操作：提交并返回影响行数
                conn.commit()
                affected = cursor.rowcount
                conn.close()
                return {
                    "success": True,
                    "affected_rows": affected,
                    "sql": sql,
                }

        except Exception as e:
            return {
                "success": False,
                "error": f"执行失败: {str(e)}",
                "sql": sql,
            }

    def _log_unauthorized(self, sql: str, reason: str):
        """记录越权尝试"""
        if self.user_id:
            self.db.log_audit(
                user_id=self.user_id,
                action="unauthorized_sql",
                target=sql[:100],
                details=reason,
            )


# ==================== 便捷函数 ====================

def safe_execute_sql(role: str, sql: str, user_id: int = None,
                     params: tuple = None) -> Dict[str, Any]:
    """
    安全执行 SQL 的便捷函数

    Args:
        role: 用户角色
        sql: SQL 语句
        user_id: 用户ID
        params: 查询参数

    Returns:
        执行结果
    """
    executor = SafeSQLExecutor(role, user_id)
    return executor.execute(sql, params)


# ==================== 测试 ====================

if __name__ == "__main__":
    print("=" * 60)
    print("SQL 执行器安全测试")
    print("=" * 60)

    # 测试1：分类 SQL
    print("\n1. SQL 操作分类")
    test_sqls = [
        "SELECT * FROM stocks",
        "INSERT INTO stocks (code, name) VALUES ('000001', '平安银行')",
        "UPDATE stocks SET name = '平安银行' WHERE code = '000001'",
        "DELETE FROM stocks WHERE code = '000001'",
        "DROP TABLE stocks",
    ]
    for sql in test_sqls:
        op_type = classify_sql(sql)
        print(f"  {sql[:40]}... → {op_type}")

    # 测试2：权限检查
    print("\n2. 权限检查")
    test_cases = [
        ("user", "SELECT * FROM stocks"),
        ("user", "INSERT INTO stocks VALUES (1, 'test')"),
        ("analyst", "SELECT * FROM stocks"),
        ("analyst", "INSERT INTO stocks VALUES (1, 'test')"),
        ("user", "DROP TABLE stocks"),
    ]
    for role, sql in test_cases:
        allowed, reason = check_sql_permission(role, sql)
        status = "✅ 允许" if allowed else "❌ 拒绝"
        print(f"  {role}: {sql[:30]}... → {status} ({reason})")

    # 测试3：实际执行
    print("\n3. 实际执行测试")
    db = get_db()
    db.create_user("test_analyst", "123", "analyst", "测试分析师")
    user = db.authenticate_user("test_analyst", "123")

    # 分析师执行 SELECT
    result = safe_execute_sql("analyst", "SELECT * FROM stocks", user["id"])
    print(f"  analyst SELECT: {result['success']} ({result.get('count', 0)} rows)")

    # 普通用户尝试 INSERT
    result = safe_execute_sql("user", "INSERT INTO stocks (code, name) VALUES ('999999', '测试')", user["id"])
    print(f"  user INSERT: {result['success']} (blocked={result.get('blocked', False)})")

    # 普通用户尝试 DROP
    result = safe_execute_sql("user", "DROP TABLE stocks", user["id"])
    print(f"  user DROP: {result['success']} (blocked={result.get('blocked', False)})")

    print()
    print("=" * 60)
    print("测试完成")
    print("=" * 60)
