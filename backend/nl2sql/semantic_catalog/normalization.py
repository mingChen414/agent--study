"""语义名称的保守规范化。

只处理全半角、大小写、空白和常见标点，不删除“余额、贷款、个人”等业务
词，避免过度清洗把不同指标误认为同一个指标。
"""

from __future__ import annotations

import re
import unicodedata


_IGNORED_SEPARATORS = re.compile(r"[\s,，。.!！?？:：;；、·'\"“”‘’()（）\[\]【】]+")


def normalize_semantic_text(value: str) -> str:
    """返回用于目录索引的规范化文本。"""

    if not isinstance(value, str):
        raise TypeError("semantic text must be a string")

    normalized = unicodedata.normalize("NFKC", value).strip().casefold()
    return _IGNORED_SEPARATORS.sub("", normalized)
