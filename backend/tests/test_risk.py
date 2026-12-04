"""Every risk rule rejects with a rule id and an explanation; drawdown/daily-loss halts work."""

from __future__ import annotations

import pytest

from app.engine.models import OrderSource, OrderStatus, OrderType, Side
from app.engine.risk import RiskManager
from app.settings_schema import RiskSettings
from tests.conftest import HOUR, T0, bar, make_core


def submit(core, side=Side.BUY, qty=10.0, symbol="AAA", strategy="manual", order_type=OrderType.MARKET, ts=T0, limit=None):
    o = core.new_order(
        symbol=symbol, strategy=strategy, source=OrderSource.MANUAL, side=side, order_type=order_type, quantity=qty,
        created_ts=ts, client_order_id=f"c-{len(core._client_ids)}-{qty}-{side}-{symbol}-{strategy}", reason="test",
        limit_price=limit,
    )
    return core.submit_order(o)


def core_with(**risk_kwargs):
    risk = RiskSettings(**{"default_stop_loss_pct": 0, "default_take_profit_pct": 0, "min_order_value": 0, **risk_kwargs})
    core = make_core(risk=risk)
    core.prices.update({"AAA": 100.0, "BBB": 50.0})
    core.begin_step(T0)
    return core


def assert_rejected(order, rule: str) -> None:
    assert order.status is OrderStatus.REJECTED
    assert order.reject_rule == rule
    assert order.reject_reason and len(order.reject_reason) > 15


def test_approved_order_is_queued() -> None:
    core = core_with()
    o = submit(core, qty=10)
    assert o.status is OrderStatus.PENDING and o.id in core.pending


def test_buying_power_without_leverage() -> None:
    core = core_with(max_position_pct=1000)
    assert_rejected(submit(core, qty=150), "buying_power")  # $15,000 > $10,000 cash
    levered = core_with(max_position_pct=1000, allow_leverage=True, max_leverage=2)
    assert submit(levered, qty=150).status is OrderStatus.PENDING


def test_pending_orders_reserve_buying_power() -> None:
    core = core_with(max_position_pct=100)
    assert submit(core, qty=60, strategy="a").status is OrderStatus.PENDING
    assert_rejected(submit(core, qty=60, strategy="b"), "buying_power")


def test_position_size_limits() -> None:
    assert_rejected(submit(core_with(max_position_pct=10), qty=20), "position_size")
    assert_rejected(submit(core_with(max_position_value=500), qty=10), "position_size")


def test_max_open_positions_counts_pending_entries() -> None:
    core = core_with(max_open_positions=1)
    assert submit(core, qty=1, symbol="AAA").status is OrderStatus.PENDING
    assert_rejected(submit(core, qty=1, symbol="BBB"), "max_positions")


def test_short_selling_is_rejected() -> None:
    core = core_with()
    assert_rejected(submit(core, side=Side.SELL, qty=1), "short_selling")


def test_transaction_limits() -> None:
    core = core_with(max_orders_per_day=2)
    submit(core, qty=1)
    submit(core, qty=1, strategy="x")
    assert_rejected(submit(core, qty=1, strategy="y"), "transaction_limit")
    assert_rejected(submit(core_with(min_order_value=500), qty=1), "transaction_limit")
    assert_rejected(submit(core_with(max_order_value=500), qty=10), "transaction_limit")


def test_emergency_stop_and_market_data_rules() -> None:
    core = core_with()
    core.emergency_stop("test")
    assert_rejected(submit(core, qty=1), "emergency_stop")
    core2 = core_with()
    assert_rejected(submit(core2, qty=1, symbol="ZZZ"), "market_data")
    core2.stale_symbols.add("AAA")
    assert_rejected(submit(core2, qty=1), "market_data")


def _core_holding(**risk_kwargs):
    """A core that already holds 10 AAA for the 'manual' strategy."""
    core = core_with(max_position_pct=100, **risk_kwargs)
    submit(core, qty=10, ts=T0)
    core.begin_step(T0 + HOUR)
    core.process_bar("AAA", bar(T0 + HOUR, 100, 101, 99, 100))
    core.end_step(T0 + HOUR)
    assert core.portfolio.get("AAA", "manual").quantity == 10
    return core


@pytest.mark.parametrize(
    ("setup", "rule"),
    [
        (lambda core: core.emergency_stop("test"), "emergency_stop"),
        (lambda core: core.stale_symbols.add("AAA"), "market_data"),
        (lambda core: setattr(core.state, "day_order_count", 10_000), "transaction_limit"),
    ],
)
def test_halts_and_limits_block_entries_but_not_exits(setup, rule) -> None:
    core = _core_holding(max_orders_per_day=50)
    setup(core)
    assert_rejected(submit(core, qty=1, ts=T0 + HOUR), rule)
    exit_order = submit(core, side=Side.SELL, qty=10, ts=T0 + HOUR)
    assert exit_order.status is OrderStatus.PENDING
    # An exit can still never exceed the position (no short selling).
    assert_rejected(submit(core, side=Side.SELL, qty=1, ts=T0 + HOUR), "short_selling")


