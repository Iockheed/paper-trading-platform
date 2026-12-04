"""Portfolio accounting: cash, average cost, realized/unrealized P&L and trade records."""

from __future__ import annotations

import numpy as np
import pytest

from app.engine.execution import Execution
from app.engine.models import Order, OrderSource, OrderType, Side
from app.engine.portfolio import Portfolio
from tests.conftest import T0


def _order(side: Side, qty: float, sl: float | None = None, tp: float | None = None) -> Order:
    return Order(
        id=f"{side}-{qty}", client_order_id="x", symbol="AAA", strategy="s", source=OrderSource.MANUAL, side=side,
        order_type=OrderType.MARKET, quantity=qty, created_ts=T0, created_at="", stop_loss_pct=sl, take_profit_pct=tp,
    )


def _exec(price: float) -> Execution:
    return Execution(price=price, base_price=price, spread_per_unit=0.0, slippage_per_unit=0.0, trigger="test")


def _fill(p: Portfolio, side: Side, qty: float, price: float, commission: float = 0.0, ts: int = T0, sl=None, tp=None):
    return p.apply_fill(
        order=_order(side, qty, sl, tp), quantity=qty, execution=_exec(price), commission=commission, ts=ts,
        fill_id="f", trade_id="t", created_at="", reason="test",
    )


def test_round_trip_accounting() -> None:
    p = Portfolio(10_000)
    _fill(p, Side.BUY, 10, 100, commission=1.0)
    _fill(p, Side.BUY, 10, 110, commission=1.0)
    pos = p.get("AAA", "s")
    assert pos is not None and pos.quantity == 20 and pos.avg_price == pytest.approx(105)
    assert p.cash == pytest.approx(10_000 - 1000 - 1100 - 2)

    fill, trade = _fill(p, Side.SELL, 5, 120, commission=0.5)
    assert trade is None and fill.realized_pnl == pytest.approx(75)
    assert p.get("AAA", "s").quantity == 15  # type: ignore[union-attr]

    fill, trade = _fill(p, Side.SELL, 15, 100, commission=1.5, ts=T0 + 7200)
    assert fill.realized_pnl == pytest.approx(-75)
    assert trade is not None
    assert trade.gross_pnl == pytest.approx(0.0)
    assert trade.commission == pytest.approx(4.0)
    assert trade.net_pnl == pytest.approx(-4.0)
    assert trade.entry_price == pytest.approx(105)
    assert trade.exit_price == pytest.approx((5 * 120 + 15 * 100) / 20)
    assert trade.return_pct == pytest.approx(-4.0 / 2100 * 100)
    assert p.get("AAA", "s") is None
    assert p.cash == pytest.approx(10_000 - 4.0)
    assert p.realized_pnl == pytest.approx(-4.0)
    assert p.equity == pytest.approx(9_996.0)


def test_equity_identity_holds_under_random_fills() -> None:
    rng = np.random.default_rng(3)
    p = Portfolio(50_000)
    for _ in range(300):
        price = float(rng.uniform(50, 150))
        pos = p.get("AAA", "s")
        if pos is None or rng.random() < 0.55:
            _fill(p, Side.BUY, float(rng.integers(1, 20)), price, commission=float(rng.uniform(0, 2)))
        else:
            _fill(p, Side.SELL, float(min(pos.quantity, rng.integers(1, 20))), price, commission=float(rng.uniform(0, 2)))
        p.mark("AAA", float(rng.uniform(50, 150)))
        assert p.equity == pytest.approx(p.initial_balance + p.realized_pnl + p.unrealized_pnl, abs=1e-6)
        assert p.equity == pytest.approx(p.cash + p.positions_value, abs=1e-9)


def test_brackets_are_set_from_average_price() -> None:
    p = Portfolio(10_000)
    _fill(p, Side.BUY, 10, 100, sl=5, tp=10)
    pos = p.get("AAA", "s")
    assert pos is not None
    assert pos.stop_loss == pytest.approx(95)
    assert pos.take_profit == pytest.approx(110)
    _fill(p, Side.BUY, 10, 120, sl=0, tp=None)  # 0 disables, None keeps
    assert pos.stop_loss is None
    assert pos.take_profit == pytest.approx(110)


def test_sell_without_position_raises() -> None:
    with pytest.raises(ValueError):
        _fill(Portfolio(1000), Side.SELL, 1, 10)
