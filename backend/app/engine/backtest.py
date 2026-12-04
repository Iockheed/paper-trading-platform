"""Historical backtester built on the same ``TradingCore`` as the live simulator.

Look-ahead protection:
* Data after the requested end date is excluded before indicators are computed.
* Data before the start date is used only to warm indicators up; no orders are placed
  before the start date.
* Indicators are computed once over the (end-truncated) history for speed. This is valid
  because every strategy is causal - a property enforced by the test suite, which checks
  that full-history and bar-by-bar truncated computations produce identical signals.
* Orders created on bar ``t`` fill no earlier than the open of bar ``t+1``.

Out-of-sample evaluation splits the timeline chronologically: the first part is the
in-sample period, the final ``oos_pct`` percent is the out-of-sample period. Metrics are
reported for each segment so that performance degradation (a sign of overfitting) is
visible.
"""

from __future__ import annotations

import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from app.core.timeutil import date_to_ts, ts_to_iso
from app.engine.core import CoreState, SignalInput, StrategySlot, TradingCore
from app.engine.costs import CostModel
from app.engine.metrics import downsample, drawdown_series, equity_metrics, trade_metrics
from app.engine.models import Bar, OrderStatus, Side, floor_to_step
from app.engine.portfolio import Portfolio
from app.engine.risk import RiskManager
from app.market_data.store import MarketDataStore
from app.settings_schema import RiskSettings
from app.strategies.registry import create_strategy

MAX_CURVE_POINTS = 2500


@dataclass
class BacktestStrategyInput:
    key: str
    params: dict[str, Any]
    allocation_pct: float
    stop_loss_pct: float | None
    take_profit_pct: float | None


@dataclass
class BacktestInput:
    name: str
    symbols: list[str]
    strategies: list[BacktestStrategyInput]
    start_date: date
    end_date: date
    initial_balance: float
    costs: CostModel
    risk: RiskSettings
    apply_risk_rules: bool
    oos_pct: float


class BacktestError(ValueError):
    pass


def _segment_metrics(
    ts: np.ndarray, equity: np.ndarray, trades: list[dict[str, Any]], start_index: int, end_index: int, base_equity: float
) -> dict[str, Any]:
    seg_ts = ts[start_index:end_index]
    seg_eq = equity[start_index:end_index]
    if seg_ts.size == 0:
        return {"start": None, "end": None, **equity_metrics(seg_ts, seg_eq, base_equity), **trade_metrics([])}
    lo, hi = int(seg_ts[0]), int(seg_ts[-1])
    seg_trades = [t for t in trades if lo <= t["exit_ts"] <= hi]
    return {
        "start": ts_to_iso(lo),
        "end": ts_to_iso(hi),
        **equity_metrics(seg_ts, seg_eq, base_equity),
        **trade_metrics(seg_trades),
    }


