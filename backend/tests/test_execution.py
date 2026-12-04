"""Order matching, costs, fill timing and bracket exits."""

from __future__ import annotations

import pytest

from app.engine.costs import CostModel
from app.engine.execution import check_brackets, match_order
from app.engine.models import Order, OrderSource, OrderStatus, OrderType, Position, Side
from tests.conftest import HOUR, T0, bar, make_core

COSTS = CostModel(commission_pct=0.1, commission_fixed=1.0, spread_bps=10.0, slippage_bps=5.0)


def order(side: Side, order_type: OrderType = OrderType.MARKET, limit: float | None = None, stop: float | None = None) -> Order:
    return Order(
        id="o1",
        client_order_id="c1",
        symbol="AAA",
        strategy="manual",
        source=OrderSource.MANUAL,
        side=side,
        order_type=order_type,
        quantity=10,
        created_ts=T0,
        created_at="",
        limit_price=limit,
        stop_price=stop,
    )


def test_commission_is_fixed_plus_percentage() -> None:
    assert COSTS.commission(10_000) == pytest.approx(1.0 + 10.0)
    assert CostModel(commission_pct=0, commission_fixed=0).commission(5_000) == 0


def test_market_orders_pay_half_spread_and_slippage() -> None:
    b = bar(T0 + HOUR, 100, 105, 95, 101)
    buy = match_order(order(Side.BUY), b, COSTS)
    sell = match_order(order(Side.SELL), b, COSTS)
    assert buy is not None and sell is not None
    assert buy.price == pytest.approx(100 * (1 + 0.0005 + 0.0005))
    assert sell.price == pytest.approx(100 * (1 - 0.0005 - 0.0005))
    assert buy.spread_per_unit == pytest.approx(0.05)
    assert buy.slippage_per_unit == pytest.approx(0.05)


@pytest.mark.parametrize(
    ("o", "h", "lo", "expected"),
    [
        (98, 101, 97, 98),  # opens below the limit: filled at the (better) open
        (101, 102, 99.4, 99.5),  # trades through the limit: filled at the limit
        (101, 102, 99.9, None),  # never reaches the limit
    ],
)
def test_buy_limit(o: float, h: float, lo: float, expected: float | None) -> None:
    result = match_order(order(Side.BUY, OrderType.LIMIT, limit=99.5), bar(T0, o, h, lo, o), COSTS)
    if expected is None:
        assert result is None
    else:
        assert result is not None and result.price == pytest.approx(expected) and result.slippage_per_unit == 0


def test_buy_limit_requires_trade_through() -> None:
    # Low exactly equal to the limit is not enough (queue position unknown): conservative.
    assert match_order(order(Side.BUY, OrderType.LIMIT, limit=99.0), bar(T0, 101, 102, 99.0, 100), COSTS) is None


def test_sell_limit_and_stops() -> None:
    assert match_order(order(Side.SELL, OrderType.LIMIT, limit=105), bar(T0, 100, 105.5, 99, 104), COSTS).price == 105  # type: ignore[union-attr]
    gap = match_order(order(Side.BUY, OrderType.STOP, stop=102), bar(T0, 104, 106, 103, 105), COSTS)
    assert gap is not None and gap.trigger == "stop_gap"
    assert gap.price == pytest.approx(104 * 1.001)  # gap: filled at the open plus costs
    through = match_order(order(Side.BUY, OrderType.STOP, stop=102), bar(T0, 100, 103, 99, 101), COSTS)
    assert through is not None and through.price == pytest.approx(102 * 1.001)
    assert match_order(order(Side.BUY, OrderType.STOP, stop=102), bar(T0, 100, 101.9, 99, 101), COSTS) is None
    sell_stop = match_order(order(Side.SELL, OrderType.STOP, stop=98), bar(T0, 97, 99, 96, 98), COSTS)
    assert sell_stop is not None and sell_stop.price == pytest.approx(97 * 0.999)


def _position(sl: float | None, tp: float | None) -> Position:
    return Position("AAA", "s", 10, 100.0, T0, 100.0, stop_loss=sl, take_profit=tp)


def test_brackets_conservative_ordering() -> None:
    zero = CostModel(commission_pct=0, spread_bps=0, slippage_bps=0)
    # Both levels inside the range: stop-loss assumed first.
    hit = check_brackets(_position(95, 110), bar(T0, 100, 111, 94, 105), zero)
    assert hit is not None and hit[1] == "stop_loss" and hit[0].price == 95
    # Gap below the stop: filled at the open, not at the stop.
    gap = check_brackets(_position(95, 110), bar(T0, 90, 92, 88, 91), zero)
    assert gap is not None and gap[1] == "stop_loss" and gap[0].price == 90
    # Take-profit inside the range.
    tp = check_brackets(_position(95, 110), bar(T0, 104, 111, 101, 109), zero)
    assert tp is not None and tp[1] == "take_profit" and tp[0].price == 110
    # Gap above take-profit: filled at the open.
    tp_gap = check_brackets(_position(95, 110), bar(T0, 112, 113, 111, 112), zero)
    assert tp_gap is not None and tp_gap[0].price == 112
    assert check_brackets(_position(None, None), bar(T0, 100, 200, 1, 100), zero) is None


def test_orders_never_fill_on_the_bar_that_created_them() -> None:
    core = make_core()
    core.prices["AAA"] = 100.0
    o = core.new_order(
        symbol="AAA", strategy="manual", source=OrderSource.MANUAL, side=Side.BUY, order_type=OrderType.MARKET,
        quantity=5, created_ts=T0, client_order_id="abc12345", reason="test",
    )
    core.submit_order(o)
    core.begin_step(T0)
    core.process_bar("AAA", bar(T0, 100, 101, 99, 100.5))
    assert o.status is OrderStatus.PENDING
    core.begin_step(T0 + HOUR)
    core.process_bar("AAA", bar(T0 + HOUR, 102, 103, 101, 102.5))
    assert o.status is OrderStatus.FILLED
    assert o.fill_price == pytest.approx(102)
    assert o.filled_ts == T0 + HOUR
