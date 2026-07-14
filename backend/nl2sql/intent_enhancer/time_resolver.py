"""常用中文时间表达的确定性解析器。"""

from __future__ import annotations

import calendar
import re
import unicodedata
from datetime import date, timedelta

from backend.nl2sql.models import (
    ResolutionType,
    TimeGranularity,
    TimeMode,
    TimeSpec,
)


class TimeExpressionResolver:
    """把第一版支持的时间原话转换成可复现 TimeSpec。

    无法识别时返回 UNRESOLVED，而不是猜测日期。解析始终使用服务端传入的
    ``as_of_date``，因此回放历史请求时可以得到相同结果。
    """

    _LATEST_TERMS = frozenset(
        {"最新", "最新一期", "最近一期", "当前", "目前"}
    )

    def resolve(self, expression: str, *, as_of_date: date) -> TimeSpec:
        if not isinstance(expression, str):
            raise TypeError("expression must be a string")
        if not isinstance(as_of_date, date):
            raise TypeError("as_of_date must be a date")

        raw_text = expression.strip()
        normalized = self._normalize(raw_text)
        if not normalized:
            raise ValueError("time expression must not be empty")

        if normalized in self._LATEST_TERMS:
            return TimeSpec(
                raw_text=raw_text,
                resolution=ResolutionType.NORMALIZED,
                mode=TimeMode.LATEST,
                granularity=TimeGranularity.DAY,
                as_of_date=as_of_date,
            )
        if normalized in {"今天", "今日"}:
            return self._point(
                raw_text,
                as_of_date,
                TimeGranularity.DAY,
                as_of_date,
            )
        if normalized in {"昨天", "昨日"}:
            return self._point(
                raw_text,
                as_of_date - timedelta(days=1),
                TimeGranularity.DAY,
                as_of_date,
            )
        if normalized in {"今年", "本年"}:
            return self._period(
                raw_text,
                date(as_of_date.year, 1, 1),
                as_of_date,
                TimeGranularity.YEAR,
                as_of_date,
            )
        if normalized in {"去年", "上年"}:
            year = as_of_date.year - 1
            return self._period(
                raw_text,
                date(year, 1, 1),
                date(year, 12, 31),
                TimeGranularity.YEAR,
                as_of_date,
            )

        parsed = self._parse_explicit_date(normalized)
        if parsed is not None:
            return self._point(
                raw_text,
                parsed,
                TimeGranularity.DAY,
                as_of_date,
            )

        parsed_month = self._parse_explicit_month(normalized)
        if parsed_month is not None:
            year, month = parsed_month
            end_day = calendar.monthrange(year, month)[1]
            return self._period(
                raw_text,
                date(year, month, 1),
                date(year, month, end_day),
                TimeGranularity.MONTH,
                as_of_date,
            )

        year_match = re.fullmatch(r"(\d{4})年(?:全年)?", normalized)
        if year_match is not None:
            year = int(year_match.group(1))
            return self._period(
                raw_text,
                date(year, 1, 1),
                date(year, 12, 31),
                TimeGranularity.YEAR,
                as_of_date,
            )

        return TimeSpec(
            raw_text=raw_text,
            resolution=ResolutionType.UNRESOLVED,
            as_of_date=as_of_date,
        )

    @staticmethod
    def _normalize(value: str) -> str:
        normalized = unicodedata.normalize("NFKC", value)
        normalized = re.sub(r"\s+", "", normalized).casefold()
        return normalized.rstrip("。?？")

    @staticmethod
    def _parse_explicit_date(value: str) -> date | None:
        match = re.fullmatch(r"(\d{4})年(\d{1,2})月(\d{1,2})日?", value)
        if match is None:
            match = re.fullmatch(
                r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})",
                value,
            )
        if match is None:
            return None
        try:
            return date(*(int(part) for part in match.groups()))
        except ValueError:
            return None

    @staticmethod
    def _parse_explicit_month(value: str) -> tuple[int, int] | None:
        # 银行报表问题常用“月末/月底”。这里仍把它解释为整月范围，
        # 后续点值规划会在该范围内选择最新数据日，避免猜测数据库是否
        # 一定存在自然月最后一天的数据。
        match = re.fullmatch(r"(\d{4})年(\d{1,2})月(?:末|底)?", value)
        if match is None:
            match = re.fullmatch(r"(\d{4})[-/.](\d{1,2})", value)
        if match is None:
            return None
        year, month = (int(part) for part in match.groups())
        if not 1 <= month <= 12:
            return None
        return year, month

    @staticmethod
    def _point(
        raw_text: str,
        value: date,
        granularity: TimeGranularity,
        as_of_date: date,
    ) -> TimeSpec:
        return TimeSpec(
            raw_text=raw_text,
            resolution=ResolutionType.NORMALIZED,
            mode=TimeMode.POINT,
            start_date=value,
            end_date=value,
            granularity=granularity,
            as_of_date=as_of_date,
        )

    @classmethod
    def _period(
        cls,
        raw_text: str,
        start_date: date,
        end_date: date,
        granularity: TimeGranularity,
        as_of_date: date,
    ) -> TimeSpec:
        if start_date == end_date:
            return cls._point(
                raw_text,
                start_date,
                granularity,
                as_of_date,
            )
        return TimeSpec(
            raw_text=raw_text,
            resolution=ResolutionType.NORMALIZED,
            mode=TimeMode.RANGE,
            start_date=start_date,
            end_date=end_date,
            granularity=granularity,
            as_of_date=as_of_date,
        )