def test_exit_outside_session_waits_for_the_session() -> None:
    core = _core_holding(session_enabled=True, session_start="00:00", session_end="02:00", session_days=list(range(7)))
    late = T0 + 5 * HOUR  # outside the 00:00-02:00 session
    assert_rejected(submit(core, qty=1, ts=late), "trading_session")
    exit_order = submit(core, side=Side.SELL, qty=10, ts=late)
    assert exit_order.status is OrderStatus.PENDING
    core.begin_step(late + HOUR)
    core.process_bar("AAA", bar(late + HOUR, 100, 101, 99, 100))  # still outside: no fill
    assert exit_order.id in core.pending
    next_session = T0 + 24 * HOUR
    core.begin_step(next_session)
    core.process_bar("AAA", bar(next_session, 100, 101, 99, 100))
    assert exit_order.status is OrderStatus.FILLED
    assert core.portfolio.get("AAA", "manual") is None


def test_invalid_quantity_and_limit_orders() -> None:
    core = core_with()
    assert_rejected(submit(core, qty=1.5), "invalid_order")  # lot size 1
    assert_rejected(submit(core, qty=1, order_type=OrderType.LIMIT, limit=None), "invalid_order")


def test_trading_session_restrictions() -> None:
    rm = RiskManager(RiskSettings(session_enabled=True, session_start="14:00", session_end="21:00", session_days=[0, 1, 2, 3, 4]))
    monday = T0  # 2024-01-01 00:00 UTC, Monday
    assert not rm.in_session(monday)
    assert rm.in_session(monday + 15 * HOUR)
    assert not rm.in_session(monday + 21 * HOUR)  # end is exclusive
    assert not rm.in_session(monday + 5 * 86_400 + 15 * HOUR)  # Saturday
    overnight = RiskManager(RiskSettings(session_enabled=True, session_start="22:00", session_end="02:00", session_days=list(range(7))))
    assert overnight.in_session(monday + 23 * HOUR) and overnight.in_session(monday + 1 * HOUR)
    assert not overnight.in_session(monday + 12 * HOUR)
    ny = RiskManager(RiskSettings(session_timezone="America/New_York"))
    assert ny.day_key(monday + 3 * HOUR) == "2023-12-31"  # still Sunday in New York

    core = core_with(session_enabled=True, session_start="14:00", session_end="21:00")
    assert_rejected(submit(core, qty=1, ts=T0), "trading_session")


def test_daily_loss_limit_blocks_new_entries_until_next_day() -> None:
    core = core_with(max_daily_loss_pct=2, max_position_pct=100)
    submit(core, qty=90, ts=T0)
    core.begin_step(T0 + HOUR)
    core.process_bar("AAA", bar(T0 + HOUR, 100, 100, 96, 96))  # fills at 100, marks at 96 -> -3.6% equity
    core.end_step(T0 + HOUR)
    assert core.state.daily_halt
    assert_rejected(submit(core, qty=1, symbol="BBB", ts=T0 + HOUR), "daily_loss")
    # Selling (reducing risk) is still allowed.
    assert submit(core, side=Side.SELL, qty=10, ts=T0 + HOUR).status is OrderStatus.PENDING
    core.begin_step(T0 + 86_400)  # next day
    assert not core.state.daily_halt


def test_max_drawdown_triggers_emergency_stop_and_clear_rebases() -> None:
    core = core_with(max_drawdown_pct=5, max_position_pct=100, max_daily_loss_pct=0)
    submit(core, qty=90, ts=T0)
    core.begin_step(T0 + HOUR)
    core.process_bar("AAA", bar(T0 + HOUR, 100, 100, 92, 93))
    core.end_step(T0 + HOUR)
    assert core.state.halted and "drawdown" in (core.state.halt_reason or "")
    pending = submit(core, qty=1, symbol="BBB", ts=T0 + HOUR)
    assert_rejected(pending, "emergency_stop")
    core.clear_emergency()
    assert not core.state.halted
    assert core.state.risk_peak_equity == pytest.approx(core.portfolio.equity)


def test_strategy_allocation_is_capped_to_position_limit() -> None:
    from app.engine.core import SignalInput, StrategySlot
    from app.strategies.registry import create_strategy

    core = core_with(max_position_pct=20)
    slot = StrategySlot("buy_and_hold", "B&H", create_strategy("buy_and_hold"), frozenset({"AAA"}), 90.0, 0.0, 0.0)
    core.process_bar("AAA", bar(T0, 100, 101, 99, 100), [SignalInput(slot, Side.BUY, "hold")])
    orders = list(core.events.orders.values())
    assert len(orders) == 1 and orders[0].status is OrderStatus.PENDING
    assert orders[0].quantity == 20  # 20% of $10,000 at $100 (costs are zero here), not the requested 90%
    assert "capped" in orders[0].reason
