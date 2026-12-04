"""Pre-trade risk controls for simulated orders.

Every rejection carries a machine-readable ``rule`` and a human-readable explanation,
both of which are persisted with the rejected order and written to the system log.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from app.engine.costs import CostModel
from app.engine.models import EPSILON, Order, OrderType, Side, is_multiple_of_step
from app.engine.portfolio import Portfolio
from app.settings_schema import RiskSettings

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

RULE_DESCRIPTIONS: dict[str, str] = {
    "invalid_order": "Order parameters are invalid",
    "emergency_stop": "Emergency stop is active",
    "market_data": "No valid or fresh market data",
    "trading_session": "Outside configured trading session",
    "transaction_limit": "Transaction limit (count/size)",
    "short_selling": "Short selling not supported",
    "daily_loss": "Maximum daily loss reached",
    "max_drawdown": "Maximum portfolio drawdown reached",
    "max_positions": "Maximum simultaneous positions",
    "position_size": "Maximum position size",
    "buying_power": "Insufficient buying power (no leverage)",
}


@dataclass(frozen=True, slots=True)
class RiskDecision:
    approved: bool
    rule: str | None = None
    reason: str | None = None

    @classmethod
    def approve(cls) -> RiskDecision:
        return cls(True)

    @classmethod
    def reject(cls, rule: str, reason: str) -> RiskDecision:
        return cls(False, rule, reason)


@dataclass(slots=True)
class RiskContext:
    portfolio: Portfolio
    pending: list[Order]
    prices: dict[str, float]
    ts: int
    day_order_count: int
    daily_halt: bool
    halted: bool
    halt_reason: str | None
    stale_symbols: frozenset[str]
    risk_peak_equity: float
    qty_step: float
    costs: CostModel


def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


class RiskManager:
    def __init__(self, settings: RiskSettings) -> None:
        self.settings = settings
        self._tz = ZoneInfo(settings.session_timezone)

    # ------------------------------------------------------------------ calendar helpers
    def day_key(self, ts: int) -> str:
        return datetime.fromtimestamp(ts, self._tz).date().isoformat()

    def in_session(self, ts: int) -> bool:
        s = self.settings
        if not s.session_enabled:
            return True
        moment = datetime.fromtimestamp(ts, self._tz)
        if moment.weekday() not in s.session_days:
            return False
        minute = moment.hour * 60 + moment.minute
        start, end = _minutes(s.session_start), _minutes(s.session_end)
        if start <= end:
            return start <= minute < end
        return minute >= start or minute < end  # overnight session

    def session_description(self) -> str:
        s = self.settings
        days = ",".join(DAY_NAMES[d] for d in s.session_days)
        return f"{days} {s.session_start}-{s.session_end} {s.session_timezone}"

    # ------------------------------------------------------------------ order checks
    def check_order(self, order: Order, ctx: RiskContext) -> RiskDecision:
        s = self.settings
        qty = order.quantity
        if not math.isfinite(qty) or qty <= 0:
            return RiskDecision.reject("invalid_order", "Quantity must be a positive number.")
        if not is_multiple_of_step(qty, ctx.qty_step):
            return RiskDecision.reject(
                "invalid_order", f"Quantity {qty:g} is not a multiple of the instrument lot size {ctx.qty_step:g}."
            )
        if order.order_type is OrderType.LIMIT and not (order.limit_price and order.limit_price > 0):
            return RiskDecision.reject("invalid_order", "Limit orders require a positive limit price.")
        if order.order_type is OrderType.STOP and not (order.stop_price and order.stop_price > 0):
            return RiskDecision.reject("invalid_order", "Stop orders require a positive stop price.")

        price = ctx.prices.get(order.symbol)
        if price is None or not math.isfinite(price) or price <= 0:
            return RiskDecision.reject("market_data", f"No valid market price is available for {order.symbol}.")

        # Sells can only close (part of) an existing long position, so they always reduce risk.
        # The halts and limits below gate new entries only: blocking an exit would trap a
        # position (and a rejected crossover exit signal does not come back).
        if order.side is Side.SELL:
            return self._check_sell(order, ctx)

        if ctx.halted:
            return RiskDecision.reject(
                "emergency_stop",
                f"Emergency stop is active ({ctx.halt_reason or 'manual'}). New entries are blocked until it is cleared.",
            )
        if order.symbol in ctx.stale_symbols:
            return RiskDecision.reject(
                "market_data",
                f"Market data for {order.symbol} is stale (recent bars missing or invalid); "
                "orders are blocked until fresh data arrives.",
            )
        if not self.in_session(ctx.ts):
            return RiskDecision.reject(
                "trading_session", f"Order time is outside the configured trading session ({self.session_description()})."
            )
        if s.max_orders_per_day and ctx.day_order_count >= s.max_orders_per_day:
            return RiskDecision.reject(
                "transaction_limit", f"Daily order limit reached ({ctx.day_order_count}/{s.max_orders_per_day} orders)."
            )
        return self._check_buy(order, ctx, price)

    def _check_sell(self, order: Order, ctx: RiskContext) -> RiskDecision:
        position = ctx.portfolio.get(order.symbol, order.strategy)
        held = position.quantity if position else 0.0
        reserved = sum(
            o.quantity
            for o in ctx.pending
            if o.side is Side.SELL and o.symbol == order.symbol and o.strategy == order.strategy
        )
        available = max(0.0, held - reserved)
        if order.quantity > available + EPSILON:
            return RiskDecision.reject(
                "short_selling",
                f"Sell quantity {order.quantity:g} exceeds the available long position "
                f"({available:g} {order.symbol} for '{order.strategy}'). Short selling is not supported.",
            )
        return RiskDecision.approve()

    def _reference_price(self, order: Order, market_price: float, costs: CostModel) -> float:
        if order.order_type is OrderType.LIMIT and order.limit_price:
            return order.limit_price
        base = max(order.stop_price or 0.0, market_price) if order.order_type is OrderType.STOP else market_price
        return costs.aggressive_price(Side.BUY, base)[0]

    def _check_buy(self, order: Order, ctx: RiskContext, price: float) -> RiskDecision:
        s = self.settings
        portfolio = ctx.portfolio
        if ctx.daily_halt:
            return RiskDecision.reject(
                "daily_loss",
                f"Maximum daily loss of {s.max_daily_loss_pct:g}% reached; new entries are blocked until the next session day.",
            )
        equity = portfolio.equity
        if s.max_drawdown_pct > 0 and ctx.risk_peak_equity > 0:
            drawdown = (ctx.risk_peak_equity - equity) / ctx.risk_peak_equity * 100
            if drawdown >= s.max_drawdown_pct:
                return RiskDecision.reject(
                    "max_drawdown",
                    f"Portfolio drawdown {drawdown:.2f}% is at or beyond the {s.max_drawdown_pct:g}% limit; new entries are blocked.",
                )

        ref_price = self._reference_price(order, price, ctx.costs)
        notional = order.quantity * ref_price
        commission = ctx.costs.commission(notional)
        if s.min_order_value and notional < s.min_order_value:
            return RiskDecision.reject(
                "transaction_limit", f"Order value ${notional:,.2f} is below the minimum of ${s.min_order_value:,.2f}."
            )
        if s.max_order_value and notional > s.max_order_value:
            return RiskDecision.reject(
                "transaction_limit", f"Order value ${notional:,.2f} exceeds the maximum of ${s.max_order_value:,.2f}."
            )

        key_position = portfolio.get(order.symbol, order.strategy)
        key_pending = [
            o for o in ctx.pending if o.side is Side.BUY and o.symbol == order.symbol and o.strategy == order.strategy
        ]
        if key_position is None and not key_pending:
            open_keys = {(p.symbol, p.strategy) for p in portfolio.all_positions()}
            open_keys |= {(o.symbol, o.strategy) for o in ctx.pending if o.side is Side.BUY}
            if len(open_keys) >= s.max_open_positions:
                return RiskDecision.reject(
                    "max_positions",
                    f"Maximum simultaneous positions reached ({len(open_keys)}/{s.max_open_positions}, including pending entries).",
                )

        existing_value = key_position.quantity * price if key_position else 0.0
        pending_value = sum(o.quantity * self._reference_price(o, price, ctx.costs) for o in key_pending)
        projected = existing_value + pending_value + notional
        size_limit = equity * s.max_position_pct / 100
        if projected > size_limit + 1e-6:
            return RiskDecision.reject(
                "position_size",
                f"Projected position value ${projected:,.2f} would exceed the maximum position size of "
                f"{s.max_position_pct:g}% of equity (${size_limit:,.2f}).",
            )
        if s.max_position_value and projected > s.max_position_value + 1e-6:
            return RiskDecision.reject(
                "position_size",
                f"Projected position value ${projected:,.2f} would exceed the absolute limit of ${s.max_position_value:,.2f}.",
            )

        leverage = s.effective_leverage
        reserved = 0.0
        for o in ctx.pending:
            if o.side is Side.BUY:
                o_price = ctx.prices.get(o.symbol, price)
                o_notional = o.quantity * self._reference_price(o, o_price, ctx.costs)
                reserved += o_notional + ctx.costs.commission(o_notional)
        buying_power = equity * leverage - portfolio.gross_exposure - reserved
        required = notional + commission
        if required > buying_power + 1e-6:
            note = "leverage is disabled" if leverage == 1.0 else f"maximum leverage {leverage:g}x"
            return RiskDecision.reject(
                "buying_power",
                f"Insufficient virtual buying power: the order requires ${required:,.2f} but ${max(buying_power, 0):,.2f} "
                f"is available ({note}; pending buy orders reserve ${reserved:,.2f}).",
            )
        return RiskDecision.approve()
