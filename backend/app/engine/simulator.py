"""Live paper-trading simulator.

Replays historical bars along a merged multi-instrument timeline at a configurable speed
(seconds per bar). Each timeline step is processed by ``TradingCore`` and persisted in a
single SQLite transaction together with the advanced cursor, so:

* a crash or restart never leaves partially applied state,
* no bar is processed twice (no duplicate signals, orders or fills),
* the virtual portfolio is recovered exactly on restart.

Strategies only ever see bars that the feed actually delivered up to the current bar.
"""

from __future__ import annotations

import asyncio
import threading
import time
from enum import StrEnum
from typing import Any

import numpy as np
import pandas as pd

from app.core.events import EventBus
from app.core.logging import get_logger
from app.core.timeutil import date_to_ts, ts_to_iso
from app.db.repositories import AccountRow, Repository, SimStateRow
from app.engine.core import CoreState, DuplicateOrderError, SignalInput, StepEvents, StrategySlot, TradingCore
from app.engine.costs import CostModel
from app.engine.models import MANUAL_STRATEGY, EquityPoint, Order, OrderSource, OrderType, Side
from app.engine.portfolio import Portfolio
from app.engine.risk import RiskManager
from app.market_data.feed import Delivery, FaultSettings, ReplayFeed
from app.market_data.store import MarketDataStore
from app.services.settings_service import SettingsService
from app.strategies.registry import STRATEGIES

DEFAULT_WARMUP_DAYS = 60


