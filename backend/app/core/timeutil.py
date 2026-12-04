"""Time helpers. All simulation timestamps are UNIX seconds in UTC (bar open time)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import numpy as np

TIMEFRAMES: dict[str, int] = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
    "4h": 14_400,
    "1D": 86_400,
    "1W": 604_800,
}
_WEEK = TIMEFRAMES["1W"]
# 1970-01-05 was a Monday: weekly buckets are aligned to Monday 00:00 UTC.
_WEEK_OFFSET = 4 * 86_400


def utcnow_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def ts_to_iso(ts: int | float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(int(ts), UTC).isoformat().replace("+00:00", "Z")


def date_to_ts(value: date) -> int:
    return int(datetime(value.year, value.month, value.day, tzinfo=UTC).timestamp())


def timeframe_label(seconds: int) -> str:
    for label, secs in TIMEFRAMES.items():
        if secs == seconds:
            return label
    return f"{int(seconds)}s"


def bucket_start(ts: np.ndarray, timeframe_seconds: int) -> np.ndarray:
    """Floor timestamps to the start of their timeframe bucket (UTC aligned)."""
    if timeframe_seconds == _WEEK:
        return ((ts - _WEEK_OFFSET) // _WEEK) * _WEEK + _WEEK_OFFSET
    return (ts // timeframe_seconds) * timeframe_seconds
