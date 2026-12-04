"""Bar-by-bar trading core shared by the live simulator and the backtester.

Per bar, for one instrument, the core:

1. fills eligible pending orders (created on an earlier bar) at this bar's prices,
2. evaluates stop-loss / take-profit brackets of open positions,
3. marks positions to the bar close,
4. turns strategy signals (computed on this *closed* bar) into new orders that can only
   fill on a later bar.

All state changes are recorded in ``StepEvents`` so callers can persist them atomically.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.core.timeutil import ts_to_iso, utcnow_iso
from app.engine.costs import CostModel
from app.engine.execution import Execution, check_brackets, match_order
from app.engine.models import (
    EPSILON,
    Bar,
    EquityPoint,
    Fill,
    Order,
    OrderSource,
    OrderStatus,
    OrderType,
    Position,
    Side,
    Signal,
    SignalOutcome,
    Trade,
    floor_to_step,
    new_id,
)
from app.engine.portfolio import Portfolio
from app.engine.risk import RiskContext, RiskManager
from app.strategies.base import Strategy


class DuplicateOrderError(Exception):
    def __init__(self, existing: Order) -> None:
        super().__init__(f"Duplicate client_order_id '{existing.client_order_id}'")
        self.existing = existing


@dataclass(slots=True)
class StrategySlot:
    """A configured strategy instance participating in a simulation."""

    key: str
    name: str
    strategy: Strategy
    symbols: frozenset[str]
    allocation_pct: float
    stop_loss_pct: float | None
    take_profit_pct: float | None

    @property
    def signal_mode(self) -> str:
        return self.strategy.signal_mode


@dataclass(slots=True)
class SignalInput:
    slot: StrategySlot
    action: Side
    explanation: str


@dataclass
class StepEvents:
    orders: dict[str, Order] = field(default_factory=dict)
    fills: list[Fill] = field(default_factory=list)
    trades: list[Trade] = field(default_factory=list)
    signals: list[Signal] = field(default_factory=list)
    notices: list[tuple[str, str, str, dict[str, Any]]] = field(default_factory=list)

    def notice(self, level: str, category: str, message: str, **context: Any) -> None:
        self.notices.append((level, category, message, context))

    @property
    def empty(self) -> bool:
        return not (self.orders or self.fills or self.trades or self.signals or self.notices)


@dataclass
class CoreState:
    cursor_ts: int | None = None
    day_key: str | None = None
    day_start_equity: float | None = None
    day_order_count: int = 0
    daily_halt: bool = False
    halted: bool = False
    halt_reason: str | None = None
    risk_peak_equity: float = 0.0
    peak_equity: float = 0.0


class TradingCore:
    def __init__(
        self,
        *,
        portfolio: Portfolio,
        risk: RiskManager,
        costs: CostModel,
        qty_steps: dict[str, float],
        state: CoreState | None = None,
        pending: Iterable[Order] = (),
        id_factory: Callable[[], str] = new_id,
        now: Callable[[], str] = utcnow_iso,
    ) -> None:
        self.portfolio = portfolio
        self.risk = risk
        self.costs = costs
        self.qty_steps = dict(qty_steps)
        equity = portfolio.equity
        self.state = state or CoreState(peak_equity=equity, risk_peak_equity=equity)
        if self.state.peak_equity <= 0:
            self.state.peak_equity = equity
        if self.state.risk_peak_equity <= 0:
            self.state.risk_peak_equity = equity
        self.pending: dict[str, Order] = {o.id: o for o in pending}
        self.prices: dict[str, float] = {p.symbol: p.last_price for p in portfolio.all_positions()}
        self.stale_symbols: set[str] = set()
        self._client_ids: dict[str, Order] = {o.client_order_id: o for o in self.pending.values()}
        # Level-mode strategies whose entry was rejected wait until the next session day to retry.
        self._level_retry_day: dict[tuple[str, str], str | None] = {}
        self._new_id = id_factory
        self._now = now
        self.events = StepEvents()

    # ------------------------------------------------------------------ helpers
    def qty_step(self, symbol: str) -> float:
        return self.qty_steps.get(symbol, 1.0)

    def drain_events(self) -> StepEvents:
        events, self.events = self.events, StepEvents()
        return events

    def _risk_context(self, ts: int, symbol: str) -> RiskContext:
        s = self.state
        return RiskContext(
            portfolio=self.portfolio,
            pending=list(self.pending.values()),
            prices=self.prices,
            ts=ts,
            day_order_count=s.day_order_count,
            daily_halt=s.daily_halt,
            halted=s.halted,
            halt_reason=s.halt_reason,
            stale_symbols=frozenset(self.stale_symbols),
            risk_peak_equity=s.risk_peak_equity,
            qty_step=self.qty_step(symbol),
            costs=self.costs,
        )

    def new_order(
        self,
        *,
        symbol: str,
        strategy: str,
        source: OrderSource,
        side: Side,
        order_type: OrderType,
        quantity: float,
        created_ts: int,
        client_order_id: str,
        reason: str,
        limit_price: float | None = None,
        stop_price: float | None = None,
        stop_loss_pct: float | None = None,
        take_profit_pct: float | None = None,
        signal_id: str | None = None,
    ) -> Order:
        now = self._now()
        return Order(
            id=self._new_id(),
            client_order_id=client_order_id,
            symbol=symbol,
            strategy=strategy,
            source=source,
            side=side,
            order_type=order_type,
            quantity=quantity,
            created_ts=created_ts,
            created_at=now,
            limit_price=limit_price,
            stop_price=stop_price,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            reason=reason,
            signal_id=signal_id,
            updated_at=now,
        )

    # ------------------------------------------------------------------ order lifecycle
    def submit_order(self, order: Order) -> Order:
        """Run pre-trade risk checks; queue the order or record it as rejected."""
        existing = self._client_ids.get(order.client_order_id)
        if existing is not None:
            raise DuplicateOrderError(existing)
        self._client_ids[order.client_order_id] = order
        decision = self.risk.check_order(order, self._risk_context(order.created_ts, order.symbol))
        if decision.approved:
            self.pending[order.id] = order
            self.state.day_order_count += 1
            self.events.notice(
                "INFO",
                "order",
                f"Order accepted: {order.side.upper()} {order.quantity:g} {order.symbol} {order.order_type} [{order.strategy}]",
                order_id=order.id,
                symbol=order.symbol,
                strategy=order.strategy,
            )
        else:
            self._reject(order, decision.rule or "unknown", decision.reason or "Rejected")
        self.events.orders[order.id] = order
        return order

    def _reject(self, order: Order, rule: str, reason: str) -> None:
        order.status = OrderStatus.REJECTED
        order.reject_rule = rule
        order.reject_reason = reason
        order.updated_at = self._now()
        self.pending.pop(order.id, None)
        self.events.orders[order.id] = order
        self.events.notice(
            "WARNING",
            "risk",
            f"Order rejected [{rule}] {order.side.upper()} {order.quantity:g} {order.symbol} ({order.strategy}): {reason}",
            order_id=order.id,
            rule=rule,
            symbol=order.symbol,
            strategy=order.strategy,
        )

    def cancel_order(self, order_id: str, reason: str) -> Order | None:
        order = self.pending.pop(order_id, None)
        if order is None:
            return None
        order.status = OrderStatus.CANCELLED
        order.reject_reason = reason
        order.updated_at = self._now()
        self.events.orders[order.id] = order
        self.events.notice("INFO", "order", f"Order cancelled ({order.symbol}, {order.strategy}): {reason}", order_id=order.id)
        return order

    def emergency_stop(self, reason: str) -> None:
        self.state.halted = True
        self.state.halt_reason = reason
        for order_id in list(self.pending):
            self.cancel_order(order_id, f"Emergency stop: {reason}")
        self.events.notice("ERROR", "risk", f"EMERGENCY STOP activated: {reason}")

    def clear_emergency(self) -> None:
        self.state.halted = False
        self.state.halt_reason = None
        self.state.risk_peak_equity = self.portfolio.equity
        self.events.notice(
            "WARNING",
            "risk",
            "Emergency stop cleared. Drawdown monitoring re-based to current equity "
            f"(${self.portfolio.equity:,.2f}).",
        )

    # ------------------------------------------------------------------ step lifecycle
    def begin_step(self, ts: int) -> None:
        day = self.risk.day_key(ts)
        if day != self.state.day_key:
            was_halted = self.state.daily_halt
            self.state.day_key = day
            self.state.day_start_equity = self.portfolio.equity
            self.state.day_order_count = 0
            self.state.daily_halt = False
            if was_halted:
                self.events.notice("INFO", "risk", f"New session day {day}: daily loss lock released.")

    def process_bar(self, symbol: str, bar: Bar, signals: Sequence[SignalInput] = ()) -> None:
        self.stale_symbols.discard(symbol)
        if self.risk.in_session(bar.ts):
            due = [o for o in self.pending.values() if o.symbol == symbol and o.created_ts < bar.ts]
            due.sort(key=lambda o: (o.side is not Side.SELL, o.created_ts))  # sells free cash first
            for order in due:
                if order.id in self.pending:
                    self._try_fill(order, bar)
            for position in list(self.portfolio.positions_for_symbol(symbol)):
                hit = check_brackets(position, bar, self.costs)
                if hit is not None:
                    self._bracket_exit(position, bar, *hit)
        self.portfolio.mark(symbol, bar.close)
        self.prices[symbol] = bar.close
        for signal in signals:
            self._handle_signal(signal, symbol, bar)

    def end_step(self, ts: int) -> EquityPoint:
        s = self.state
        s.cursor_ts = ts
        equity = self.portfolio.equity
        s.peak_equity = max(s.peak_equity, equity)
        s.risk_peak_equity = max(s.risk_peak_equity, equity)
        drawdown = (s.peak_equity - equity) / s.peak_equity * 100 if s.peak_equity > 0 else 0.0
        settings = self.risk.settings

        if not s.daily_halt and settings.max_daily_loss_pct > 0 and s.day_start_equity:
            day_loss = (s.day_start_equity - equity) / s.day_start_equity * 100
            if day_loss >= settings.max_daily_loss_pct:
                s.daily_halt = True
                for order in [o for o in self.pending.values() if o.side is Side.BUY]:
                    self.cancel_order(order.id, "Daily loss limit reached")
                self.events.notice(
                    "WARNING",
                    "risk",
                    f"Daily loss limit hit: equity down {day_loss:.2f}% today (limit {settings.max_daily_loss_pct:g}%). "
                    "New entries blocked until the next session day.",
                )

        if not s.halted and settings.max_drawdown_pct > 0 and s.risk_peak_equity > 0:
            risk_dd = (s.risk_peak_equity - equity) / s.risk_peak_equity * 100
            if risk_dd >= settings.max_drawdown_pct:
                self.emergency_stop(
                    f"maximum drawdown limit breached ({risk_dd:.2f}% >= {settings.max_drawdown_pct:g}%) at {ts_to_iso(ts)}"
                )

        return EquityPoint(
            ts=ts,
            equity=equity,
            cash=self.portfolio.cash,
            positions_value=self.portfolio.positions_value,
            realized_pnl=self.portfolio.realized_pnl,
            unrealized_pnl=self.portfolio.unrealized_pnl,
            drawdown_pct=drawdown,
        )

    # ------------------------------------------------------------------ fills
    def _record_fill(
        self, order: Order, quantity: float, execution: Execution, bar: Bar, reason: str, exit_kind: str | None = None
    ) -> None:
        commission = self.costs.commission(quantity * execution.price)
        if exit_kind is None:
            exit_kind = {OrderSource.STRATEGY: "signal", OrderSource.MANUAL: "manual"}.get(order.source, order.source.value)
        fill, trade = self.portfolio.apply_fill(
            order=order,
            quantity=quantity,
            execution=execution,
            commission=commission,
            ts=bar.ts,
            fill_id=self._new_id(),
            trade_id=self._new_id(),
            created_at=self._now(),
            reason=reason,
            exit_reason=exit_kind,
        )
        order.status = OrderStatus.FILLED
        order.filled_ts = bar.ts
        order.fill_price = execution.price
        order.filled_quantity = fill.quantity
        order.commission = fill.commission
        order.updated_at = self._now()
        self.pending.pop(order.id, None)
        self.events.orders[order.id] = order
        self.events.fills.append(fill)
        self.events.notice(
            "INFO",
            "order",
            f"Filled {order.side.upper()} {fill.quantity:g} {order.symbol} @ {execution.price:,.4f} "
            f"({execution.trigger}) [{order.strategy}] - commission ${fill.commission:,.2f}",
            order_id=order.id,
            fill_id=fill.id,
        )
        if trade is not None:
            self.events.trades.append(trade)
            self.events.notice(
                "INFO",
                "order",
                f"Closed trade {trade.symbol} [{trade.strategy}]: net P&L ${trade.net_pnl:,.2f} ({trade.return_pct:+.2f}%), "
                f"exit: {trade.exit_reason}",
                trade_id=trade.id,
            )

    def _try_fill(self, order: Order, bar: Bar) -> None:
        execution = match_order(order, bar, self.costs)
        if execution is None:
            return
        quantity = order.quantity
        reason = order.reason or order.source.value
        if order.side is Side.BUY:
            leverage = self.risk.settings.effective_leverage
            available = self.portfolio.equity * leverage - self.portfolio.gross_exposure
            required = quantity * execution.price + self.costs.commission(quantity * execution.price)
            if required > available + 1e-6:
                rate = execution.price * (1 + self.costs.commission_pct / 100)
                affordable = floor_to_step((available - self.costs.commission_fixed) / rate, self.qty_step(order.symbol))
                if affordable <= 0:
                    self._reject(
                        order,
                        "buying_power",
                        f"Insufficient buying power at fill time: needed ${required:,.2f}, available ${max(available, 0):,.2f} "
                        "(price gapped since the order was placed).",
                    )
                    return
                self.events.notice(
                    "WARNING",
                    "risk",
                    f"Order {order.id[:8]} quantity reduced from {quantity:g} to {affordable:g}: insufficient buying power at fill price.",
                    order_id=order.id,
                )
                quantity = affordable
        else:
            position = self.portfolio.get(order.symbol, order.strategy)
            if position is None or position.quantity <= EPSILON:
                self.cancel_order(order.id, "Position is no longer open")
                return
            quantity = min(quantity, position.quantity)
        self._record_fill(order, quantity, execution, bar, reason)

    def _bracket_exit(self, position: Position, bar: Bar, execution: Execution, kind: str) -> None:
        label = "Stop-loss" if kind == "stop_loss" else "Take-profit"
        level = position.stop_loss if kind == "stop_loss" else position.take_profit
        order = self.new_order(
            symbol=position.symbol,
            strategy=position.strategy,
            source=OrderSource.RISK,
            side=Side.SELL,
            order_type=OrderType.STOP if kind == "stop_loss" else OrderType.LIMIT,
            quantity=position.quantity,
            created_ts=bar.ts,
            client_order_id=f"brk:{position.symbol}:{position.strategy}:{bar.ts}:{kind}",
            reason=f"{label} triggered at {level:,.4f}",
            stop_price=level if kind == "stop_loss" else None,
            limit_price=level if kind == "take_profit" else None,
        )
        self._client_ids[order.client_order_id] = order
        self._record_fill(order, position.quantity, execution, bar, order.reason, exit_kind=kind)
        for pending in [o for o in self.pending.values() if o.symbol == position.symbol and o.strategy == position.strategy]:
            if pending.side is Side.SELL:
                self.cancel_order(pending.id, f"Position closed by {label.lower()}")

    # ------------------------------------------------------------------ signals
    def _handle_signal(self, signal_input: SignalInput, symbol: str, bar: Bar) -> None:
        slot = signal_input.slot
        action = signal_input.action
        position = self.portfolio.get(symbol, slot.key)
        pending_same = [o for o in self.pending.values() if o.symbol == symbol and o.strategy == slot.key]

        if slot.signal_mode == "level":
            # Level-based strategies (e.g. buy-and-hold) express a desired state on every bar;
            # only record a signal when it requires action.
            if action is Side.BUY and (position is not None or pending_same):
                return
            if action is Side.SELL and (position is None or any(o.side is Side.SELL for o in pending_same)):
                return
            blocked_day = self._level_retry_day.get((slot.key, symbol))
            if blocked_day is not None and blocked_day == self.state.day_key:
                return

        signal = Signal(
            id=self._new_id(),
            ts=bar.ts,
            symbol=symbol,
            strategy=slot.key,
            action=action,
            price=bar.close,
            explanation=signal_input.explanation,
            outcome=SignalOutcome.IGNORED,
            outcome_detail=None,
            order_id=None,
            created_at=self._now(),
        )
        step = self.qty_step(symbol)

        if action is Side.BUY:
            if position is not None:
                signal.outcome_detail = "Already holding a position for this strategy (no pyramiding)."
            elif pending_same:
                signal.outcome_detail = "An order for this strategy and instrument is already pending."
            else:
                est_price = self.costs.aggressive_price(Side.BUY, bar.close)[0]
                allocation = slot.allocation_pct
                sizing_note = ""
                max_pct = self.risk.settings.max_position_pct
                if allocation > max_pct:
                    sizing_note = f" [allocation {allocation:g}% capped to max position size {max_pct:g}%]"
                    allocation = max_pct
                quantity = floor_to_step(self.portfolio.equity * allocation / 100 / est_price, step)
                order = self.new_order(
                    symbol=symbol,
                    strategy=slot.key,
                    source=OrderSource.STRATEGY,
                    side=Side.BUY,
                    order_type=OrderType.MARKET,
                    quantity=quantity if quantity > 0 else step,
                    created_ts=bar.ts,
                    client_order_id=f"sig:{slot.key}:{symbol}:{bar.ts}:buy",
                    reason=f"{slot.name}: {signal_input.explanation}{sizing_note}",
                    stop_loss_pct=slot.stop_loss_pct,
                    take_profit_pct=slot.take_profit_pct,
                    signal_id=signal.id,
                )
                if quantity <= 0:
                    self._client_ids[order.client_order_id] = order
                    self._reject(
                        order,
                        "invalid_order",
                        f"Position size rounds to zero: {slot.allocation_pct:g}% of equity buys less than one lot "
                        f"({step:g}) at ~{est_price:,.4f}.",
                    )
                else:
                    self.submit_order(order)
                self._link_signal(signal, order)
                if slot.signal_mode == "level":
                    rejected = order.status is OrderStatus.REJECTED
                    self._level_retry_day[(slot.key, symbol)] = self.state.day_key if rejected else None
        else:
            buys_pending = [o for o in pending_same if o.side is Side.BUY]
            for order in buys_pending:
                self.cancel_order(order.id, "Exit signal received before the entry order filled")
            if position is None:
                signal.outcome_detail = (
                    "Pending entry cancelled; no open position." if buys_pending else "No open position for this strategy."
                )
            elif any(o.side is Side.SELL for o in pending_same):
                signal.outcome_detail = "An exit order is already pending."
            else:
                order = self.new_order(
                    symbol=symbol,
                    strategy=slot.key,
                    source=OrderSource.STRATEGY,
                    side=Side.SELL,
                    order_type=OrderType.MARKET,
                    quantity=position.quantity,
                    created_ts=bar.ts,
                    client_order_id=f"sig:{slot.key}:{symbol}:{bar.ts}:sell",
                    reason=f"{slot.name}: {signal_input.explanation}",
                    signal_id=signal.id,
                )
                self.submit_order(order)
                self._link_signal(signal, order)

        self.events.signals.append(signal)
        self.events.notice(
            "INFO",
            "signal",
            f"{slot.name} {action.upper()} {symbol} @ {bar.close:,.4f} -> {signal.outcome.value}: {signal_input.explanation}"
            + (f" ({signal.outcome_detail})" if signal.outcome is not SignalOutcome.ORDER_CREATED and signal.outcome_detail else ""),
            signal_id=signal.id,
            strategy=slot.key,
            symbol=symbol,
            bar_time=ts_to_iso(bar.ts),
        )

    @staticmethod
    def _link_signal(signal: Signal, order: Order) -> None:
        signal.order_id = order.id
        if order.status is OrderStatus.REJECTED:
            signal.outcome = SignalOutcome.REJECTED
            signal.outcome_detail = f"[{order.reject_rule}] {order.reject_reason}"
        else:
            signal.outcome = SignalOutcome.ORDER_CREATED
            signal.outcome_detail = "Market order queued for the next bar open."