class SimStatus(StrEnum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    HALTED = "halted"
    COMPLETED = "completed"


class SimulationError(Exception):
    """A user-facing error about the simulation state (mapped to HTTP 409)."""


class NotFoundError(Exception):
    """Requested simulation object does not exist (mapped to HTTP 404)."""


class LiveSimulator:
    def __init__(
        self,
        *,
        repo: Repository,
        store: MarketDataStore,
        settings: SettingsService,
        bus: EventBus,
    ) -> None:
        self.repo = repo
        self.store = store
        self.settings = settings
        self.bus = bus
        self.log = get_logger("simulation")
        self._lock = threading.RLock()
        self._task: asyncio.Task[None] | None = None
        self.status = SimStatus.IDLE
        self.steps_processed = 0
        self.symbols: list[str] = []
        self.slots: list[StrategySlot] = []
        self._timeline = np.array([], dtype=np.int64)
        self._next_index = 0
        self._masks: dict[str, np.ndarray] = {}
        self._strategy_errors: set[str] = set()
        self.start_ts = 0
        self.last_step_seconds = 0.0
        self.load()

    # ================================================================== construction
    def _enabled_symbols(self) -> list[str]:
        return [i.symbol for i in self.repo.list_instruments() if i.enabled and self.store.has(i.symbol)]

    def _default_start_ts(self) -> int:
        configured = self.settings.simulation().start_date
        if configured is not None:
            return date_to_ts(configured)
        if not self.symbols:
            return 0
        first = min(self.store.range(s)[0] for s in self.symbols)
        return (first // 86_400 + DEFAULT_WARMUP_DAYS) * 86_400

    def load(self) -> None:
        """(Re)build all in-memory state from the database."""
        with self._lock:
            sim_settings = self.settings.simulation()
            account = self.repo.load_account()
            if account is None:
                balance = sim_settings.initial_balance
                account = AccountRow(balance, balance, 0.0, 0.0, balance)
                self.repo.save_account(account)
            positions = self.repo.load_positions()
            pending = self.repo.load_pending_orders()
            stored = self.repo.load_sim_state()

            portfolio = Portfolio(
                account.initial_balance,
                cash=account.cash,
                realized_pnl=account.realized_pnl,
                total_commission=account.total_commission,
                positions=positions,
            )
            self.symbols = self._enabled_symbols()
            extra = {p.symbol for p in positions} | {o.symbol for o in pending}
            for symbol in sorted(extra):
                if symbol not in self.symbols and self.store.has(symbol):
                    self.symbols.append(symbol)

            state = CoreState(peak_equity=account.peak_equity, risk_peak_equity=account.peak_equity)
            if stored is not None:
                state = CoreState(
                    cursor_ts=stored.cursor_ts,
                    day_key=stored.day_key,
                    day_start_equity=stored.day_start_equity,
                    day_order_count=stored.day_order_count,
                    daily_halt=stored.daily_halt,
                    halted=stored.halted,
                    halt_reason=stored.halt_reason,
                    risk_peak_equity=stored.risk_peak_equity or account.peak_equity,
                    peak_equity=account.peak_equity,
                )
            self.core = TradingCore(
                portfolio=portfolio,
                risk=RiskManager(self.settings.risk()),
                costs=CostModel.from_settings(self.settings.costs()),
                qty_steps={i.symbol: i.qty_step for i in self.store.all_info()},
                state=state,
                pending=pending,
            )
            self.start_ts = stored.start_ts if (stored and stored.start_ts) else self._default_start_ts()
            self.steps_processed = stored.steps_processed if stored else 0
            status = SimStatus(stored.status) if stored else SimStatus.IDLE
            if status is SimStatus.RUNNING or (status is SimStatus.IDLE and state.cursor_ts is not None):
                status = SimStatus.PAUSED
            if state.halted:
                status = SimStatus.HALTED
            self.status = status
            self._build_feed()
            self._build_timeline()
            self._init_prices()
            self.reload_strategies()
            if stored is None:
                self._save_account_and_state()

    def _build_feed(self) -> None:
        s = self.settings.simulation()
        faults = FaultSettings(
            missing_pct=s.fault_missing_pct,
            delayed_pct=s.fault_delayed_pct,
            invalid_pct=s.fault_invalid_pct,
            seed=s.fault_seed,
            stale_after=s.stale_after_bars,
        )
        self.feed = ReplayFeed(self.store, self.symbols, faults)
        self._masks = {}
        if faults.active:
            for symbol in self.symbols:
                self._masks[symbol] = self.feed.received_mask(symbol, self.start_ts, self.store.range(symbol)[1])

    def _build_timeline(self) -> None:
        parts = [self.store.timestamps(s) for s in self.symbols]
        parts = [p[p >= self.start_ts] for p in parts]
        self._timeline = np.unique(np.concatenate(parts)) if parts else np.array([], dtype=np.int64)
        cursor = self.core.state.cursor_ts
        self._next_index = int(np.searchsorted(self._timeline, cursor, side="right")) if cursor is not None else 0
        if self._timeline.size and self._next_index >= self._timeline.size and self.status is not SimStatus.HALTED:
            self.status = SimStatus.COMPLETED

    def _reference_ts(self) -> int:
        cursor = self.core.state.cursor_ts
        return cursor if cursor is not None else self.start_ts - 1

    def _init_prices(self) -> None:
        ref = self._reference_ts()
        positions = {p.symbol: p.last_price for p in self.core.portfolio.all_positions()}
        for symbol in self.symbols:
            if symbol in positions:
                self.core.prices[symbol] = positions[symbol]
                continue
            price = self.store.last_close_until(symbol, ref)
            if price is not None:
                self.core.prices[symbol] = price

    def reload_strategies(self) -> None:
        with self._lock:
            configs = self.repo.list_strategy_configs()
            risk = self.settings.risk()
            slots: list[StrategySlot] = []
            for key, cls in STRATEGIES.items():
                cfg = configs.get(key)
                if not cfg or not cfg["enabled"]:
                    continue
                try:
                    strategy = cls(cfg["params"])
                except ValueError as exc:
                    self.log.error(f"Strategy '{key}' has invalid parameters and was skipped: {exc}")
                    continue
                stop_loss = cfg.get("stop_loss_pct")
                if stop_loss is None:
                    stop_loss = cls.default_stop_loss_pct if cls.default_stop_loss_pct is not None else risk.default_stop_loss_pct
                take_profit = cfg.get("take_profit_pct")
                if take_profit is None:
                    take_profit = (
                        cls.default_take_profit_pct if cls.default_take_profit_pct is not None else risk.default_take_profit_pct
                    )
                slots.append(
                    StrategySlot(
                        key=key,
                        name=cls.name,
                        strategy=strategy,
                        symbols=frozenset(s for s in cfg["symbols"] if s in self.symbols),
                        allocation_pct=float(cfg["allocation_pct"]),
                        stop_loss_pct=float(stop_loss),
                        take_profit_pct=float(take_profit),
                    )
                )
            self.slots = slots
            self._strategy_errors.clear()

    def apply_settings(self) -> None:
        """Apply changed cost/risk/simulation settings from the next bar onwards."""
        with self._lock:
            self.core.risk = RiskManager(self.settings.risk())
            self.core.costs = CostModel.from_settings(self.settings.costs())
            if self.core.state.cursor_ts is None and self.status is SimStatus.IDLE:
                self.start_ts = self._default_start_ts()
                self._build_timeline()
                self._init_prices()
                self._save_account_and_state()
            self._build_feed()
            self.reload_strategies()

    def reload_instruments(self) -> None:
        with self._lock:
            if self.status is SimStatus.RUNNING:
                raise SimulationError("Pause the simulation before changing instruments.")
            self.load()

    # ================================================================== persistence
    def _save_account_and_state(self) -> None:
        p = self.core.portfolio
        s = self.core.state
        self.repo.save_account(AccountRow(p.initial_balance, p.cash, p.realized_pnl, p.total_commission, s.peak_equity))
        self.repo.save_sim_state(
            SimStateRow(
                status=self.status.value,
                cursor_ts=s.cursor_ts,
                start_ts=self.start_ts,
                day_key=s.day_key,
                day_start_equity=s.day_start_equity,
                day_order_count=s.day_order_count,
                daily_halt=s.daily_halt,
                halted=s.halted,
                halt_reason=s.halt_reason,
                risk_peak_equity=s.risk_peak_equity,
                steps_processed=self.steps_processed,
            )
        )

    def _persist(self, events: StepEvents, point: EquityPoint | None) -> None:
        with self.repo.db.transaction():
            self.repo.upsert_orders(events.orders.values())
            self.repo.insert_fills(events.fills)
            self.repo.insert_trades(events.trades)
            self.repo.insert_signals(events.signals)
            self.repo.replace_positions(self.core.portfolio.all_positions())
            self._save_account_and_state()
            if point is not None:
                self.repo.insert_equity(point)

    def _emit(self, events: StepEvents, delivery: Delivery | None = None) -> None:
        for level, category, message, context in events.notices:
            get_logger(category).log(level, message, **context)
        if delivery is not None:
            md = get_logger("market_data")
            for level, symbol, message in delivery.issues:
                md.log(level, message, symbol=symbol)

    # ================================================================== stepping
    def _history(self, symbol: str, upto_ts: int) -> pd.DataFrame:
        frame = self.store.frame(symbol)
        n = self.store.bar_count_until(symbol, upto_ts)
        mask = self._masks.get(symbol)
        if mask is None:
            return frame.iloc[:n]
        return frame.iloc[np.flatnonzero(mask[:n])].reset_index(drop=True)

    def _signals_for(self, symbol: str, bar_ts: int) -> list[SignalInput]:
        signals: list[SignalInput] = []
        for slot in self.slots:
            if symbol not in slot.symbols:
                continue
            if slot.signal_mode == "level":
                holding = self.core.portfolio.get(symbol, slot.key) is not None
                pending = any(o.symbol == symbol and o.strategy == slot.key for o in self.core.pending.values())
                if holding or pending:
                    continue
            history = self._history(symbol, bar_ts)
            if len(history) < 2:
                continue
            try:
                ind = slot.strategy.compute(history)
                i = len(history) - 1
                value = int(ind["signal"].iat[i])
                if value == 0:
                    continue
                action = Side.BUY if value > 0 else Side.SELL
                signals.append(SignalInput(slot, action, slot.strategy.explain(ind, i, history)))
            except Exception as exc:  # a faulty strategy must not crash the simulator
                if slot.key not in self._strategy_errors:
                    self._strategy_errors.add(slot.key)
                    self.log.exception(f"Strategy '{slot.key}' failed on {symbol}; it is skipped for this bar.", error=str(exc))
        return signals

    def step_sync(self) -> dict[str, Any] | None:
        """Process the next timeline step. Thread-safe; runs in a worker thread when looping."""
        started = time.perf_counter()
        with self._lock:
            if self.status in (SimStatus.HALTED, SimStatus.COMPLETED):
                return None
            if self._next_index >= self._timeline.size:
                self.status = SimStatus.COMPLETED
                self._save_account_and_state()
                completed = True
            else:
                completed = False
        if completed:
            self.log.info("Replay reached the end of the available market data.")
            self.bus.publish("status", self.status_dict())
            return None

        with self._lock:
            ts = int(self._timeline[self._next_index])
            core = self.core
            delivery = self.feed.deliver(ts)
            core.begin_step(ts)
            core.stale_symbols = self.feed.stale_symbols()
            for symbol, bar in delivery.bars:
                core.process_bar(symbol, bar, self._signals_for(symbol, bar.ts))
            point = core.end_step(ts)
            events = core.drain_events()
            previous_status = self.status
            self._next_index += 1
            self.steps_processed += 1
            if core.state.halted:
                self.status = SimStatus.HALTED
            elif self._next_index >= self._timeline.size:
                self.status = SimStatus.COMPLETED
            try:
                self._persist(events, point)
            except Exception as exc:
                self.log.exception("Failed to persist a simulation step; restoring last saved state and pausing.")
                self.load()
                if self.status is SimStatus.RUNNING:
                    self.status = SimStatus.PAUSED
                self._save_account_and_state()
                raise SimulationError("A database error interrupted the simulation; it has been paused.") from exc
            summary = self._step_summary(point, events, delivery)
            status_changed = self.status is not previous_status
            self.last_step_seconds = time.perf_counter() - started

        self._emit(events, delivery)
        self.bus.publish("step", summary)
        if status_changed:
            if self.status is SimStatus.HALTED:
                self.log.error(f"Simulation halted by risk management: {self.core.state.halt_reason}")
            elif self.status is SimStatus.COMPLETED:
                self.log.info("Replay reached the end of the available market data.")
            self.bus.publish("status", self.status_dict())
        return summary

    def _step_summary(self, point: EquityPoint, events: StepEvents, delivery: Delivery) -> dict[str, Any]:
        return {
            "cursor_ts": point.ts,
            "cursor_iso": ts_to_iso(point.ts),
            "status": self.status.value,
            "equity": round(point.equity, 2),
            "cash": round(point.cash, 2),
            "realized_pnl": round(point.realized_pnl, 2),
            "unrealized_pnl": round(point.unrealized_pnl, 2),
            "drawdown_pct": round(point.drawdown_pct, 3),
            "positions": len(self.core.portfolio.all_positions()),
            "pending_orders": len(self.core.pending),
            "progress_pct": self.progress_pct(),
            "steps_processed": self.steps_processed,
            "prices": {symbol: bar.close for symbol, bar in delivery.bars},
            "changes": {
                "orders": len(events.orders),
                "fills": len(events.fills),
                "trades": len(events.trades),
                "signals": len(events.signals),
            },
        }

    # ================================================================== async control
    def _ensure_task(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_loop(), name="simulation-loop")

    async def _wait_for_task(self) -> None:
        task = self._task
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=10)
            except (TimeoutError, asyncio.CancelledError):
                task.cancel()

    async def _run_loop(self) -> None:
        try:
            while self.status is SimStatus.RUNNING:
                started = time.monotonic()
                try:
                    await asyncio.to_thread(self.step_sync)
                except SimulationError:
                    self.bus.publish("status", self.status_dict())
                    break
                if self.status is not SimStatus.RUNNING:
                    break
                interval = self.settings.simulation().seconds_per_bar
                await asyncio.sleep(max(0.0, interval - (time.monotonic() - started)))
        except asyncio.CancelledError:
            raise
        except Exception:
            self.log.exception("Simulation loop stopped unexpectedly; simulation paused.")
            with self._lock:
                self.status = SimStatus.PAUSED
                self._save_account_and_state()
            self.bus.publish("status", self.status_dict())

    async def start(self) -> dict[str, Any]:
        with self._lock:
            if self.status is SimStatus.RUNNING:
                return self.status_dict()
            if self.status is SimStatus.HALTED:
                raise SimulationError("Emergency stop is active. Clear it before resuming the simulation.")
            if self.status is SimStatus.COMPLETED:
                raise SimulationError("The replay has reached the end of the data. Reset the simulation to start again.")
            if self._timeline.size == 0:
                raise SimulationError("No market data is available for the enabled instruments.")
            previous = self.status
            self.status = SimStatus.RUNNING
            self._save_account_and_state()
        verb = "started" if previous is SimStatus.IDLE else "resumed"
        self.log.info(
            f"Simulation {verb} at {ts_to_iso(self._timeline[self._next_index])} "
            f"({len(self.symbols)} instruments, {len(self.slots)} active strategies)."
        )
        self._ensure_task()
        status = self.status_dict()
        self.bus.publish("status", status)
        return status

    async def pause(self) -> dict[str, Any]:
        with self._lock:
            if self.status is not SimStatus.RUNNING:
                return self.status_dict()
            self.status = SimStatus.PAUSED
            self._save_account_and_state()
        await self._wait_for_task()
        self.log.info(f"Simulation paused at {ts_to_iso(self.core.state.cursor_ts)}.")
        status = self.status_dict()
        self.bus.publish("status", status)
        return status

    async def step(self) -> dict[str, Any]:
        with self._lock:
            if self.status is SimStatus.RUNNING:
                raise SimulationError("Pause the simulation before stepping bar by bar.")
            if self.status is SimStatus.HALTED:
                raise SimulationError("Emergency stop is active. Clear it before stepping.")
            if self.status is SimStatus.COMPLETED:
                raise SimulationError("The replay has reached the end of the data.")
            if self.status is SimStatus.IDLE:
                self.status = SimStatus.PAUSED
        await asyncio.to_thread(self.step_sync)
        return self.status_dict()

    async def reset(self, initial_balance: float | None = None) -> dict[str, Any]:
        with self._lock:
            if self.status is SimStatus.RUNNING:
                self.status = SimStatus.PAUSED
        await self._wait_for_task()
        with self._lock:
            if initial_balance is not None:
                self.settings.update("simulation", {"initial_balance": initial_balance})
            self.repo.reset_simulation_data()
            self.status = SimStatus.IDLE
            self.load()
        balance = self.core.portfolio.initial_balance
        self.log.warning(
            f"Simulation reset: all simulated orders, transactions, positions and equity history were cleared. "
            f"Virtual balance set to ${balance:,.2f}."
        )
        status = self.status_dict()
        self.bus.publish("status", status)
        self.bus.publish("reset", {"initial_balance": balance})
        return status

    async def emergency_stop(self, reason: str = "manual emergency stop") -> dict[str, Any]:
        with self._lock:
            self.core.emergency_stop(reason)
            self.status = SimStatus.HALTED
            events = self.core.drain_events()
            self._persist(events, None)
        await self._wait_for_task()
        self._emit(events)
        status = self.status_dict()
        self.bus.publish("status", status)
        return status

    async def clear_emergency(self) -> dict[str, Any]:
        with self._lock:
            if not self.core.state.halted:
                raise SimulationError("No emergency stop is active.")
            self.core.clear_emergency()
            completed = self._next_index >= self._timeline.size
            self.status = SimStatus.COMPLETED if completed else SimStatus.PAUSED
            events = self.core.drain_events()
            self._persist(events, None)
        self._emit(events)
        status = self.status_dict()
        self.bus.publish("status", status)
        return status

    async def shutdown(self) -> None:
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        with self._lock:
            self._save_account_and_state()

    # ================================================================== manual trading
    def _persist_manual(self) -> StepEvents:
        events = self.core.drain_events()
        self._persist(events, None)
        return events

    def place_order(
        self,
        *,
        client_order_id: str,
        symbol: str,
        side: Side,
        order_type: OrderType,
        quantity: float,
        limit_price: float | None = None,
        stop_price: float | None = None,
        stop_loss_pct: float | None = None,
        take_profit_pct: float | None = None,
    ) -> tuple[Order, bool]:
        """Submit a manual simulated order. Returns ``(order, duplicate)``; duplicates are idempotent."""
        with self._lock:
            existing = self.repo.get_order_by_client_id(client_order_id)
            if existing is not None:
                return existing, True
            if symbol not in self.symbols:
                raise NotFoundError(f"Instrument '{symbol}' is not enabled in the simulation.")
            risk = self.settings.risk()
            if side is Side.BUY:
                sl = stop_loss_pct if stop_loss_pct is not None else risk.default_stop_loss_pct
                tp = take_profit_pct if take_profit_pct is not None else risk.default_take_profit_pct
            else:
                sl = tp = None
            order = self.core.new_order(
                symbol=symbol,
                strategy=MANUAL_STRATEGY,
                source=OrderSource.MANUAL,
                side=side,
                order_type=order_type,
                quantity=quantity,
                created_ts=self._reference_ts(),
                client_order_id=client_order_id,
                reason="Manual order from trading terminal",
                limit_price=limit_price,
                stop_price=stop_price,
                stop_loss_pct=sl,
                take_profit_pct=tp,
            )
            try:
                self.core.submit_order(order)
            except DuplicateOrderError as dup:
                return dup.existing, True
            events = self._persist_manual()
        self._emit(events)
        self.bus.publish("orders", {"order_id": order.id, "status": order.status.value})
        return order, False

    def cancel_order(self, order_id: str) -> Order:
        with self._lock:
            if order_id not in self.core.pending:
                existing = self.repo.get_order(order_id)
                if existing is None:
                    raise NotFoundError("Order not found.")
                raise SimulationError(f"Order is already {existing.status.value} and cannot be cancelled.")
            order = self.core.cancel_order(order_id, "Cancelled by user")
            events = self._persist_manual()
        self._emit(events)
        self.bus.publish("orders", {"order_id": order_id, "status": "cancelled"})
        assert order is not None
        return order

    def close_position(self, symbol: str, strategy: str, client_order_id: str) -> tuple[Order, bool]:
        with self._lock:
            existing = self.repo.get_order_by_client_id(client_order_id)
            if existing is not None:
                return existing, True
            position = self.core.portfolio.get(symbol, strategy)
            if position is None:
                raise NotFoundError("No open position for this instrument and strategy.")
            if any(
                o.side is Side.SELL and o.symbol == symbol and o.strategy == strategy for o in self.core.pending.values()
            ):
                raise SimulationError("A closing order for this position is already pending.")
            order = self.core.new_order(
                symbol=symbol,
                strategy=strategy,
                source=OrderSource.MANUAL,
                side=Side.SELL,
                order_type=OrderType.MARKET,
                quantity=position.quantity,
                created_ts=self._reference_ts(),
                client_order_id=client_order_id,
                reason="Manual close from trading terminal",
            )
            self.core.submit_order(order)
            events = self._persist_manual()
        self._emit(events)
        self.bus.publish("orders", {"order_id": order.id, "status": order.status.value})
        return order, False

    # ================================================================== read models
    def progress_pct(self) -> float:
        if self._timeline.size == 0:
            return 0.0
        return round(self._next_index / self._timeline.size * 100, 3)

    def status_dict(self) -> dict[str, Any]:
        with self._lock:
            s = self.core.state
            timeline = self._timeline
            next_ts = int(timeline[self._next_index]) if self._next_index < timeline.size else None
            seconds_per_bar = self.settings.simulation().seconds_per_bar
            running = self.status is SimStatus.RUNNING
            return {
                "status": self.status.value,
                "cursor_ts": s.cursor_ts,
                "cursor_iso": ts_to_iso(s.cursor_ts),
                "start_ts": self.start_ts,
                "start_iso": ts_to_iso(self.start_ts),
                "end_ts": int(timeline[-1]) if timeline.size else None,
                "end_iso": ts_to_iso(int(timeline[-1])) if timeline.size else None,
                "next_ts": next_ts,
                "progress_pct": self.progress_pct(),
                "steps_processed": self.steps_processed,
                "remaining_steps": int(timeline.size - self._next_index),
                "seconds_per_bar": seconds_per_bar,
                "last_step_ms": round(self.last_step_seconds * 1000, 2),
                "halted": s.halted,
                "halt_reason": s.halt_reason,
                "daily_halt": s.daily_halt,
                "day_key": s.day_key,
                "day_start_equity": s.day_start_equity,
                "day_order_count": s.day_order_count,
                "symbols": list(self.symbols),
                "active_strategies": [slot.key for slot in self.slots],
                "feed": {
                    "mode": "historical replay",
                    "connection": "streaming" if running else ("halted" if s.halted else "idle"),
                    "faults_active": self.feed.faults.active,
                    "stale_symbols": sorted(self.feed.stale_symbols()),
                },
            }

    def feed_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "mode": "historical replay",
                "connection": "streaming" if self.status is SimStatus.RUNNING else self.status.value,
                "faults": {
                    "missing_pct": self.feed.faults.missing_pct,
                    "delayed_pct": self.feed.faults.delayed_pct,
                    "invalid_pct": self.feed.faults.invalid_pct,
                    "stale_after_bars": self.feed.faults.stale_after,
                },
                "symbols": self.feed.snapshot(),
            }

    def visible_until(self) -> int:
        """Latest timestamp the UI may display (no future bars are ever revealed)."""
        return self._reference_ts()

    def history_view(self, symbol: str, until_ts: int) -> pd.DataFrame:
        """Bars of ``symbol`` up to ``until_ts`` as received by the simulation (respecting feed faults)."""
        with self._lock:
            return self._history(symbol, until_ts)

    def account_snapshot(self) -> dict[str, Any]:
        with self._lock:
            p = self.core.portfolio
            risk = self.core.risk.settings
            equity = p.equity
            leverage = risk.effective_leverage
            reserved = 0.0
            for o in self.core.pending.values():
                if o.side is Side.BUY:
                    price = o.limit_price or o.stop_price or self.core.prices.get(o.symbol, 0.0)
                    reserved += o.quantity * price
            buying_power = max(0.0, equity * leverage - p.gross_exposure - reserved)
            names = {k: cls.name for k, cls in STRATEGIES.items()}
            positions = []
            for pos in p.all_positions():
                positions.append(
                    {
                        "symbol": pos.symbol,
                        "strategy": pos.strategy,
                        "strategy_name": names.get(pos.strategy, "Manual" if pos.strategy == MANUAL_STRATEGY else pos.strategy),
                        "quantity": pos.quantity,
                        "avg_price": pos.avg_price,
                        "last_price": pos.last_price,
                        "market_value": round(pos.market_value, 2),
                        "unrealized_pnl": round(pos.unrealized_pnl, 2),
                        "unrealized_pct": round((pos.last_price / pos.avg_price - 1) * 100, 3) if pos.avg_price else 0.0,
                        "stop_loss": pos.stop_loss,
                        "take_profit": pos.take_profit,
                        "opened_ts": pos.opened_ts,
                        "opened_iso": ts_to_iso(pos.opened_ts),
                    }
                )
            return {
                "initial_balance": round(p.initial_balance, 2),
                "cash": round(p.cash, 2),
                "equity": round(equity, 2),
                "positions_value": round(p.positions_value, 2),
                "realized_pnl": round(p.realized_pnl, 2),
                "unrealized_pnl": round(p.unrealized_pnl, 2),
                "total_pnl": round(equity - p.initial_balance, 2),
                "total_return_pct": round((equity / p.initial_balance - 1) * 100, 4) if p.initial_balance else 0.0,
                "total_commission": round(p.total_commission, 2),
                "buying_power": round(buying_power, 2),
                "reserved_for_orders": round(reserved, 2),
                "leverage": leverage,
                "peak_equity": round(self.core.state.peak_equity, 2),
                "positions": positions,
                "pending_orders": [o.to_dict() for o in self.core.pending.values()],
                "prices": dict(self.core.prices),
            }
