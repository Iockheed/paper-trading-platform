"""Indicators must match the Pine Script reference algorithms (ta.ema, ta.rma, ta.rsi, ta.macd, ta.bb)."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from app.strategies import indicators as ta
from tests.conftest import random_walk


def pine_recursive(values: list[float], length: int, alpha: float) -> list[float]:
    """Literal translation of Pine's ta.ema / ta.rma: SMA seed, then recursive smoothing."""
    out: list[float] = []
    prev = math.nan
    window: list[float] = []
    for v in values:
        if math.isnan(v):
            out.append(math.nan)
            continue
        window.append(v)
        if math.isnan(prev):
            if len(window) >= length:
                prev = sum(window[-length:]) / length
            out.append(prev)
        else:
            prev = alpha * v + (1 - alpha) * prev
            out.append(prev)
    return out


def assert_series_close(actual: pd.Series, expected: list[float], tol: float = 1e-9) -> None:
    a = actual.to_numpy(dtype=float)
    e = np.asarray(expected, dtype=float)
    assert a.shape == e.shape
    assert np.array_equal(np.isnan(a), np.isnan(e))
    mask = ~np.isnan(a)
    assert np.allclose(a[mask], e[mask], atol=tol, rtol=1e-9)


def test_ema_matches_pine_reference() -> None:
    values = list(random_walk(300, seed=1))
    for length in (2, 5, 12, 26, 50):
        assert_series_close(ta.ema(pd.Series(values), length), pine_recursive(values, length, 2 / (length + 1)))


def test_ema_known_values() -> None:
    result = ta.ema(pd.Series([1.0, 2.0, 3.0, 4.0, 5.0]), 3)
    assert math.isnan(result.iat[0]) and math.isnan(result.iat[1])
    assert result.iat[2] == pytest.approx(2.0)  # SMA seed of 1, 2, 3
    assert result.iat[3] == pytest.approx(0.5 * 4 + 0.5 * 2.0)
    assert result.iat[4] == pytest.approx(0.5 * 5 + 0.5 * 3.0)


def test_rma_matches_pine_reference() -> None:
    values = list(random_walk(200, seed=2))
    assert_series_close(ta.rma(pd.Series(values), 14), pine_recursive(values, 14, 1 / 14))


def test_rsi_matches_pine_reference() -> None:
    closes = list(random_walk(400, seed=3))
    length = 14
    changes = [math.nan] + [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    up = pine_recursive([max(c, 0.0) if not math.isnan(c) else math.nan for c in changes], length, 1 / length)
    down = pine_recursive([max(-c, 0.0) if not math.isnan(c) else math.nan for c in changes], length, 1 / length)
    expected = []
    for u, d in zip(up, down, strict=True):
        if math.isnan(u) or math.isnan(d):
            expected.append(math.nan)
        elif d == 0:
            expected.append(100.0)
        elif u == 0:
            expected.append(0.0)
        else:
            expected.append(100 - 100 / (1 + u / d))
    assert_series_close(ta.rsi(pd.Series(closes), length), expected, tol=1e-8)


def test_rsi_extremes() -> None:
    rising = ta.rsi(pd.Series(np.arange(1, 60, dtype=float)), 14)
    falling = ta.rsi(pd.Series(np.arange(60, 1, -1, dtype=float)), 14)
    assert rising.dropna().eq(100.0).all()
    assert falling.dropna().eq(0.0).all()
    assert rising.notna().sum() == 59 - 14


def test_macd_components() -> None:
    closes = pd.Series(random_walk(300, seed=4))
    line, signal, hist = ta.macd(closes, 12, 26, 9)
    expected_line = ta.ema(closes, 12) - ta.ema(closes, 26)
    assert_series_close(line, list(expected_line))
    assert_series_close(signal, pine_recursive(list(expected_line), 9, 2 / 10))
    assert np.allclose((line - signal).dropna(), hist.dropna())
    assert signal.first_valid_index() == 25 + 8  # slow-1 plus signal-1


def test_bollinger_uses_population_std() -> None:
    closes = pd.Series(random_walk(120, seed=5))
    basis, upper, lower = ta.bollinger(closes, 20, 2.0)
    window = closes.iloc[80:100].to_numpy()
    assert basis.iat[99] == pytest.approx(window.mean())
    assert upper.iat[99] == pytest.approx(window.mean() + 2 * window.std(ddof=0))
    assert lower.iat[99] == pytest.approx(window.mean() - 2 * window.std(ddof=0))
    assert basis.iloc[:19].isna().all()


def test_crossover_and_crossunder_definitions() -> None:
    a = pd.Series([1.0, 2.0, 3.0, 2.0, 1.0, 2.0])
    b = pd.Series([2.0, 2.0, 2.0, 2.0, 2.0, 2.0])
    # crossover: a > b now and a <= b on the previous bar (equality counts as "not above")
    assert ta.crossover(a, b).tolist() == [False, False, True, False, False, False]
    assert ta.crossunder(a, b).tolist() == [False, False, False, False, True, False]
    assert ta.crossover(a, 1.5).tolist() == [False, True, False, False, False, True]


def test_crossover_ignores_nan() -> None:
    a = pd.Series([np.nan, 1.0, 3.0])
    b = pd.Series([2.0, np.nan, 2.0])
    assert not ta.crossover(a, b).any()
