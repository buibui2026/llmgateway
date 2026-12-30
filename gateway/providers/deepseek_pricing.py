"""Expand a verified Chinese holiday calendar into DeepSeek UTC price windows."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable, Set


@dataclass(frozen=True)
class PriceWindow:
    starts_at: datetime
    ends_at: datetime
    pricing_tier: str


def price_windows(start_date: date, end_date: date, holidays: Iterable[date],
                  coverage_start: date, coverage_end: date):
    """Return [start, end) UTC windows; coverage_end is exclusive."""
    holiday_set: Set[date] = set(holidays)
    if (start_date >= end_date or start_date < coverage_start or end_date > coverage_end
            or any(not coverage_start <= day < coverage_end for day in holiday_set)):
        raise ValueError("Price dates exceed the verified holiday calendar")
    windows = []
    day = start_date
    while day < end_date:
        weekday_peak = day.weekday() < 5 and day not in holiday_set
        parts = ((0, 1, "offpeak"), (1, 4, "peak"), (4, 6, "offpeak"),
                 (6, 10, "peak"), (10, 24, "offpeak")) if weekday_peak else (
                     (0, 24, "offpeak"),)
        base = datetime.combine(day, time.min, tzinfo=timezone.utc)
        windows.extend(PriceWindow(base + timedelta(hours=start),
                                   base + timedelta(hours=end), tier)
                       for start, end, tier in parts)
        day += timedelta(days=1)
    return windows
