"""Validation and normalization of OHLCV data.

Invalid rows are never "repaired" with invented values: they are dropped and counted in a
``ValidationReport`` that is logged and shown in the UI.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from app.engine.models import Bar

COLUMN_ALIASES = {
    "time": "timestamp",
    "date": "timestamp",
    "datetime": "timestamp",
    "date_time": "timestamp",
    "ts": "timestamp",
    "o": "open",
    "h": "high",
    "l": "low",
    "c": "close",
    "vol": "volume",
    "v": "volume",
}
REQUIRED_COLUMNS = ("timestamp", "open", "high", "low", "close")
MAX_ROWS = 2_000_000


class DataValidationError(ValueError):
    """Raised when a data set cannot be used at all."""


@dataclass
class ValidationReport:
    rows_in: int = 0
    rows_out: int = 0
    dropped_bad_timestamp: int = 0
    dropped_non_numeric: int = 0
    dropped_non_positive: int = 0
    dropped_inconsistent_ohlc: int = 0
    dropped_duplicates: int = 0
    reordered: bool = False
    inferred_timeframe_seconds: int | None = None
    gaps: int = 0
    max_gap_seconds: int = 0
    first_ts: int | None = None
    last_ts: int | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def dropped_total(self) -> int:
        return (
            self.dropped_bad_timestamp
            + self.dropped_non_numeric
            + self.dropped_non_positive
            + self.dropped_inconsistent_ohlc
            + self.dropped_duplicates
        )

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["dropped_total"] = self.dropped_total
        return data


def _to_unix_seconds(column: pd.Series) -> pd.Series:
    """Parse a timestamp column (ISO strings, dates, or epoch seconds/milliseconds) to float seconds."""
    as_numbers = pd.to_numeric(column, errors="coerce")
    if pd.api.types.is_numeric_dtype(column) or (len(column) and as_numbers.notna().mean() > 0.9):
        values = as_numbers.astype(float)
        finite = values[np.isfinite(values)]
        if len(finite):
            median = float(np.median(finite))
            if median > 1e14:
                values = values / 1e6
            elif median > 1e11:
                values = values / 1e3
        return values
    text = column.astype(str).str.strip()
    parsed = pd.to_datetime(text, utc=True, errors="coerce", format="ISO8601")
    if parsed.isna().mean() > 0.5:
        parsed = pd.to_datetime(text, utc=True, errors="coerce", format="mixed")
    epoch = pd.Timestamp("1970-01-01", tz="UTC")
    seconds = (parsed - epoch) / pd.Timedelta(seconds=1)
    return seconds.astype(float)


def normalize_ohlcv(raw: pd.DataFrame) -> tuple[pd.DataFrame, ValidationReport]:
    """Return a clean frame with columns ``ts, open, high, low, close, volume`` sorted by ``ts``."""
    report = ValidationReport(rows_in=len(raw))
    if raw.empty:
        raise DataValidationError("The data set is empty.")
    if len(raw) > MAX_ROWS:
        raise DataValidationError(f"The data set has {len(raw):,} rows; the maximum is {MAX_ROWS:,}.")

    df = raw.copy()
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    df = df.rename(columns={k: v for k, v in COLUMN_ALIASES.items() if k in df.columns and v not in df.columns})
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise DataValidationError(f"Missing required column(s): {', '.join(missing)}.")

    ts = _to_unix_seconds(df["timestamp"])
    bad_ts = ~np.isfinite(ts.to_numpy())
    report.dropped_bad_timestamp = int(bad_ts.sum())

    numeric = {}
    for name in ("open", "high", "low", "close"):
        numeric[name] = pd.to_numeric(df[name], errors="coerce").astype(float).to_numpy()
    volume = (
        pd.to_numeric(df["volume"], errors="coerce").astype(float).to_numpy()
        if "volume" in df.columns
        else np.zeros(len(df))
    )
    volume = np.where(np.isfinite(volume), volume, 0.0)

    o, h, lo, c = numeric["open"], numeric["high"], numeric["low"], numeric["close"]
    finite = np.isfinite(o) & np.isfinite(h) & np.isfinite(lo) & np.isfinite(c)
    non_numeric = ~bad_ts & ~finite
    report.dropped_non_numeric = int(non_numeric.sum())

    keep = ~bad_ts & finite
    with np.errstate(invalid="ignore"):
        positive = (o > 0) & (h > 0) & (lo > 0) & (c > 0) & (volume >= 0)
    non_positive = keep & ~positive
    report.dropped_non_positive = int(non_positive.sum())
    keep &= positive

    with np.errstate(invalid="ignore"):
        consistent = (h >= np.maximum(o, c)) & (lo <= np.minimum(o, c)) & (h >= lo)
    inconsistent = keep & ~consistent
    report.dropped_inconsistent_ohlc = int(inconsistent.sum())
    keep &= consistent

    clean = pd.DataFrame(
        {
            "ts": np.floor(ts.to_numpy()[keep]).astype(np.int64),
            "open": o[keep],
            "high": h[keep],
            "low": lo[keep],
            "close": c[keep],
            "volume": volume[keep],
        }
    )
    if clean.empty:
        raise DataValidationError("No valid rows remain after validation.")

    if not clean["ts"].is_monotonic_increasing:
        report.reordered = True
        clean = clean.sort_values("ts", kind="stable")
    before = len(clean)
    clean = clean.drop_duplicates(subset="ts", keep="first").reset_index(drop=True)
    report.dropped_duplicates = before - len(clean)

    ts_values = clean["ts"].to_numpy()
    report.rows_out = len(clean)
    report.first_ts = int(ts_values[0])
    report.last_ts = int(ts_values[-1])
    if len(ts_values) >= 2:
        diffs = np.diff(ts_values)
        timeframe = int(np.median(diffs))
        report.inferred_timeframe_seconds = timeframe
        gap_mask = diffs > timeframe * 1.5
        report.gaps = int(gap_mask.sum())
        report.max_gap_seconds = int(diffs.max())
        if diffs.max() > 5 * 86_400 and timeframe < 86_400 * 5:
            report.warnings.append(
                f"Largest gap is {diffs.max() / 86_400:.1f} days; data may be missing (gaps are not filled)."
            )
    if report.dropped_total:
        report.warnings.append(f"{report.dropped_total} invalid row(s) were dropped during validation.")
    return clean, report


def validate_bar(bar: Bar) -> str | None:
    """Return a reason string if a single streamed bar is unusable, else ``None``."""
    values = (bar.open, bar.high, bar.low, bar.close, bar.volume)
    if any(v is None or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
        return "non-finite price or volume"
    if min(bar.open, bar.high, bar.low, bar.close) <= 0:
        return "non-positive price"
    if bar.volume < 0:
        return "negative volume"
    if bar.high < max(bar.open, bar.close) or bar.low > min(bar.open, bar.close) or bar.high < bar.low:
        return "inconsistent OHLC (high/low do not bound open/close)"
    return None
