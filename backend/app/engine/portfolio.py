"""Virtual portfolio accounting (average-cost method, long positions).

Accounting identity maintained at all times::

    equity = cash + sum(position market values)
           = initial_balance + realized_pnl + unrealized_pnl

where ``realized_pnl`` is net of *all* commissions paid (including entry commissions of
positions that are still open) and ``unrealized_pnl`` is ``qty * (last - avg_price)``.
Spread and slippage are embedded in fill prices, so they flow into both P&L figures.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.engine.execution import Execution
from app.engine.models import EPSILON, Fill, Order, Position, Side, Trade


class Portfolio:
    def __init__(
        self,
        initial_balance: float,
        *,
        cash: float | None = None,
        realized_pnl: float = 0.0,
        total_commission: float = 0.0,
        positions: Iterable[Position] = (),
    ) -> None:
        self.initial_balance = float(initial_balance)
        self.cash = float(initial_balance if cash is None else cash)
        self.realized_pnl = float(realized_pnl)
        self.total_commission = float(total_commission)
        self._positions: dict[tuple[str, str], Position] = {(p.symbol, p.strategy): p for p in positions}

    # ------------------------------------------------------------------ queries
    def get(self, symbol: str, strategy: str) -> Position | None:
        return self._positions.get((symbol, strategy))

    def all_positions(self) -> list[Position]:
        return list(self._positions.values())

    def positions_for_symbol(self, symbol: str) -> list[Position]:
        return [p for p in self._positions.values() if p.symbol == symbol]

    @property
    def positions_value(self) -> float:
        return sum(p.market_value for p in self._positions.values())

    @property
    def gross_exposure(self) -> float:
        return sum(abs(p.market_value) for p in self._positions.values())

    @property
    def unrealized_pnl(self) -> float:
        return sum(p.unrealized_pnl for p in self._positions.values())

    @property
    def equity(self) -> float:
        return self.cash + self.positions_value

    # ------------------------------------------------------------------ mutations
    def mark(self, symbol: str, price: float) -> None:
        for position in self._positions.values():
            if position.symbol == symbol:
                position.last_price = price

    def apply_fill(
        self,
        *,
        order: Order,
        quantity: float,
        execution: Execution,
        commission: float,
        ts: int,
        fill_id: str,
        trade_id: str,
        created_at: str,
        reason: str,
        exit_reason: str | None = None,
    ) -> tuple[Fill, Trade | None]:
        """Apply an execution to cash and positions. Returns the fill and a closed trade, if any.

        ``reason`` describes the fill; ``exit_reason`` (default: ``reason``) is the short
        category recorded on a trade that this fill closes.
        """
        price = execution.price
        key = (order.symbol, order.strategy)
        trade: Trade | None = None
        realized = 0.0

        if order.side is Side.BUY:
            notional = quantity * price
            self.cash -= notional + commission
            position = self._positions.get(key)
            if position is None:
                position = Position(
                    symbol=order.symbol,
                    strategy=order.strategy,
                    quantity=0.0,
                    avg_price=price,
                    opened_ts=ts,
                    last_price=price,
                )
                self._positions[key] = position
            new_qty = position.quantity + quantity
            position.avg_price = (position.quantity * position.avg_price + notional) / new_qty
            position.quantity = round(new_qty, 10)
            position.entry_qty += quantity
            position.entry_value += notional
            position.trade_commission += commission
            if order.stop_loss_pct is not None:
                position.stop_loss = position.avg_price * (1 - order.stop_loss_pct / 100) if order.stop_loss_pct > 0 else None
            if order.take_profit_pct is not None:
                position.take_profit = (
                    position.avg_price * (1 + order.take_profit_pct / 100) if order.take_profit_pct > 0 else None
                )
            position_after = position.quantity
        else:
            position = self._positions.get(key)
            if position is None:
                raise ValueError(f"No open position for {order.symbol}/{order.strategy} to sell.")
            quantity = min(quantity, position.quantity)
            notional = quantity * price
            realized = (price - position.avg_price) * quantity
            self.cash += notional - commission
            position.quantity = round(position.quantity - quantity, 10)
            position.trade_realized += realized
            position.trade_commission += commission
            position.exit_qty += quantity
            position.exit_value += notional
            position_after = position.quantity
            if position.quantity <= EPSILON:
                position_after = 0.0
                net = position.trade_realized - position.trade_commission
                trade = Trade(
                    id=trade_id,
                    symbol=position.symbol,
                    strategy=position.strategy,
                    quantity=position.entry_qty,
                    entry_price=position.entry_value / position.entry_qty if position.entry_qty else price,
                    exit_price=position.exit_value / position.exit_qty if position.exit_qty else price,
                    entry_ts=position.opened_ts,
                    exit_ts=ts,
                    gross_pnl=position.trade_realized,
                    commission=position.trade_commission,
                    net_pnl=net,
                    return_pct=(net / position.entry_value * 100) if position.entry_value else 0.0,
                    exit_reason=exit_reason or reason,
                )
                del self._positions[key]

        self.realized_pnl += realized - commission
        self.total_commission += commission
        fill = Fill(
            id=fill_id,
            order_id=order.id,
            symbol=order.symbol,
            strategy=order.strategy,
            side=order.side,
            quantity=quantity,
            price=price,
            notional=quantity * price,
            commission=commission,
            spread_cost=execution.spread_per_unit * quantity,
            slippage_cost=execution.slippage_per_unit * quantity,
            realized_pnl=realized,
            cash_after=self.cash,
            position_after=position_after,
            ts=ts,
            created_at=created_at,
            reason=reason,
        )
        return fill, trade
