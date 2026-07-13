"""
SQLite 数据库模块

存储金融数据：
- 用户表（权限管理）
- 股票基本信息表
- 股票行情表
- 查询历史表
- 分析报告表
- 审计日志表
"""

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


# 数据库文件路径
DB_DIR = Path(__file__).parent.parent / "data"
DB_PATH = DB_DIR / "finance.db"


class SQLDatabase:
    """SQLite 数据库管理类"""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or str(DB_PATH)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._create_tables()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _create_tables(self):
        """创建数据表"""
        conn = self._get_connection()
        cursor = conn.cursor()

        # 1. 用户表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                display_name TEXT,
                email TEXT,
                is_active BOOLEAN DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_login TIMESTAMP
            )
        """)

        # 2. 角色权限表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS role_permissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                permission TEXT NOT NULL,
                description TEXT,
                UNIQUE(role, permission)
            )
        """)

        # 3. 股票基本信息表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stocks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                market TEXT,
                industry TEXT,
                list_date DATE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 4. 股票行情表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stock_prices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                stock_code TEXT NOT NULL,
                price REAL,
                change_amount REAL,
                change_percent TEXT,
                volume REAL,
                amount REAL,
                pe_ratio REAL,
                pb_ratio REAL,
                record_date DATE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (stock_code) REFERENCES stocks(code)
            )
        """)

        # 5. 对话表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                title TEXT DEFAULT '新对话',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        # 6. 消息表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER,
                turn INTEGER NOT NULL,              -- 消息轮次（1,2,3,4...）
                role TEXT NOT NULL,                 -- user / assistant
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (conversation_id) REFERENCES conversations(id)
            )
        """)

        # 5. 查询历史表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS query_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                session_id TEXT,
                user_query TEXT NOT NULL,
                agent_response TEXT,
                tools_used TEXT,
                response_time_ms INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        # 6. 分析报告表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS analysis_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                stock_code TEXT,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                report_type TEXT,
                is_public BOOLEAN DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        # 7. 审计日志表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                action TEXT NOT NULL,
                target TEXT,
                details TEXT,
                ip_address TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        # 初始化默认角色权限
        self._init_default_permissions(cursor)

        conn.commit()
        conn.close()

    def _init_default_permissions(self, cursor):
        """初始化默认角色权限"""
        permissions = {
            "user": [
                "query:stock:public",
                "query:news:public",
                "tool:search",
                "tool:calculate",
            ],
            "analyst": [
                "query:stock:public",
                "query:stock:detail",
                "query:news:public",
                "query:report:read",
                "query:report:write",
                "tool:search",
                "tool:calculate",
                "tool:database:read",
                "tool:database:write",
            ],
            "trader": [
                "query:stock:public",
                "query:stock:detail",
                "query:news:public",
                "tool:search",
                "tool:calculate",
                "trade:execute",
            ],
            "admin": [
                "*",
            ],
        }

        for role, perms in permissions.items():
            for perm in perms:
                cursor.execute("""
                    INSERT OR IGNORE INTO role_permissions (role, permission)
                    VALUES (?, ?)
                """, (role, perm))

    # ==================== 用户操作 ====================

    def create_user(self, username: str, password: str, role: str = "user",
                    display_name: str = None, email: str = None) -> bool:
        """创建用户"""
        try:
            # 密码哈希
            password_hash = hashlib.sha256(password.encode()).hexdigest()

            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO users (username, password_hash, role, display_name, email)
                VALUES (?, ?, ?, ?, ?)
            """, (username, password_hash, role, display_name, email))
            conn.commit()
            conn.close()
            return True
        except sqlite3.IntegrityError:
            print(f"用户 {username} 已存在")
            return False
        except Exception as e:
            print(f"创建用户失败: {e}")
            return False

    def authenticate_user(self, username: str, password: str) -> Optional[Dict]:
        """验证用户登录"""
        conn = self._get_connection()
        cursor = conn.cursor()

        password_hash = hashlib.sha256(password.encode()).hexdigest()

        cursor.execute("""
            SELECT id, username, role, display_name, email, is_active
            FROM users
            WHERE username = ? AND password_hash = ? AND is_active = 1
        """, (username, password_hash))

        row = cursor.fetchone()

        if row:
            # 更新最后登录时间
            cursor.execute("""
                UPDATE users SET last_login = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (row["id"],))
            conn.commit()

        conn.close()
        return dict(row) if row else None

    def get_user(self, user_id: int) -> Optional[Dict]:
        """获取用户信息"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, username, role, display_name, email, is_active, created_at, last_login
            FROM users WHERE id = ?
        """, (user_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    def get_user_by_username(self, username: str) -> Optional[Dict]:
        """通过用户名获取用户"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, username, role, display_name, email, is_active
            FROM users WHERE username = ?
        """, (username,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    # ==================== 权限操作 ====================

    def get_user_permissions(self, role: str) -> List[str]:
        """获取角色的所有权限"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT permission FROM role_permissions WHERE role = ?
        """, (role,))
        rows = cursor.fetchall()
        conn.close()
        return [row["permission"] for row in rows]

    def check_permission(self, role: str, permission: str) -> bool:
        """检查角色是否有某个权限"""
        # 管理员拥有所有权限
        if role == "admin":
            return True

        # 精确匹配
        if permission in self.get_user_permissions(role):
            return True

        # 检查通配符权限（如 tool:* 匹配 tool:search）
        permissions = self.get_user_permissions(role)
        for perm in permissions:
            if perm.endswith(":*"):
                # tool:* 匹配 tool:search
                prefix = perm[:-2]
                if permission.startswith(prefix + ":"):
                    return True
            elif perm == "*":
                return True

        return False

    def add_role_permission(self, role: str, permission: str, description: str = None) -> bool:
        """添加角色权限"""
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("""
                INSERT OR IGNORE INTO role_permissions (role, permission, description)
                VALUES (?, ?, ?)
            """, (role, permission, description))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"添加权限失败: {e}")
            return False

    # ==================== 股票操作 ====================

    def insert_stock(self, code: str, name: str, market: str = "A股",
                     industry: str = None, list_date: str = None) -> bool:
        """插入股票信息"""
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("""
                INSERT OR REPLACE INTO stocks (code, name, market, industry, list_date)
                VALUES (?, ?, ?, ?, ?)
            """, (code, name, market, industry, list_date))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"插入股票失败: {e}")
            return False

    def get_stock(self, code: str) -> Optional[Dict]:
        """查询股票信息"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM stocks WHERE code = ?", (code,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    def search_stocks(self, keyword: str) -> List[Dict]:
        """搜索股票"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM stocks
            WHERE code LIKE ? OR name LIKE ?
            LIMIT 10
        """, (f"%{keyword}%", f"%{keyword}%"))
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    # ==================== 行情操作 ====================

    def insert_price(self, stock_code: str, price: float, change_amount: float = None,
                     change_percent: str = None, volume: float = None,
                     amount: float = None, pe_ratio: float = None,
                     pb_ratio: float = None, record_date: str = None) -> bool:
        """插入行情数据"""
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO stock_prices
                (stock_code, price, change_amount, change_percent, volume, amount, pe_ratio, pb_ratio, record_date)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (stock_code, price, change_amount, change_percent, volume, amount, pe_ratio, pb_ratio,
                  record_date or datetime.now().strftime("%Y-%m-%d")))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"插入行情失败: {e}")
            return False

    def get_latest_price(self, stock_code: str) -> Optional[Dict]:
        """获取最新行情"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM stock_prices
            WHERE stock_code = ?
            ORDER BY record_date DESC, created_at DESC
            LIMIT 1
        """, (stock_code,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    # ==================== 查询历史 ====================

    def insert_query(self, user_id: int = None, session_id: str = None,
                     user_query: str = None, agent_response: str = None,
                     tools_used: List[str] = None, response_time_ms: int = None) -> bool:
        """插入查询历史"""
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO query_history (user_id, session_id, user_query, agent_response, tools_used, response_time_ms)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (user_id, session_id, user_query, agent_response,
                  json.dumps(tools_used) if tools_used else None,
                  response_time_ms))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"插入查询历史失败: {e}")
            return False

    def get_query_history(self, user_id: int = None, limit: int = 10) -> List[Dict]:
        """获取查询历史"""
        conn = self._get_connection()
        cursor = conn.cursor()
        if user_id:
            cursor.execute("""
                SELECT * FROM query_history
                WHERE user_id = ?
                ORDER BY created_at DESC LIMIT ?
            """, (user_id, limit))
        else:
            cursor.execute("""
                SELECT * FROM query_history
                ORDER BY created_at DESC LIMIT ?
            """, (limit,))
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    # ==================== 对话操作 ====================

    def create_conversation(self, user_id: int, title: str = "新对话") -> int:
        """创建新对话，返回对话ID"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO conversations (user_id, title)
            VALUES (?, ?)
        """, (user_id, title))
        conv_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return conv_id

    def get_user_conversations(self, user_id: int) -> List[Dict]:
        """获取用户的所有对话"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, title, created_at, updated_at
            FROM conversations
            WHERE user_id = ?
            ORDER BY updated_at DESC
        """, (user_id,))
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    def conversation_belongs_to_user(
        self,
        conversation_id: int,
        user_id: int,
    ) -> bool:
        """判断对话是否属于当前用户，不向调用方暴露其他用户的数据。"""

        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT 1 FROM conversations WHERE id = ? AND user_id = ?",
            (conversation_id, user_id),
        )
        belongs = cursor.fetchone() is not None
        conn.close()
        return belongs

    def update_conversation_title(
        self,
        conversation_id: int,
        title: str,
        user_id: int,
    ) -> bool:
        """只允许所有者更新对话标题。"""
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE conversations SET title = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND user_id = ?
            """, (title, conversation_id, user_id))
            updated = cursor.rowcount == 1
            conn.commit()
            conn.close()
            return updated
        except Exception as e:
            print(f"更新对话标题失败: {e}")
            return False

    def delete_conversation(self, conversation_id: int, user_id: int) -> bool:
        """只允许所有者删除对话及其消息。"""
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            # 子查询把所有权条件放进 DELETE 本身，避免只在 API 层检查后被绕过。
            cursor.execute(
                """
                DELETE FROM messages
                WHERE conversation_id IN (
                    SELECT id FROM conversations WHERE id = ? AND user_id = ?
                )
                """,
                (conversation_id, user_id),
            )
            cursor.execute(
                "DELETE FROM conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
            deleted = cursor.rowcount == 1
            conn.commit()
            conn.close()
            return deleted
        except Exception as e:
            print(f"删除对话失败: {e}")
            return False

    # ==================== 消息操作 ====================

    def add_message(
        self,
        conversation_id: int,
        role: str,
        content: str,
        user_id: int,
    ) -> int:
        """只向当前用户拥有的对话添加消息，并自动计算 turn。"""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute(
            "SELECT 1 FROM conversations WHERE id = ? AND user_id = ?",
            (conversation_id, user_id),
        )
        if cursor.fetchone() is None:
            conn.close()
            raise ValueError("conversation does not exist for current user")

        # 获取当前对话的最大 turn
        cursor.execute("""
            SELECT COALESCE(MAX(turn), 0) FROM messages
            WHERE conversation_id = ?
        """, (conversation_id,))
        max_turn = cursor.fetchone()[0]

        # user 的消息 turn +1，assistant 的消息 turn 不变（同一轮对话）
        if role == "user":
            new_turn = max_turn + 1
        else:
            new_turn = max_turn

        cursor.execute("""
            INSERT INTO messages (conversation_id, turn, role, content)
            VALUES (?, ?, ?, ?)
        """, (conversation_id, new_turn, role, content))
        msg_id = cursor.lastrowid

        # 更新对话的 updated_at
        cursor.execute("""
            UPDATE conversations SET updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (conversation_id,))
        conn.commit()
        conn.close()
        return msg_id

    def get_conversation_messages(
        self,
        conversation_id: int,
        user_id: int,
    ) -> List[Dict]:
        """只返回当前用户拥有的对话消息（按 turn 排序）。"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT m.id, m.turn, m.role, m.content, m.created_at
            FROM messages AS m
            JOIN conversations AS c ON c.id = m.conversation_id
            WHERE m.conversation_id = ? AND c.user_id = ?
            ORDER BY m.turn ASC, m.id ASC
        """, (conversation_id, user_id))
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    def get_conversation_turn_count(
        self,
        conversation_id: int,
        user_id: int,
    ) -> int:
        """获取当前用户所拥有对话的轮次数。"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT COALESCE(MAX(m.turn), 0)
            FROM messages AS m
            JOIN conversations AS c ON c.id = m.conversation_id
            WHERE m.conversation_id = ? AND c.user_id = ?
        """, (conversation_id, user_id))
        result = cursor.fetchone()[0]
        conn.close()
        return result

    # ==================== 分析报告 ====================

    def insert_report(self, title: str, content: str, user_id: int = None,
                      stock_code: str = None, report_type: str = None,
                      is_public: bool = False) -> bool:
        """插入分析报告"""
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO analysis_reports (user_id, stock_code, title, content, report_type, is_public)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (user_id, stock_code, title, content, report_type, is_public))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"插入报告失败: {e}")
            return False

    # ==================== 审计日志 ====================

    def log_audit(self, user_id: int, action: str, target: str = None,
                  details: str = None, ip_address: str = None) -> bool:
        """记录审计日志"""
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO audit_logs (user_id, action, target, details, ip_address)
                VALUES (?, ?, ?, ?, ?)
            """, (user_id, action, target, details, ip_address))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"记录审计日志失败: {e}")
            return False

    # ==================== 统计 ====================

    def get_stats(self) -> Dict[str, Any]:
        """获取数据库统计信息"""
        conn = self._get_connection()
        cursor = conn.cursor()

        stats = {}
        for table in ["users", "stocks", "stock_prices", "query_history", "analysis_reports"]:
            cursor.execute(f"SELECT COUNT(*) FROM {table}")
            stats[table] = cursor.fetchone()[0]

        conn.close()
        return stats


