"""Performance statistics are computed from data, and reported as None when not computable."""

from __future__ import annotations

import numpy as np
import pytest

from app.engine.metrics import daily_returns, downsample, drawdown_series, equity_metrics, trade_metrics

DAY = 86_400


def test_max_drawdown_known_curve() -> None:
    equity = np.array([100.0, 120.0, 90.0, 130.0])
    assert drawdown_series(equity, 100).max() == pytest.approx(25.0)
    ts = np.arange(4) * DAY
    assert equity_metrics(ts, equity, 100)["max_drawdown_pct"] == pytest.approx(25.0)


def test_initial_balance_counts_as_first_peak() -> None:
    assert drawdown_series(np.array([90.0, 95.0]), 100).max() == pytest.approx(10.0)


def test_total_return_and_cagr() -> None:
    ts = np.array([0, 365 * DAY])
    m = equity_metrics(ts, np.array([10_000.0, 11_000.0]), 10_000)
    assert m["total_return_pct"] == pytest.approx(10.0)
    assert m["cagr_pct"] == pytest.approx(10.0, rel=1e-2)


def test_sharpe_none_when_undefined() -> None:
    ts = np.arange(30) * DAY
    flat = equity_metrics(ts, np.full(30, 10_000.0), 10_000)
    assert flat["sharpe"] is None and flat["volatility_pct"] is None
    assert equity_metrics(np.array([]), np.array([]), 10_000)["sharpe"] is None


def test_sharpe_sign_and_annualization() -> None:
    rng = np.random.default_rng(1)
    rets = rng.normal(0.001, 0.01, 365)
    equity = 10_000 * np.cumprod(1 + rets)
    ts = np.arange(365) * DAY
    m = equity_metrics(ts, equity, 10_000)
    daily = daily_returns(ts, equity, 10_000)
    expected = daily.mean() / daily.std(ddof=1) * np.sqrt(daily.size / ((ts[-1] - ts[0]) / (365.25 * DAY)))
    assert m["sharpe"] == pytest.approx(expected, abs=1e-3)  # reported rounded to 3 decimals


def test_trade_metrics() -> None:
    trades = [{"net_pnl": 100, "return_pct": 1}, {"net_pnl": -50, "return_pct": -0.5}, {"net_pnl": 30, "return_pct": 0.3}]
    m = trade_metrics(trades)
    assert m["trades"] == 3 and m["wins"] == 2 and m["losses"] == 1
    assert m["win_rate_pct"] == pytest.approx(66.6667, rel=1e-4)
    assert m["profit_factor"] == pytest.approx(130 / 50)
    assert m["net_pnl"] == pytest.approx(80)
    only_wins = trade_metrics([{"net_pnl": 10, "return_pct": 1}])
    assert only_wins["profit_factor"] is None and only_wins["profit_factor_infinite"]
    empty = trade_metrics([])
    assert empty["win_rate_pct"] is None and empty["profit_factor"] is None


def test_downsample_keeps_last_point() -> None:
    points = list(range(10_001))
    thin = downsample(points, 1000)
    assert len(thin) <= 1001 and thin[-1] == 10_000 and thin[0] == 0
    assert downsample(points[:5], 1000) == points[:5]
