"""SQLite 只读 SQL 执行器。

SqlPolicy 负责在执行前分析 SQL；本执行器负责真正接触数据库，并以只读
URI、query_only、authorizer、超时、行数和结果大小限制形成第二道安全边界。
它不判断用户角色，也不接受客户端指定数据库路径。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING, Any, Sequence

if TYPE_CHECKING:
    from backend.security.models import ValidatedQuery


# 第一版银行指标开发库允许访问的业务对象。控制面表和 sqlite_* 不在这里，
# authorizer 因此会默认拒绝对它们的实际读取。
DEFAULT_ALLOWED_TABLES = frozenset(
    {
        "organizations",
        "metrics",
        "metric_values",
        "v_metric_values",
    }
)


# SQLite authorizer 会把 LIKE 等运算也报告为函数调用，所以除了聚合/窗口
# 函数，还要包含受控的字符串、日期和比较辅助函数。
DEFAULT_ALLOWED_FUNCTIONS = frozenset(
    {
        "abs",
        "avg",
        "coalesce",
        "count",
        "date",
        "datetime",
        "dense_rank",
        "glob",
        "ifnull",
        "julianday",
        "lag",
        "lead",
        "length",
        "like",
        "lower",
        "max",
        "min",
        "nullif",
        "rank",
        "round",
        "row_number",
        "strftime",
        "substr",
        "substring",
        "sum",
        "time",
        "total",
        "trim",
        "upper",
    }
)


class ExecutionCode(str, Enum):
    """执行器对上层暴露的稳定结果码。"""

    PARAMETER_MISMATCH = "PARAMETER_MISMATCH"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    DATABASE_POLICY_DENIED = "DATABASE_POLICY_DENIED"
    QUERY_TIMEOUT = "QUERY_TIMEOUT"
    RESULT_TOO_LARGE = "RESULT_TOO_LARGE"
    QUERY_FAILED = "QUERY_FAILED"


class ExecutionError(RuntimeError):
    """不泄漏数据库内部细节的安全执行异常。"""

    def __init__(self, code: ExecutionCode, safe_message: str) -> None:
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


@dataclass(frozen=True, slots=True)
class ExecutorConfig:
    """只读执行器的服务端配置。

    database_path 必须在服务端启动时注入，不能从 HTTP 请求或模型工具参数中
    获取。其余限制用于防止单次查询占用过多时间或内存。
    """

    database_path: Path | str
    timeout_seconds: float = 3.0
    max_rows: int = 200
    max_result_bytes: int = 1_000_000
    progress_check_steps: int = 1_000
    allowed_tables: frozenset[str] = DEFAULT_ALLOWED_TABLES
    allowed_functions: frozenset[str] = DEFAULT_ALLOWED_FUNCTIONS

    def __post_init__(self) -> None:
        """规范化路径和白名单，并拒绝无效资源限制。"""

        path = Path(self.database_path).resolve()
        object.__setattr__(self, "database_path", path)

        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.max_rows <= 0:
            raise ValueError("max_rows must be positive")
        if self.max_result_bytes <= 0:
            raise ValueError("max_result_bytes must be positive")
        if self.progress_check_steps <= 0:
            raise ValueError("progress_check_steps must be positive")

        normalized_tables = frozenset(
            name.casefold() for name in self.allowed_tables if name.strip()
        )
        normalized_functions = frozenset(
            name.casefold() for name in self.allowed_functions if name.strip()
        )
        object.__setattr__(self, "allowed_tables", normalized_tables)
        object.__setattr__(self, "allowed_functions", normalized_functions)


@dataclass(frozen=True, slots=True)
class QueryResult:
    """一次受控查询的结构化结果与执行元数据。"""

    columns: tuple[str, ...]
    rows: tuple[dict[str, Any], ...]
    row_count: int
    truncated: bool
    result_bytes: int
    duration_ms: int
    sql_fingerprint: str


class ReadOnlySqlExecutor:
    """只执行 ValidatedQuery 的 SQLite 纵深防御执行器。"""

    def __init__(self, config: ExecutorConfig) -> None:
        if not isinstance(config, ExecutorConfig):
            raise TypeError("config must be ExecutorConfig")
        self._config = config

    @property
    def config(self) -> ExecutorConfig:
        return self._config

    def execute(
        self,
        query: ValidatedQuery,
        params: Sequence[object] = (),
    ) -> QueryResult:
        """在独立只读连接中执行查询，并返回受限结果。

        任何校验、授权、超时或数据库错误都不会把原始 SQLite 错误直接返回
        给普通调用者，避免利用错误信息探测内部对象。
        """

        # 延迟导入打破 services 与 security 包初始化时的循环依赖；运行到
        # execute 时两个模块都已完成加载，类型检查仍然有效。
        from backend.security.models import ValidatedQuery

        if not isinstance(query, ValidatedQuery):
            raise TypeError("executor only accepts ValidatedQuery")

        if isinstance(params, (str, bytes, bytearray)):
            raise TypeError("params must be a sequence of parameter values")

        try:
            parameter_values = tuple(params)
        except TypeError as error:
            raise TypeError("params must be an iterable of parameter values") from error

        if query.parameter_count != len(parameter_values):
            raise ExecutionError(
                ExecutionCode.PARAMETER_MISMATCH,
                "SQL placeholder count does not match parameter count",
            )

        database_path = self._config.database_path
        assert isinstance(database_path, Path)  # 已在 ExecutorConfig 中规范化。
        if not database_path.is_file():
            raise ExecutionError(
                ExecutionCode.DATABASE_UNAVAILABLE,
                "SQL Agent database is unavailable",
            )

        started_at = monotonic()
        connection: sqlite3.Connection | None = None

        try:
            # as_uri 可正确处理 Windows 盘符、空格和中文路径；mode=ro 确保文件
            # 不存在时不会自动创建，写操作也无法落盘。
            database_uri = f"{database_path.as_uri()}?mode=ro"
            connection = sqlite3.connect(
                database_uri,
                uri=True,
                timeout=min(self._config.timeout_seconds, 1.0),
            )
            connection.row_factory = sqlite3.Row

            # authorizer 安装前先设置 query_only；之后 PRAGMA 会被默认拒绝。
            connection.execute("PRAGMA query_only = ON")
            connection.enable_load_extension(False)
            connection.set_authorizer(self._build_authorizer())

            deadline = started_at + self._config.timeout_seconds

            def interrupt_after_deadline() -> int:
                # progress handler 返回非 0 时 SQLite 会中止当前虚拟机执行。
                return 1 if monotonic() >= deadline else 0

            connection.set_progress_handler(
                interrupt_after_deadline,
                self._config.progress_check_steps,
            )

            cursor = connection.execute(query.normalized_sql, parameter_values)
            if cursor.description is None:
                # 正常 SELECT 一定有 description；没有结果列意味着策略被绕过。
                raise ExecutionError(
                    ExecutionCode.DATABASE_POLICY_DENIED,
                    "only read-only result-producing queries are allowed",
                )

            columns = tuple(column[0] for column in cursor.description)
            rows: list[dict[str, Any]] = []
            result_bytes = 0
            truncated = False

            # 只多取一行判断是否被行数限制截断，绝不使用无限制 fetchall()。
            for row in cursor.fetchmany(self._config.max_rows + 1):
                if len(rows) >= self._config.max_rows:
                    truncated = True
                    break

                row_dict = dict(row)
                row_bytes = self._estimate_serialized_size(row_dict)

                if row_bytes > self._config.max_result_bytes and not rows:
                    raise ExecutionError(
                        ExecutionCode.RESULT_TOO_LARGE,
                        "a single result row exceeds the result size limit",
                    )

                if result_bytes + row_bytes > self._config.max_result_bytes:
                    truncated = True
                    break

                rows.append(row_dict)
                result_bytes += row_bytes

            duration_ms = int((monotonic() - started_at) * 1_000)
            return QueryResult(
                columns=columns,
                rows=tuple(rows),
                row_count=len(rows),
                truncated=truncated,
                result_bytes=result_bytes,
                duration_ms=duration_ms,
                sql_fingerprint=query.sql_fingerprint,
            )

        except ExecutionError:
            raise
        except sqlite3.OperationalError as error:
            message = str(error).casefold()
            if "interrupted" in message:
                code = ExecutionCode.QUERY_TIMEOUT
                safe_message = "query exceeded the execution time limit"
            elif (
                "not authorized" in message
                or "readonly" in message
                or "read-only" in message
                or "attempt to write" in message
            ):
                code = ExecutionCode.DATABASE_POLICY_DENIED
                safe_message = "database policy denied the query"
            else:
                code = ExecutionCode.QUERY_FAILED
                safe_message = "query execution failed"
            raise ExecutionError(code, safe_message) from error
        except sqlite3.DatabaseError as error:
            # SQLite authorizer 的拒绝在不同语句/SQLite 版本下可能表现为
            # DatabaseError，而不一定都是 OperationalError。统一识别安全拒绝
            # 文案，避免把成功阻断误报成普通执行失败。
            message = str(error).casefold()
            if (
                "not authorized" in message
                or "prohibited" in message
                or "readonly" in message
                or "read-only" in message
                or "attempt to write" in message
            ):
                raise ExecutionError(
                    ExecutionCode.DATABASE_POLICY_DENIED,
                    "database policy denied the query",
                ) from error

            raise ExecutionError(
                ExecutionCode.QUERY_FAILED,
                "query execution failed",
            ) from error
        finally:
            if connection is not None:
                # 清理回调再关闭连接，避免后续代码误复用带有旧 deadline 的连接。
                connection.set_progress_handler(None, 0)
                connection.set_authorizer(None)
                connection.close()

    def _build_authorizer(self):
        """创建默认拒绝的 SQLite 数据库动作回调。"""

        allowed_tables = self._config.allowed_tables
        allowed_functions = self._config.allowed_functions

        def authorize(
            action_code: int,
            argument1: str | None,
            argument2: str | None,
            database_name: str | None,
            trigger_or_view: str | None,
        ) -> int:
            del trigger_or_view  # 当前策略不依赖触发器/视图来源字段。

            if action_code == sqlite3.SQLITE_SELECT:
                return sqlite3.SQLITE_OK

            if action_code == sqlite3.SQLITE_READ:
                table_name = (argument1 or "").casefold()
                # 只允许主数据库中的业务白名单对象及其视图依赖对象。
                if database_name in (None, "main") and table_name in allowed_tables:
                    return sqlite3.SQLITE_OK
                return sqlite3.SQLITE_DENY

            if action_code == sqlite3.SQLITE_FUNCTION:
                # CPython/SQLite 通常把函数名放在 argument2，兼容性上同时检查
                # argument1，但仍只允许明确列入白名单的函数。
                function_name = (argument2 or argument1 or "").casefold()
                if function_name in allowed_functions:
                    return sqlite3.SQLITE_OK
                return sqlite3.SQLITE_DENY

            # INSERT、UPDATE、DELETE、DDL、PRAGMA、ATTACH、事务、递归等其他
            # SQLite 动作全部默认拒绝。
            return sqlite3.SQLITE_DENY

        return authorize

    @staticmethod
    def _estimate_serialized_size(row: dict[str, Any]) -> int:
        """按 JSON UTF-8 大小估算一行结果的出口体积。"""

        serialized = json.dumps(
            row,
            ensure_ascii=False,
            separators=(",", ":"),
            default=str,
        )
        return len(serialized.encode("utf-8"))
