"""SqlGenerator 交给 PermissionGateway 的参数化查询契约。"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class GeneratedQuery:
    """只包含 SQL 模板和与占位符一一对应的参数。"""

    sql: str
    params: tuple[object, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.sql, str) or not self.sql.strip():
            raise ValueError("sql must not be empty")
        if not isinstance(self.params, tuple):
            raise TypeError("params must be a tuple")