class BacktestEngine:
    def __init__(self, store: MarketDataStore) -> None:
        self.store = store

    def run(self, spec: BacktestInput) -> dict[str, Any]:
        started = time.perf_counter()
        warnings: list[str] = []
        start_ts = date_to_ts(spec.start_date)
        end_ts = date_to_ts(spec.end_date) + 86_399
        if end_ts <= start_ts:
            raise BacktestError("End date must be after start date.")

        frames: dict[str, pd.DataFrame] = {}
        for symbol in spec.symbols:
            if not self.store.has(symbol):
                raise BacktestError(f"Unknown instrument '{symbol}'.")
            frame = self.store.history(symbol, end_ts)  # exclude data after the end date
            in_range = frame[frame["ts"] >= start_ts]
            if in_range.empty:
                warnings.append(f"{symbol}: no bars inside the selected date range; excluded.")
                continue
            frames[symbol] = frame.reset_index(drop=True)
        if not frames:
            raise BacktestError("None of the selected instruments has data in the selected date range.")

        slots: list[StrategySlot] = []
        for item in spec.strategies:
            strategy = create_strategy(item.key, item.params)
            slots.append(
                StrategySlot(
                    key=item.key,
                    name=strategy.name,
                    strategy=strategy,
                    symbols=frozenset(frames),
                    allocation_pct=item.allocation_pct,
                    stop_loss_pct=item.stop_loss_pct,
                    take_profit_pct=item.take_profit_pct,
                )
            )

        # Precompute causal indicator frames (see module docstring).
        computed: dict[tuple[str, str], tuple[pd.DataFrame, np.ndarray]] = {}
        for slot in slots:
            for symbol, frame in frames.items():
                ind = slot.strategy.compute(frame)
                computed[(slot.key, symbol)] = (ind, ind["signal"].to_numpy(dtype=np.int8))
                warm = slot.strategy.warmup_bars
                pre = int((frame["ts"] < start_ts).sum())
                if pre < warm:
                    warnings.append(
                        f"{symbol}/{slot.name}: only {pre} warm-up bars before the start date "
                        f"({warm} needed); early signals may be unavailable."
                    )

        arrays = {
            s: {c: f[c].to_numpy() for c in ("ts", "open", "high", "low", "close", "volume")} for s, f in frames.items()
        }
        pointers = {s: int(np.searchsorted(a["ts"], start_ts, side="left")) for s, a in arrays.items()}
        timeline = np.unique(np.concatenate([a["ts"][pointers[s] :] for s, a in arrays.items()]))
        if timeline.size < 2:
            raise BacktestError("Not enough bars in the selected range to run a backtest.")

        risk_settings = spec.risk if spec.apply_risk_rules else RiskSettings.permissive()
        portfolio = Portfolio(spec.initial_balance)
        qty_steps = {s: self.store.info(s).qty_step for s in frames}
        core = TradingCore(
            portfolio=portfolio,
            risk=RiskManager(risk_settings),
            costs=spec.costs,
            qty_steps=qty_steps,
            state=CoreState(peak_equity=spec.initial_balance, risk_peak_equity=spec.initial_balance),
        )
        for symbol, a in arrays.items():
            p = pointers[symbol]
            if p > 0:
                core.prices[symbol] = float(a["close"][p - 1])

        equity = np.empty(timeline.size)
        exposure_steps = 0
        trades: list[dict[str, Any]] = []
        fills = 0
        order_ids: set[str] = set()
        signals_total = 0
        signal_outcomes: Counter[str] = Counter()
        rejected: list[dict[str, Any]] = []
        rejected_by_rule: Counter[str] = Counter()
        halted_at: str | None = None
        slots_by_symbol = {s: [slot for slot in slots if s in slot.symbols] for s in frames}

        for step, ts in enumerate(timeline):
            ts = int(ts)
            core.begin_step(ts)
            for symbol, a in arrays.items():
                p = pointers[symbol]
                if p >= a["ts"].shape[0] or int(a["ts"][p]) != ts:
                    continue
                pointers[symbol] = p + 1
                bar = Bar(ts, float(a["open"][p]), float(a["high"][p]), float(a["low"][p]), float(a["close"][p]), float(a["volume"][p]))
                signals: list[SignalInput] = []
                for slot in slots_by_symbol[symbol]:
                    ind, sig = computed[(slot.key, symbol)]
                    value = int(sig[p])
                    if value == 0:
                        continue
                    action = Side.BUY if value > 0 else Side.SELL
                    if slot.signal_mode == "level":
                        # Skip the (comparatively costly) explanation when no action is needed.
                        position = portfolio.get(symbol, slot.key)
                        if (action is Side.BUY and position is not None) or (action is Side.SELL and position is None):
                            continue
                    explanation = slot.strategy.explain(ind, p, frames[symbol])
                    signals.append(SignalInput(slot, action, explanation))
                core.process_bar(symbol, bar, signals)
            point = core.end_step(ts)
            equity[step] = point.equity
            if portfolio.all_positions():
                exposure_steps += 1
            if core.state.halted and halted_at is None:
                halted_at = ts_to_iso(ts)
            events = core.drain_events()
            fills += len(events.fills)
            trades.extend(t.to_dict() for t in events.trades)
            signals_total += len(events.signals)
            for s in events.signals:
                signal_outcomes[s.outcome.value] += 1
            for order in events.orders.values():
                if order.status is OrderStatus.REJECTED:
                    rejected_by_rule[order.reject_rule or "unknown"] += 1
                    if len(rejected) < 200:
                        rejected.append(
                            {
                                "time": ts_to_iso(order.created_ts),
                                "symbol": order.symbol,
                                "strategy": order.strategy,
                                "side": order.side.value,
                                "rule": order.reject_rule,
                                "reason": order.reject_reason,
                            }
                        )
            order_ids.update(o.id for o in events.orders.values() if o.source.value != "risk")

        # --------------------------------------------------------------- benchmark
        benchmark = self._benchmark(arrays, frames, start_ts, timeline, spec)

        # --------------------------------------------------------------- metrics
        split_index = int(round(timeline.size * (1 - spec.oos_pct / 100))) if spec.oos_pct > 0 else timeline.size
        split_index = min(max(split_index, 1), timeline.size)
        overall = {**equity_metrics(timeline, equity, spec.initial_balance), **trade_metrics(trades)}
        overall["exposure_pct"] = round(exposure_steps / timeline.size * 100, 2)
        overall["open_positions_at_end"] = len(portfolio.all_positions())
        overall["unrealized_pnl_at_end"] = round(portfolio.unrealized_pnl, 2)
        overall["total_commission"] = round(portfolio.total_commission, 2)
        overall["fills"] = fills
        overall["signals"] = signals_total
        overall["rejected_orders"] = sum(rejected_by_rule.values())
        bench_metrics = equity_metrics(timeline, benchmark, spec.initial_balance)
        overall["benchmark_return_pct"] = bench_metrics["total_return_pct"]
        if overall["total_return_pct"] is not None and bench_metrics["total_return_pct"] is not None:
            overall["excess_return_pct"] = round(overall["total_return_pct"] - bench_metrics["total_return_pct"], 4)
        else:
            overall["excess_return_pct"] = None

        in_sample = _segment_metrics(timeline, equity, trades, 0, split_index, spec.initial_balance)
        out_sample = None
        bench_in = equity_metrics(timeline[:split_index], benchmark[:split_index], spec.initial_balance)
        bench_out = None
        if split_index < timeline.size:
            base = float(equity[split_index - 1])
            out_sample = _segment_metrics(timeline, equity, trades, split_index, timeline.size, base)
            bench_out = equity_metrics(
                timeline[split_index:], benchmark[split_index:], float(benchmark[split_index - 1])
            )

        per_strategy: dict[str, Any] = {}
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for t in trades:
            grouped[t["strategy"]].append(t)
        for slot in slots:
            open_pos = [p for p in portfolio.all_positions() if p.strategy == slot.key]
            per_strategy[slot.key] = {
                "name": slot.name,
                **trade_metrics(grouped.get(slot.key, [])),
                "open_positions": len(open_pos),
                "unrealized_pnl": round(sum(p.unrealized_pnl for p in open_pos), 2),
            }

        dd = drawdown_series(equity, spec.initial_balance)
        bench_dd = drawdown_series(benchmark, spec.initial_balance)
        curve = [
            {"time": int(t), "equity": round(float(e), 2), "benchmark": round(float(b), 2), "drawdown": round(float(d), 3), "benchmark_drawdown": round(float(bd), 3)}
            for t, e, b, d, bd in zip(timeline, equity, benchmark, dd, bench_dd, strict=True)
        ]
        if halted_at:
            warnings.append(f"Maximum drawdown limit triggered an emergency stop at {halted_at}; new entries were blocked afterwards.")

        return {
            "metrics": overall,
            "in_sample": in_sample,
            "out_of_sample": out_sample,
            "benchmark": {"overall": bench_metrics, "in_sample": bench_in, "out_of_sample": bench_out},
            "split_time": int(timeline[split_index]) if split_index < timeline.size else None,
            "per_strategy": per_strategy,
            "curve": downsample(curve, MAX_CURVE_POINTS),
            "trades": sorted(trades, key=lambda t: t["exit_ts"]),
            "rejections": {"by_rule": dict(rejected_by_rule), "samples": rejected},
            "signal_outcomes": dict(signal_outcomes),
            "orders": len(order_ids),
            "warnings": warnings,
            "symbols_used": list(frames),
            "bars_processed": int(timeline.size),
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        }

    def _benchmark(
        self,
        arrays: dict[str, dict[str, np.ndarray]],
        frames: dict[str, pd.DataFrame],
        start_ts: int,
        timeline: np.ndarray,
        spec: BacktestInput,
    ) -> np.ndarray:
        """Equal-weight buy-and-hold of the selected instruments, bought at each one's first open in range."""
        symbols = list(frames)
        budget = spec.initial_balance / len(symbols)
        cash = spec.initial_balance
        holdings: dict[str, float] = {}
        last_close: dict[str, float] = {}
        ptr = {s: int(np.searchsorted(arrays[s]["ts"], start_ts, side="left")) for s in symbols}
        out = np.empty(timeline.size)
        for i, ts in enumerate(timeline):
            for s in symbols:
                a = arrays[s]
                p = ptr[s]
                if p < a["ts"].shape[0] and int(a["ts"][p]) == int(ts):
                    ptr[s] = p + 1
                    if s not in holdings:
                        price, _, _ = spec.costs.aggressive_price(Side.BUY, float(a["open"][p]))
                        rate = price * (1 + spec.costs.commission_pct / 100)
                        qty = floor_to_step(max(budget - spec.costs.commission_fixed, 0) / rate, self.store.info(s).qty_step)
                        if qty > 0:
                            notional = qty * price
                            cash -= notional + spec.costs.commission(notional)
                        holdings[s] = qty
                    last_close[s] = float(a["close"][p])
            out[i] = cash + sum(q * last_close.get(s, 0.0) for s, q in holdings.items())
        return out
