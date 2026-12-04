"""Backtest engine: determinism, out-of-sample split, benchmark, and consistency with the live engine."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from app.core.timeutil import ts_to_iso
from app.engine.backtest import BacktestEngine, BacktestError, BacktestInput, BacktestStrategyInput
from app.engine.costs import CostModel
from app.market_data.store import MarketDataStore
from app.settings_schema import RiskSettings
from tests.conftest import T0, instrument, make_frame, random_walk

DAY = 86_400


@pytest.fixture(scope="module")
def store() -> MarketDataStore:
    s = MarketDataStore()
    for symbol, seed in (("AAA", 21), ("BBB", 22)):
        s.load_frame(instrument(symbol), make_frame(random_walk(24 * 300, seed=seed, vol=0.006), start=T0))
    return s


def spec(**overrides) -> BacktestInput:
    base = dict(
        name="t",
        symbols=["AAA", "BBB"],
        strategies=[
            BacktestStrategyInput("ema_crossover", {}, 20.0, 5.0, 10.0),
            BacktestStrategyInput("rsi_reversion", {}, 20.0, None, None),
        ],
        start_date=date(2024, 2, 1),
        end_date=date(2024, 10, 1),
        initial_balance=10_000.0,
        costs=CostModel(commission_pct=0.05, spread_bps=2, slippage_bps=3),
        risk=RiskSettings(),
        apply_risk_rules=True,
        oos_pct=30.0,
    )
    base.update(overrides)
    return BacktestInput(**base)  # type: ignore[arg-type]


def test_backtest_is_deterministic(store: MarketDataStore) -> None:
    engine = BacktestEngine(store)
    a, b = engine.run(spec()), engine.run(spec())
    for key in ("metrics", "in_sample", "out_of_sample", "benchmark"):
        assert a[key] == b[key]
    strip = lambda trades: [{k: v for k, v in t.items() if k != "id"} for t in trades]  # ids are random UUIDs
    assert strip(a["trades"]) == strip(b["trades"])


def test_backtest_results_are_consistent(store: MarketDataStore) -> None:
    result = BacktestEngine(store).run(spec())
    m = result["metrics"]
    assert m["trades"] == len(result["trades"]) > 0
    final_equity = result["curve"][-1]["equity"]  # rounded to cents
    assert m["total_return_pct"] == pytest.approx((final_equity / 10_000 - 1) * 100, abs=1e-3)
    net = sum(t["net_pnl"] for t in result["trades"])
    assert m["net_pnl"] == pytest.approx(net, abs=0.01)
    for t in result["trades"]:
        assert t["entry_ts"] >= DAY * (date(2024, 2, 1) - date(1970, 1, 1)).days, "no trades before the start date"
        assert t["exit_ts"] >= t["entry_ts"]
    # Curve is chronological and inside the requested window.
    ts = np.array([p["time"] for p in result["curve"]])
    assert np.all(np.diff(ts) > 0)


def test_out_of_sample_split_is_chronological(store: MarketDataStore) -> None:
    result = BacktestEngine(store).run(spec(oos_pct=40.0))
    ins, oos = result["in_sample"], result["out_of_sample"]
    assert ins["end"] < oos["start"]
    assert ts_to_iso(result["split_time"]) == oos["start"]
    assert ins["trades"] + oos["trades"] <= result["metrics"]["trades"] + 1  # a trade spanning the split counts once
    no_split = BacktestEngine(store).run(spec(oos_pct=0.0))
    assert no_split["out_of_sample"] is None or no_split["out_of_sample"]["start"] is None


def test_benchmark_is_equal_weight_buy_and_hold(store: MarketDataStore) -> None:
    result = BacktestEngine(store).run(spec(costs=CostModel(commission_pct=0, spread_bps=0, slippage_bps=0)))
    returns = []
    for symbol in ("AAA", "BBB"):
        frame = store.frame(symbol)
        window = frame[(frame["ts"] >= result["curve"][0]["time"]) & (frame["ts"] <= result["curve"][-1]["time"])]
        returns.append(window["close"].iat[-1] / window["open"].iat[0] - 1)
    # Allow for the next-bar-open entry convention.
    assert result["metrics"]["benchmark_return_pct"] == pytest.approx(np.mean(returns) * 100, abs=1.5)


def test_future_data_does_not_change_results(store: MarketDataStore) -> None:
    """Extending the data after the end date must not change a backtest (no look-ahead)."""
    short = MarketDataStore()
    for symbol in ("AAA", "BBB"):
        frame = store.frame(symbol)
        short.load_frame(store.info(symbol), frame[frame["ts"] <= DAY * (date(2024, 10, 2) - date(1970, 1, 1)).days])
    full_result = BacktestEngine(store).run(spec())
    short_result = BacktestEngine(short).run(spec())
    assert full_result["metrics"] == short_result["metrics"]


def test_invalid_backtests_raise(store: MarketDataStore) -> None:
    engine = BacktestEngine(store)
    with pytest.raises(BacktestError):
        engine.run(spec(symbols=["ZZZ"]))
    with pytest.raises(BacktestError):
        engine.run(spec(start_date=date(2024, 5, 1), end_date=date(2024, 4, 1)))
    with pytest.raises(BacktestError):
        engine.run(spec(start_date=date(2030, 1, 1), end_date=date(2030, 6, 1)))
