"""基于 SQLGlot AST 的确定性只读 SQL 策略。"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Mapping, Sequence

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from .models import POLICY_VERSION, ValidatedQuery


DEFAULT_ALLOWED_TABLES = frozenset(
    {"organizations", "metrics", "metric_values", "v_metric_values"}
)

DEFAULT_ALLOWED_COLUMNS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "organizations": frozenset(
            {"organization_code", "organization_name"}
        ),
        "metrics": frozenset(
            {
                "metric_code",
                "metric_name",
                "metric_definition",
                "unit",
                "is_ratio",
                "ranking_direction",
                "supports_growth_rate",
            }
        ),
        "metric_values": frozenset(
            {"data_date", "metric_code", "organization_code", "metric_value"}
        ),
        "v_metric_values": frozenset(
            {
                "data_date",
                "organization_code",
                "organization_name",
                "metric_code",
                "metric_name",
                "metric_definition",
                "unit",
                "is_ratio",
                "ranking_direction",
                "supports_growth_rate",
                "metric_value",
            }
        ),
    }
)

DEFAULT_ALLOWED_FUNCTIONS = frozenset(
    {
        "abs",
        "avg",
        "cast",
        "coalesce",
        "count",
        "current_date",
        "current_time",
        "current_timestamp",
        "date",
        "datetime",
        "dense_rank",
        "ifnull",
        "julianday",
        "lag",
        "lead",
        "length",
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


class SqlPolicyCode(str, Enum):
    """细粒度 SQL 拒绝原因，供测试和审计使用。"""

    EMPTY_SQL = "EMPTY_SQL"
    SQL_TOO_LONG = "SQL_TOO_LONG"
    PARSE_ERROR = "PARSE_ERROR"
    MULTIPLE_STATEMENTS = "MULTIPLE_STATEMENTS"
    READ_ONLY_QUERY_REQUIRED = "READ_ONLY_QUERY_REQUIRED"
    WRITE_FORBIDDEN = "WRITE_FORBIDDEN"
    COMMAND_FORBIDDEN = "COMMAND_FORBIDDEN"
    RECURSIVE_CTE_FORBIDDEN = "RECURSIVE_CTE_FORBIDDEN"
    TABLE_NOT_ALLOWED = "TABLE_NOT_ALLOWED"
    QUALIFIED_TABLE_FORBIDDEN = "QUALIFIED_TABLE_FORBIDDEN"
    COLUMN_NOT_ALLOWED = "COLUMN_NOT_ALLOWED"
    SELECT_STAR_FORBIDDEN = "SELECT_STAR_FORBIDDEN"
    FUNCTION_NOT_ALLOWED = "FUNCTION_NOT_ALLOWED"
    CROSS_JOIN_FORBIDDEN = "CROSS_JOIN_FORBIDDEN"
    QUERY_TOO_COMPLEX = "QUERY_TOO_COMPLEX"
    PARAMETER_MISMATCH = "PARAMETER_MISMATCH"
    INVALID_LIMIT = "INVALID_LIMIT"


class SqlPolicyViolation(ValueError):
    """一条 SQL 未通过确定性策略校验。"""

    def __init__(self, code: SqlPolicyCode, safe_message: str) -> None:
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


@dataclass(frozen=True, slots=True)
class SqlPolicyConfig:
    """SQL 策略的版本化服务端配置。"""

    dialect: str = "sqlite"
    max_sql_length: int = 20_000
    max_result_rows: int = 200
    max_joins: int = 5
    max_ctes: int = 5
    max_subqueries: int = 5
    allowed_tables: frozenset[str] = DEFAULT_ALLOWED_TABLES
    allowed_columns: Mapping[str, frozenset[str]] = field(
        default_factory=lambda: DEFAULT_ALLOWED_COLUMNS
    )
    allowed_functions: frozenset[str] = DEFAULT_ALLOWED_FUNCTIONS
    policy_version: str = POLICY_VERSION

    def __post_init__(self) -> None:
        if not self.dialect.strip():
            raise ValueError("dialect must not be empty")
        for name in (
            "max_sql_length",
            "max_result_rows",
            "max_joins",
            "max_ctes",
            "max_subqueries",
        ):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")
        if not self.policy_version.strip():
            raise ValueError("policy_version must not be empty")

        tables = frozenset(name.casefold() for name in self.allowed_tables)
        functions = frozenset(name.casefold() for name in self.allowed_functions)
        columns = MappingProxyType(
            {
                table.casefold(): frozenset(column.casefold() for column in names)
                for table, names in self.allowed_columns.items()
            }
        )
        object.__setattr__(self, "allowed_tables", tables)
        object.__setattr__(self, "allowed_functions", functions)
        object.__setattr__(self, "allowed_columns", columns)


class SqlPolicy:
    """把原始 SQL 和参数转换成可交给只读执行器的 ValidatedQuery。"""

    _READ_ONLY_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)
    _FORBIDDEN_NODE_NAMES = frozenset(
        {
            "Alter",
            "Attach",
            "Command",
            "Commit",
            "Copy",
            "Create",
            "Delete",
            "Detach",
            "Drop",
            "Execute",
            "Grant",
            "Insert",
            "Into",
            "Merge",
            "Pragma",
            "Revoke",
            "Rollback",
            "Transaction",
            "TruncateTable",
            "Update",
            "Use",
        }
    )

    def __init__(self, config: SqlPolicyConfig | None = None) -> None:
        self._config = config or SqlPolicyConfig()

    @property
    def config(self) -> SqlPolicyConfig:
        return self._config

    def validate(
        self,
        sql: str,
        params: Sequence[object] = (),
    ) -> ValidatedQuery:
        """执行完整的单条只读 SQL 校验和 LIMIT 改写。"""

        self._validate_input(sql, params)
        statement = self._parse_single_statement(sql)
        self._validate_read_only(statement)
        cte_names = self._collect_and_validate_ctes(statement)
        tables, alias_to_table = self._validate_tables(statement, cte_names)
        columns = self._validate_columns(
            statement, tables, alias_to_table, cte_names
        )
        functions = self._validate_functions(statement)
        self._validate_complexity(statement)
        parameter_count = self._validate_parameters(statement, params)
        statement, effective_limit = self._apply_limit(statement)

        normalized_sql = statement.sql(
            dialect=self._config.dialect,
            pretty=False,
        )
        fingerprint = hashlib.sha256(
            normalized_sql.encode("utf-8")
        ).hexdigest()

        return ValidatedQuery(
            normalized_sql=normalized_sql,
            tables=tuple(sorted(tables)),
            columns=tuple(sorted(columns)),
            functions=tuple(sorted(functions)),
            parameter_count=parameter_count,
            effective_limit=effective_limit,
            sql_fingerprint=fingerprint,
            policy_version=self._config.policy_version,
        )

    def _validate_input(self, sql: str, params: Sequence[object]) -> None:
        if not isinstance(sql, str) or not sql.strip():
            raise SqlPolicyViolation(SqlPolicyCode.EMPTY_SQL, "SQL must not be empty")
        if len(sql) > self._config.max_sql_length:
            raise SqlPolicyViolation(
                SqlPolicyCode.SQL_TOO_LONG, "SQL exceeds the configured length limit"
            )
        if isinstance(params, (str, bytes, bytearray)):
            raise TypeError("params must be a sequence of parameter values")

    def _parse_single_statement(self, sql: str) -> exp.Expression:
        try:
            statements = sqlglot.parse(sql, read=self._config.dialect)
        except (ParseError, ValueError) as error:
            raise SqlPolicyViolation(
                SqlPolicyCode.PARSE_ERROR, "SQL could not be parsed"
            ) from error

        statements = [statement for statement in statements if statement is not None]
        if len(statements) != 1:
            raise SqlPolicyViolation(
                SqlPolicyCode.MULTIPLE_STATEMENTS,
                "exactly one SQL statement is required",
            )
        return statements[0]

    def _validate_read_only(self, statement: exp.Expression) -> None:
        if not isinstance(statement, self._READ_ONLY_ROOTS):
            raise SqlPolicyViolation(
                SqlPolicyCode.READ_ONLY_QUERY_REQUIRED,
                "only read-only SELECT queries are allowed",
            )

        for node in statement.walk():
            node_name = type(node).__name__
            if node_name not in self._FORBIDDEN_NODE_NAMES:
                continue
            code = (
                SqlPolicyCode.WRITE_FORBIDDEN
                if node_name
                in {
                    "Alter",
                    "Create",
                    "Delete",
                    "Drop",
                    "Insert",
                    "Into",
                    "Merge",
                    "TruncateTable",
                    "Update",
                }
                else SqlPolicyCode.COMMAND_FORBIDDEN
            )
            raise SqlPolicyViolation(code, f"SQL node {node_name} is forbidden")

    def _collect_and_validate_ctes(
        self, statement: exp.Expression
    ) -> frozenset[str]:
        ctes = list(statement.find_all(exp.CTE))
        if len(ctes) > self._config.max_ctes:
            raise SqlPolicyViolation(
                SqlPolicyCode.QUERY_TOO_COMPLEX,
                "query contains too many CTEs",
            )
        for with_expression in statement.find_all(exp.With):
            if with_expression.args.get("recursive"):
                raise SqlPolicyViolation(
                    SqlPolicyCode.RECURSIVE_CTE_FORBIDDEN,
                    "recursive CTEs are not allowed",
                )
        return frozenset(cte.alias_or_name.casefold() for cte in ctes)

    def _validate_tables(
        self,
        statement: exp.Expression,
        cte_names: frozenset[str],
    ) -> tuple[set[str], dict[str, str]]:
        tables: set[str] = set()
        alias_to_table: dict[str, str] = {}

        for table in statement.find_all(exp.Table):
            table_name = table.name.casefold()
            if table_name in cte_names:
                continue
            if table.catalog or table.db:
                raise SqlPolicyViolation(
                    SqlPolicyCode.QUALIFIED_TABLE_FORBIDDEN,
                    "database- or schema-qualified objects are not allowed",
                )
            if table_name.startswith("sqlite_") or table_name not in self._config.allowed_tables:
                raise SqlPolicyViolation(
                    SqlPolicyCode.TABLE_NOT_ALLOWED,
                    f"table={table_name} is not allowed",
                )
            tables.add(table_name)
            alias_to_table[table_name] = table_name
            alias_to_table[table.alias_or_name.casefold()] = table_name

        if not tables:
            raise SqlPolicyViolation(
                SqlPolicyCode.TABLE_NOT_ALLOWED,
                "query must read at least one allowed business object",
            )
        return tables, alias_to_table

    def _validate_columns(
        self,
        statement: exp.Expression,
        tables: set[str],
        alias_to_table: dict[str, str],
        cte_names: frozenset[str],
    ) -> set[str]:
        for star in statement.find_all(exp.Star):
            if not isinstance(star.parent, exp.Count):
                raise SqlPolicyViolation(
                    SqlPolicyCode.SELECT_STAR_FORBIDDEN,
                    "SELECT * is not allowed; list required columns explicitly",
                )

        select_aliases = {
            alias.alias.casefold()
            for alias in statement.find_all(exp.Alias)
            if alias.alias
        }
        columns: set[str] = set()

        for column in statement.find_all(exp.Column):
            column_name = column.name.casefold()
            if column_name == "*":
                continue
            qualifier = column.table.casefold() if column.table else ""

            if qualifier in cte_names:
                columns.add(f"{qualifier}.{column_name}")
                continue

            physical_table = alias_to_table.get(qualifier) if qualifier else None
            if physical_table:
                allowed = self._config.allowed_columns.get(physical_table, frozenset())
                if allowed and column_name not in allowed:
                    raise SqlPolicyViolation(
                        SqlPolicyCode.COLUMN_NOT_ALLOWED,
                        f"column={physical_table}.{column_name} is not allowed",
                    )
                columns.add(f"{physical_table}.{column_name}")
                continue

            # 未限定列必须存在于至少一个真实来源表，或是查询中定义的派生别名。
            exists_in_source = any(
                column_name in self._config.allowed_columns.get(table, frozenset())
                for table in tables
            )
            if not exists_in_source and column_name not in select_aliases:
                raise SqlPolicyViolation(
                    SqlPolicyCode.COLUMN_NOT_ALLOWED,
                    f"column={column_name} is not allowed",
                )
            columns.add(column_name)

        return columns

    def _validate_functions(self, statement: exp.Expression) -> set[str]:
        functions: set[str] = set()
        for function in statement.find_all(exp.Func):
            # SQLGlot 的 Func 是一个很宽的内部基类：AND/OR 等逻辑运算和
            # CASE 内部的 If 节点也会继承它，但这些不是数据库函数调用。
            # 如果不排除，会把正常的多条件 WHERE 误报为 function=and。
            if isinstance(function, (exp.Binary, exp.Case, exp.If)):
                continue
            if isinstance(function, exp.Anonymous):
                function_name = function.name.casefold()
            else:
                function_name = function.sql_name().casefold()
            if function_name not in self._config.allowed_functions:
                raise SqlPolicyViolation(
                    SqlPolicyCode.FUNCTION_NOT_ALLOWED,
                    f"function={function_name} is not allowed",
                )
            functions.add(function_name)
        return functions

    def _validate_complexity(self, statement: exp.Expression) -> None:
        joins = list(statement.find_all(exp.Join))
        if len(joins) > self._config.max_joins:
            raise SqlPolicyViolation(
                SqlPolicyCode.QUERY_TOO_COMPLEX, "query contains too many JOINs"
            )
        for join in joins:
            kind = str(join.args.get("kind") or "").casefold()
            if kind == "cross" or (
                not join.args.get("on") and not join.args.get("using")
            ):
                raise SqlPolicyViolation(
                    SqlPolicyCode.CROSS_JOIN_FORBIDDEN,
                    "CROSS or unconstrained JOIN is not allowed",
                )
        if len(list(statement.find_all(exp.Subquery))) > self._config.max_subqueries:
            raise SqlPolicyViolation(
                SqlPolicyCode.QUERY_TOO_COMPLEX,
                "query contains too many subqueries",
            )

    def _validate_parameters(
        self,
        statement: exp.Expression,
        params: Sequence[object],
    ) -> int:
        try:
            parameter_values = tuple(params)
        except TypeError as error:
            raise TypeError("params must be iterable") from error

        placeholder_types = tuple(
            expression_type
            for expression_type in (
                getattr(exp, "Placeholder", None),
                getattr(exp, "Parameter", None),
            )
            if expression_type is not None
        )
        parameter_count = sum(
            1 for node in statement.walk() if isinstance(node, placeholder_types)
        )
        if parameter_count != len(parameter_values):
            raise SqlPolicyViolation(
                SqlPolicyCode.PARAMETER_MISMATCH,
                "SQL placeholder count does not match parameter count",
            )
        return parameter_count

    def _apply_limit(
        self, statement: exp.Expression
    ) -> tuple[exp.Expression, int]:
        limit = statement.args.get("limit")
        if limit is None:
            return statement.limit(self._config.max_result_rows), self._config.max_result_rows

        expression = limit.args.get("expression")
        if not isinstance(expression, exp.Literal) or not expression.is_int:
            raise SqlPolicyViolation(
                SqlPolicyCode.INVALID_LIMIT,
                "LIMIT must be a positive integer literal",
            )
        value = int(expression.this)
        if value <= 0:
            raise SqlPolicyViolation(
                SqlPolicyCode.INVALID_LIMIT,
                "LIMIT must be a positive integer",
            )
        effective_limit = min(value, self._config.max_result_rows)
        if effective_limit != value:
            statement = statement.limit(effective_limit)
        return statement, effective_limit
