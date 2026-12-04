"""In-memory store of validated OHLCV frames, one per instrument."""

from __future__ import annotations

import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.core.timeutil import bucket_start, timeframe_label
from app.engine.models import Bar
from app.market_data.validation import DataValidationError, ValidationReport, normalize_ohlcv


@dataclass(slots=True)
class InstrumentInfo:
    symbol: str
    name: str
    asset_class: str
    timeframe: str
    timeframe_seconds: int
    source: str
    file_name: str
    qty_step: float
    enabled: bool = True
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class MarketDataStore:
    def __init__(self) -> None:
        self._frames: dict[str, pd.DataFrame] = {}
        self._ts: dict[str, np.ndarray] = {}
        self._info: dict[str, InstrumentInfo] = {}
        self._reports: dict[str, ValidationReport] = {}
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ loading
    def load_csv(self, info: InstrumentInfo, path: Path) -> ValidationReport:
        if not path.exists():
            raise DataValidationError(f"Data file not found: {path.name}")
        raw = pd.read_csv(path)
        return self.load_frame(info, raw)

    def load_frame(self, info: InstrumentInfo, raw: pd.DataFrame) -> ValidationReport:
        frame, report = normalize_ohlcv(raw)
        if report.inferred_timeframe_seconds:
            info.timeframe_seconds = int(report.inferred_timeframe_seconds)
            info.timeframe = timeframe_label(info.timeframe_seconds)
        with self._lock:
            self._frames[info.symbol] = frame
            self._ts[info.symbol] = frame["ts"].to_numpy(dtype=np.int64)
            self._info[info.symbol] = info
            self._reports[info.symbol] = report
        return report

    def remove(self, symbol: str) -> None:
        with self._lock:
            for mapping in (self._frames, self._ts, self._info, self._reports):
                mapping.pop(symbol, None)

    # ------------------------------------------------------------------ access
    def has(self, symbol: str) -> bool:
        return symbol in self._frames

    def symbols(self) -> list[str]:
        return sorted(self._frames)

    def info(self, symbol: str) -> InstrumentInfo:
        return self._info[symbol]

    def all_info(self) -> list[InstrumentInfo]:
        return [self._info[s] for s in self.symbols()]

    def report(self, symbol: str) -> ValidationReport | None:
        return self._reports.get(symbol)

    def frame(self, symbol: str) -> pd.DataFrame:
        return self._frames[symbol]

    def timestamps(self, symbol: str) -> np.ndarray:
        return self._ts[symbol]

    def bar_count_until(self, symbol: str, ts: int) -> int:
        """Number of bars with ``bar.ts <= ts``."""
        return int(np.searchsorted(self._ts[symbol], ts, side="right"))

    def index_of(self, symbol: str, ts: int) -> int | None:
        arr = self._ts[symbol]
        i = int(np.searchsorted(arr, ts, side="left"))
        return i if i < arr.shape[0] and int(arr[i]) == ts else None

    def bar_at(self, symbol: str, index: int) -> Bar:
        row = self._frames[symbol].iloc[index]
        return Bar(
            ts=int(row["ts"]),
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
            volume=float(row["volume"]),
        )

    def last_close_until(self, symbol: str, ts: int) -> float | None:
        n = self.bar_count_until(symbol, ts)
        if n == 0:
            return None
        return float(self._frames[symbol]["close"].iat[n - 1])

    def history(self, symbol: str, until_ts: int) -> pd.DataFrame:
        return self._frames[symbol].iloc[: self.bar_count_until(symbol, until_ts)]

    def range(self, symbol: str) -> tuple[int, int]:
        arr = self._ts[symbol]
        return int(arr[0]), int(arr[-1])


def resample(df: pd.DataFrame, timeframe_seconds: int) -> pd.DataFrame:
    """Aggregate bars into a higher timeframe (UTC-aligned buckets)."""
    if df.empty:
        return df.copy()
    buckets = bucket_start(df["ts"].to_numpy(dtype=np.int64), timeframe_seconds)
    grouped = df.groupby(buckets, sort=True)
    out = pd.DataFrame(
        {
            "open": grouped["open"].first(),
            "high": grouped["high"].max(),
            "low": grouped["low"].min(),
            "close": grouped["close"].last(),
            "volume": grouped["volume"].sum(),
        }
    )
    out.insert(0, "ts", out.index.to_numpy(dtype=np.int64))
    return out.reset_index(drop=True)