# ==================== 单例模式 ====================

_db_instance = None

def get_db() -> SQLDatabase:
    """获取数据库单例"""
    global _db_instance
    if _db_instance is None:
        _db_instance = SQLDatabase()
    return _db_instance


# ==================== 测试 ====================

if __name__ == "__main__":
    db = get_db()

    print("=" * 50)
    print("测试数据库（含用户权限系统）")
    print("=" * 50)

    # 1. 创建用户
    print("\n1. 创建用户")
    db.create_user("admin", "admin123", "admin", "管理员")
    db.create_user("analyst1", "analyst123", "analyst", "分析师张三")
    db.create_user("user1", "user123", "user", "普通用户李四")

    # 2. 测试登录
    print("\n2. 测试登录")
    user = db.authenticate_user("analyst1", "analyst123")
    print(f"登录结果: {user}")

    # 3. 测试权限
    print("\n3. 测试权限")
    print(f"分析师有 tool:database:read 权限: {db.check_permission('analyst', 'tool:database:read')}")
    print(f"普通用户有 tool:database:read 权限: {db.check_permission('user', 'tool:database:read')}")
    print(f"管理员有所有权限: {db.check_permission('admin', 'anything')}")

    # 4. 统计
    print("\n4. 数据库统计")
    stats = db.get_stats()
    print(f"统计: {stats}")
