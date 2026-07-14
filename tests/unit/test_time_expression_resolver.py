"""第一版中文时间表达的确定性解析测试。"""

from datetime import date

import pytest

from backend.nl2sql import ResolutionType, TimeGranularity, TimeMode
from backend.nl2sql.intent_enhancer import TimeExpressionResolver


AS_OF_DATE = date(2026, 7, 14)


@pytest.mark.parametrize("expression", ["最新", "最新一期", "目前？"])
def test_latest_expressions_use_latest_mode(expression: str) -> None:
    result = TimeExpressionResolver().resolve(
        expression,
        as_of_date=AS_OF_DATE,
    )

    assert result.resolution is ResolutionType.NORMALIZED
    assert result.mode is TimeMode.LATEST
    assert result.start_date is None
    assert result.end_date is None


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("今天", date(2026, 7, 14)),
        ("昨天", date(2026, 7, 13)),
        ("2025年6月15日", date(2025, 6, 15)),
        ("2025-06-15", date(2025, 6, 15)),
    ],
)
def test_point_date_expressions(expression: str, expected: date) -> None:
    result = TimeExpressionResolver().resolve(
        expression,
        as_of_date=AS_OF_DATE,
    )

    assert result.mode is TimeMode.POINT
    assert result.start_date == expected
    assert result.end_date == expected
    assert result.granularity is TimeGranularity.DAY


@pytest.mark.parametrize(
    ("expression", "start", "end", "granularity"),
    [
        (
            "今年",
            date(2026, 1, 1),
            date(2026, 7, 14),
            TimeGranularity.YEAR,
        ),
        (
            "去年",
            date(2025, 1, 1),
            date(2025, 12, 31),
            TimeGranularity.YEAR,
        ),
        (
            "２０２５年",
            date(2025, 1, 1),
            date(2025, 12, 31),
            TimeGranularity.YEAR,
        ),
        (
            "2025年2月",
            date(2025, 2, 1),
            date(2025, 2, 28),
            TimeGranularity.MONTH,
        ),
        (
            "2025年9月末",
            date(2025, 9, 1),
            date(2025, 9, 30),
            TimeGranularity.MONTH,
        ),
        (
            "2026年1月底",
            date(2026, 1, 1),
            date(2026, 1, 31),
            TimeGranularity.MONTH,
        ),
    ],
)
def test_period_expressions(
    expression: str,
    start: date,
    end: date,
    granularity: TimeGranularity,
) -> None:
    result = TimeExpressionResolver().resolve(
        expression,
        as_of_date=AS_OF_DATE,
    )

    assert result.mode is TimeMode.RANGE
    assert result.start_date == start
    assert result.end_date == end
    assert result.granularity is granularity


@pytest.mark.parametrize("expression", ["最近一段时间", "2025年2月30日"])
def test_unknown_or_invalid_time_is_not_guessed(expression: str) -> None:
    result = TimeExpressionResolver().resolve(
        expression,
        as_of_date=AS_OF_DATE,
    )

    assert result.resolution is ResolutionType.UNRESOLVED
    assert result.mode is None
    assert result.start_date is None
