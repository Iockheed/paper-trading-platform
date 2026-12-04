"""Causal technical indicators that replicate TradingView Pine Script built-ins.

Every function here is *causal*: the value at row ``t`` depends only on rows ``<= t``.
This is what prevents look-ahead bias and repainting; it is verified by the test suite
(``tests/test_strategies.py``) by comparing full-history and truncated computations.

* ``ema`` matches ``ta.ema`` (seeded with an SMA of the first ``length`` values).
* ``rma`` matches ``ta.rma`` (Wilder smoothing, also SMA-seeded).
* ``rsi`` matches ``ta.rsi``; ``macd`` matches ``ta.macd``; ``bollinger`` matches ``ta.bb``
  (population standard deviation, like ``ta.stdev`` with ``biased=true``).
* ``crossover`` / ``crossunder`` match ``ta.crossover`` / ``ta.crossunder``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def sma(source: pd.Series, length: int) -> pd.Series:
    return source.rolling(window=length, min_periods=length).mean()


def _seeded_recursive(source: pd.Series, length: int, alpha: float) -> pd.Series:
    values = source.to_numpy(dtype=float, copy=True)
    out = np.full(values.shape[0], np.nan)
    finite = np.isfinite(values)
    if length < 1 or not finite.any():
        return pd.Series(out, index=source.index)
    first = int(np.argmax(finite))
    seed_end = first + length
    if seed_end > values.shape[0]:
        return pd.Series(out, index=source.index)
    tail = values[seed_end - 1 :].copy()
    tail[0] = values[first:seed_end].mean()
    smoothed = pd.Series(tail).ewm(alpha=alpha, adjust=False).mean().to_numpy()
    out[seed_end - 1 :] = smoothed
    return pd.Series(out, index=source.index)


def ema(source: pd.Series, length: int) -> pd.Series:
    return _seeded_recursive(source, length, 2.0 / (length + 1.0))


def rma(source: pd.Series, length: int) -> pd.Series:
    return _seeded_recursive(source, length, 1.0 / length)


def rsi(source: pd.Series, length: int) -> pd.Series:
    change = source.diff()
    up = rma(change.clip(lower=0.0), length).to_numpy()
    down = rma((-change).clip(lower=0.0), length).to_numpy()
    valid = np.isfinite(up) & np.isfinite(down)
    with np.errstate(divide="ignore", invalid="ignore"):
        raw = 100.0 - 100.0 / (1.0 + up / down)
    result = np.where(down == 0, 100.0, np.where(up == 0, 0.0, raw))
    return pd.Series(np.where(valid, result, np.nan), index=source.index)


def macd(source: pd.Series, fast: int, slow: int, signal: int) -> tuple[pd.Series, pd.Series, pd.Series]:
    macd_line = ema(source, fast) - ema(source, slow)
    signal_line = ema(macd_line, signal)
    return macd_line, signal_line, macd_line - signal_line


def bollinger(source: pd.Series, length: int, mult: float) -> tuple[pd.Series, pd.Series, pd.Series]:
    basis = sma(source, length)
    deviation = source.rolling(window=length, min_periods=length).std(ddof=0) * mult
    return basis, basis + deviation, basis - deviation


def _as_array(value: pd.Series | float, n: int) -> np.ndarray:
    if isinstance(value, pd.Series):
        return value.to_numpy(dtype=float)
    return np.full(n, float(value))


def crossover(a: pd.Series, b: pd.Series | float) -> np.ndarray:
    """``a`` crosses above ``b``: ``a > b`` now and ``a <= b`` on the previous bar."""
    n = len(a)
    av, bv = _as_array(a, n), _as_array(b, n)
    prev_a = np.concatenate(([np.nan], av[:-1])) if n else av
    prev_b = np.concatenate(([np.nan], bv[:-1])) if n else bv
    with np.errstate(invalid="ignore"):
        return (av > bv) & (prev_a <= prev_b)


def crossunder(a: pd.Series, b: pd.Series | float) -> np.ndarray:
    """``a`` crosses below ``b``: ``a < b`` now and ``a >= b`` on the previous bar."""
    n = len(a)
    av, bv = _as_array(a, n), _as_array(b, n)
    prev_a = np.concatenate(([np.nan], av[:-1])) if n else av
    prev_b = np.concatenate(([np.nan], bv[:-1])) if n else bv
    with np.errstate(invalid="ignore"):
        return (av < bv) & (prev_a >= prev_b)


def signal_column(buy: np.ndarray, sell: np.ndarray) -> np.ndarray:
    """Combine boolean entry/exit arrays into an int8 column (1 = buy, -1 = sell, 0 = none)."""
    return np.where(buy, 1, np.where(sell, -1, 0)).astype(np.int8)
