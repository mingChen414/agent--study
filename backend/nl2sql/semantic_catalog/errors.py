"""语义目录对外暴露的稳定异常类型。"""


class SemanticCatalogError(RuntimeError):
    """语义目录模块异常的基类。"""


class CatalogLoadError(SemanticCatalogError):
    """文件不存在、编码错误或 JSON/CSV 无法解析。"""


class CatalogValidationError(SemanticCatalogError, ValueError):
    """文件能读取，但目录内容彼此矛盾或不符合业务约束。"""


class CatalogEntityNotFound(SemanticCatalogError, LookupError):
    """调用方按标准编码请求了目录中不存在的实体。"""
