"""Performance statistics computed strictly from simulated equity curves and trades.

When a statistic is not computable from the available data (for example a Sharpe ratio
with fewer than two daily returns) it is reported as ``None`` and shown as "n/a" -
never estimated or invented.

Conventions:
* Returns for Sharpe/Sortino/volatility are *daily* (last equity per UTC calendar day),
  annualized by the observed number of trading days per year in the sample. Risk-free
  rate is assumed to be 0.
* Max drawdown is computed on the full-resolution equity curve, including the initial
  balance as the first peak.
* Profit factor = gross profit / gross loss of closed trades (net of commissions).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np

SECONDS_PER_YEAR = 365.25 * 86_400


def _f(value: float | None, digits: int = 4) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(float(value), digits)


def drawdown_series(equity: np.ndarray, initial: float | None = None) -> np.ndarray:
    if equity.size == 0:
        return equity
    start = equity[0] if initial is None else max(initial, 0.0)
    peaks = np.maximum.accumulate(np.concatenate(([start], equity)))[1:]
    with np.errstate(divide="ignore", invalid="ignore"):
        dd = np.where(peaks > 0, (peaks - equity) / peaks * 100, 0.0)
    return dd


def daily_returns(ts: np.ndarray, equity: np.ndarray, initial: float) -> np.ndarray:
    if equity.size == 0:
        return np.array([])
    days = ts // 86_400
    last_of_day = np.flatnonzero(np.diff(days) != 0)
    idx = np.concatenate((last_of_day, [equity.size - 1]))
    closes = np.concatenate(([initial], equity[idx]))
    with np.errstate(divide="ignore", invalid="ignore"):
        rets = closes[1:] / closes[:-1] - 1
    return rets[np.isfinite(rets)]


def equity_metrics(ts: np.ndarray, equity: np.ndarray, initial: float) -> dict[str, Any]:
    ts = np.asarray(ts, dtype=np.int64)
    equity = np.asarray(equity, dtype=float)
    if equity.size == 0 or initial <= 0:
        return {
            "start_equity": _f(initial, 2),
            "end_equity": None,
            "total_return_pct": None,
            "cagr_pct": None,
            "max_drawdown_pct": None,
            "volatility_pct": None,
            "sharpe": None,
            "sortino": None,
            "calmar": None,
            "days": 0,
            "bars": 0,
        }
    end = float(equity[-1])
    total_return = (end / initial - 1) * 100
    span_years = (int(ts[-1]) - int(ts[0])) / SECONDS_PER_YEAR if ts.size > 1 else 0.0
    cagr = None
    if span_years >= 30 / 365.25 and end > 0:
        cagr = ((end / initial) ** (1 / span_years) - 1) * 100
    dd = drawdown_series(equity, initial)
    max_dd = float(dd.max()) if dd.size else 0.0

    rets = daily_returns(ts, equity, initial)
    sharpe = sortino = volatility = None
    if rets.size >= 2 and span_years > 0:
        periods = rets.size / max(span_years, rets.size / 365.25)
        std = float(np.std(rets, ddof=1))
        mean = float(np.mean(rets))
        if std > 0:
            sharpe = mean / std * math.sqrt(periods)
            volatility = std * math.sqrt(periods) * 100
        downside = rets[rets < 0]
        if downside.size >= 1:
            downside_dev = math.sqrt(float(np.mean(np.minimum(rets, 0.0) ** 2)))
            if downside_dev > 0:
                sortino = mean / downside_dev * math.sqrt(periods)
    calmar = cagr / max_dd if (cagr is not None and max_dd > 0) else None
    return {
        "start_equity": _f(initial, 2),
        "end_equity": _f(end, 2),
        "total_return_pct": _f(total_return),
        "cagr_pct": _f(cagr),
        "max_drawdown_pct": _f(max_dd),
        "volatility_pct": _f(volatility),
        "sharpe": _f(sharpe),
        "sortino": _f(sortino),
        "calmar": _f(calmar),
        "days": int(rets.size),
        "bars": int(equity.size),
    }


def trade_metrics(trades: Sequence[dict[str, Any]]) -> dict[str, Any]:
    pnl = np.array([float(t["net_pnl"]) for t in trades], dtype=float)
    returns = np.array([float(t["return_pct"]) for t in trades], dtype=float)
    count = int(pnl.size)
    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]
    gross_profit = float(wins.sum()) if wins.size else 0.0
    gross_loss = float(-losses.sum()) if losses.size else 0.0
    profit_factor: float | None = None
    profit_factor_infinite = False
    if gross_loss > 0:
        profit_factor = gross_profit / gross_loss
    elif gross_profit > 0:
        profit_factor_infinite = True
    return {
        "trades": count,
        "wins": int(wins.size),
        "losses": int(losses.size),
        "win_rate_pct": _f(wins.size / count * 100) if count else None,
        "net_pnl": _f(float(pnl.sum()), 2) if count else 0.0,
        "gross_profit": _f(gross_profit, 2),
        "gross_loss": _f(gross_loss, 2),
        "profit_factor": _f(profit_factor),
        "profit_factor_infinite": profit_factor_infinite,
        "avg_trade": _f(float(pnl.mean()), 2) if count else None,
        "avg_win": _f(float(wins.mean()), 2) if wins.size else None,
        "avg_loss": _f(float(losses.mean()), 2) if losses.size else None,
        "avg_return_pct": _f(float(returns.mean())) if count else None,
        "best_trade": _f(float(pnl.max()), 2) if count else None,
        "worst_trade": _f(float(pnl.min()), 2) if count else None,
        "expectancy": _f(float(pnl.mean()), 2) if count else None,
    }


def downsample(points: list[Any], max_points: int) -> list[Any]:
    """Uniformly thin a series for transport, always keeping the last point."""
    n = len(points)
    if n <= max_points or max_points < 2:
        return points
    stride = math.ceil(n / (max_points - 1))
    result = points[::stride]
    if result[-1] is not points[-1]:
        result.append(points[-1])
    return result
