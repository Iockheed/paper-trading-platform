"""Data access. Every query uses ``?`` placeholders; column names come only from constants."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.core.timeutil import utcnow_iso
from app.db.database import Database
from app.engine.models import EquityPoint, Fill, Order, Position, Signal, Trade
from app.market_data.store import InstrumentInfo

ORDER_COLUMNS = Order.column_names()
FILL_COLUMNS = Fill.column_names()
TRADE_COLUMNS = Trade.column_names()
SIGNAL_COLUMNS = Signal.column_names()
POSITION_COLUMNS = Position.column_names()
EQUITY_COLUMNS = EquityPoint.column_names()
_IMMUTABLE_ORDER_COLUMNS = {"id", "client_order_id", "created_at", "created_ts"}


def _value(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _placeholders(n: int) -> str:
    return ",".join("?" * n)


@dataclass
class AccountRow:
    initial_balance: float
    cash: float
    realized_pnl: float
    total_commission: float
    peak_equity: float


@dataclass
class SimStateRow:
    status: str
    cursor_ts: int | None
    start_ts: int | None
    day_key: str | None
    day_start_equity: float | None
    day_order_count: int
    daily_halt: bool
    halted: bool
    halt_reason: str | None
    risk_peak_equity: float | None
    steps_processed: int


@dataclass
class TransactionFilters:
    search: str | None = None
    symbol: str | None = None
    strategy: str | None = None
    side: str | None = None
    start_ts: int | None = None
    end_ts: int | None = None


class Repository:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------------------------------------------------ settings
    def get_setting(self, key: str) -> dict[str, Any] | None:
        row = self.db.fetchone("SELECT value FROM app_settings WHERE key = ?", (key,))
        return json.loads(row["value"]) if row else None

    def set_setting(self, key: str, value: dict[str, Any]) -> None:
        self.db.execute(
            "INSERT INTO app_settings(key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, json.dumps(value, default=str), utcnow_iso()),
        )

    # ------------------------------------------------------------------ instruments
    def list_instruments(self) -> list[InstrumentInfo]:
        rows = self.db.fetchall("SELECT * FROM instruments ORDER BY symbol")
        return [
            InstrumentInfo(
                symbol=r["symbol"],
                name=r["name"],
                asset_class=r["asset_class"],
                timeframe=r["timeframe"],
                timeframe_seconds=r["timeframe_seconds"],
                source=r["source"],
                file_name=r["file_name"],
                qty_step=r["qty_step"],
                enabled=bool(r["enabled"]),
                description=r["description"],
            )
            for r in rows
        ]

    def upsert_instrument(self, info: InstrumentInfo) -> None:
        self.db.execute(
            "INSERT INTO instruments(symbol, name, asset_class, timeframe, timeframe_seconds, source, file_name, "
            "qty_step, enabled, description, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(symbol) DO UPDATE SET name = excluded.name, asset_class = excluded.asset_class, "
            "timeframe = excluded.timeframe, timeframe_seconds = excluded.timeframe_seconds, source = excluded.source, "
            "file_name = excluded.file_name, qty_step = excluded.qty_step, description = excluded.description",
            (
                info.symbol,
                info.name,
                info.asset_class,
                info.timeframe,
                info.timeframe_seconds,
                info.source,
                info.file_name,
                info.qty_step,
                int(info.enabled),
                info.description,
                utcnow_iso(),
            ),
        )

    def set_instrument_enabled(self, symbol: str, enabled: bool) -> None:
        self.db.execute("UPDATE instruments SET enabled = ? WHERE symbol = ?", (int(enabled), symbol))

    def delete_instrument(self, symbol: str) -> None:
        self.db.execute("DELETE FROM instruments WHERE symbol = ?", (symbol,))

    # ------------------------------------------------------------------ strategy configs
    def list_strategy_configs(self) -> dict[str, dict[str, Any]]:
        rows = self.db.fetchall("SELECT * FROM strategy_configs")
        return {
            r["key"]: {
                "enabled": bool(r["enabled"]),
                "params": json.loads(r["params"]),
                "symbols": json.loads(r["symbols"]),
                "allocation_pct": r["allocation_pct"],
                "stop_loss_pct": r["stop_loss_pct"],
                "take_profit_pct": r["take_profit_pct"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        }

    def upsert_strategy_config(self, key: str, config: dict[str, Any]) -> None:
        self.db.execute(
            "INSERT INTO strategy_configs(key, enabled, params, symbols, allocation_pct, stop_loss_pct, take_profit_pct, "
            "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET enabled = excluded.enabled, "
            "params = excluded.params, symbols = excluded.symbols, allocation_pct = excluded.allocation_pct, "
            "stop_loss_pct = excluded.stop_loss_pct, take_profit_pct = excluded.take_profit_pct, "
            "updated_at = excluded.updated_at",
            (
                key,
                int(bool(config["enabled"])),
                json.dumps(config["params"]),
                json.dumps(config["symbols"]),
                float(config["allocation_pct"]),
                config.get("stop_loss_pct"),
                config.get("take_profit_pct"),
                utcnow_iso(),
            ),
        )

    # ------------------------------------------------------------------ account & state
    def load_account(self) -> AccountRow | None:
        row = self.db.fetchone("SELECT * FROM account WHERE id = 1")
        if row is None:
            return None
        return AccountRow(
            initial_balance=row["initial_balance"],
            cash=row["cash"],
            realized_pnl=row["realized_pnl"],
            total_commission=row["total_commission"],
            peak_equity=row["peak_equity"],
        )

    def save_account(self, account: AccountRow) -> None:
        self.db.execute(
            "INSERT INTO account(id, initial_balance, cash, realized_pnl, total_commission, peak_equity, updated_at) "
            "VALUES (1, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET initial_balance = excluded.initial_balance, "
            "cash = excluded.cash, realized_pnl = excluded.realized_pnl, total_commission = excluded.total_commission, "
            "peak_equity = excluded.peak_equity, updated_at = excluded.updated_at",
            (
                account.initial_balance,
                account.cash,
                account.realized_pnl,
                account.total_commission,
                account.peak_equity,
                utcnow_iso(),
            ),
        )

    def load_sim_state(self) -> SimStateRow | None:
        row = self.db.fetchone("SELECT * FROM sim_state WHERE id = 1")
        if row is None:
            return None
        return SimStateRow(
            status=row["status"],
            cursor_ts=row["cursor_ts"],
            start_ts=row["start_ts"],
            day_key=row["day_key"],
            day_start_equity=row["day_start_equity"],
            day_order_count=row["day_order_count"],
            daily_halt=bool(row["daily_halt"]),
            halted=bool(row["halted"]),
            halt_reason=row["halt_reason"],
            risk_peak_equity=row["risk_peak_equity"],
            steps_processed=row["steps_processed"],
        )

    def save_sim_state(self, state: SimStateRow) -> None:
        self.db.execute(
            "INSERT INTO sim_state(id, status, cursor_ts, start_ts, day_key, day_start_equity, day_order_count, "
            "daily_halt, halted, halt_reason, risk_peak_equity, steps_processed, updated_at) "
            "VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET status = excluded.status, "
            "cursor_ts = excluded.cursor_ts, start_ts = excluded.start_ts, day_key = excluded.day_key, "
            "day_start_equity = excluded.day_start_equity, day_order_count = excluded.day_order_count, "
            "daily_halt = excluded.daily_halt, halted = excluded.halted, halt_reason = excluded.halt_reason, "
            "risk_peak_equity = excluded.risk_peak_equity, steps_processed = excluded.steps_processed, "
            "updated_at = excluded.updated_at",
            (
                state.status,
                state.cursor_ts,
                state.start_ts,
                state.day_key,
                state.day_start_equity,
                state.day_order_count,
                int(state.daily_halt),
                int(state.halted),
                state.halt_reason,
                state.risk_peak_equity,
                state.steps_processed,
                utcnow_iso(),
            ),
        )

    # ------------------------------------------------------------------ positions
    def load_positions(self) -> list[Position]:
        return [Position.from_row(r) for r in self.db.fetchall("SELECT * FROM positions ORDER BY opened_ts")]

    def replace_positions(self, positions: Iterable[Position]) -> None:
        with self.db.transaction():
            self.db.execute("DELETE FROM positions")
            rows = [tuple(_value(getattr(p, c)) for c in POSITION_COLUMNS) for p in positions]
            if rows:
                self.db.executemany(
                    f"INSERT INTO positions({','.join(POSITION_COLUMNS)}) VALUES ({_placeholders(len(POSITION_COLUMNS))})",
                    rows,
                )

    # ------------------------------------------------------------------ orders
    def upsert_orders(self, orders: Iterable[Order]) -> None:
        rows = [tuple(_value(getattr(o, c)) for c in ORDER_COLUMNS) for o in orders]
        if not rows:
            return
        updates = ", ".join(f"{c} = excluded.{c}" for c in ORDER_COLUMNS if c not in _IMMUTABLE_ORDER_COLUMNS)
        self.db.executemany(
            f"INSERT INTO orders({','.join(ORDER_COLUMNS)}) VALUES ({_placeholders(len(ORDER_COLUMNS))}) "
            f"ON CONFLICT(id) DO UPDATE SET {updates}",
            rows,
        )

    def get_order(self, order_id: str) -> Order | None:
        row = self.db.fetchone("SELECT * FROM orders WHERE id = ?", (order_id,))
        return Order.from_row(row) if row else None

    def get_order_by_client_id(self, client_order_id: str) -> Order | None:
        row = self.db.fetchone("SELECT * FROM orders WHERE client_order_id = ?", (client_order_id,))
        return Order.from_row(row) if row else None

    def load_pending_orders(self) -> list[Order]:
        rows = self.db.fetchall("SELECT * FROM orders WHERE status = 'pending' ORDER BY created_ts, created_at")
        return [Order.from_row(r) for r in rows]

    @staticmethod
    def _order_where(status: str | None, symbol: str | None) -> tuple[str, list[Any]]:
        clauses, params = ["1 = 1"], []
        if status:
            clauses.append("status = ?")
            params.append(status)
        if symbol:
            clauses.append("symbol = ?")
            params.append(symbol)
        return " AND ".join(clauses), params

    def list_orders(
        self, status: str | None = None, symbol: str | None = None, limit: int = 200, offset: int = 0
    ) -> list[dict[str, Any]]:
        where, params = self._order_where(status, symbol)
        return self.db.fetchall(
            f"SELECT * FROM orders WHERE {where} ORDER BY created_ts DESC, created_at DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        )

    def count_orders(self, status: str | None = None, symbol: str | None = None) -> int:
        where, params = self._order_where(status, symbol)
        return int(self.db.scalar(f"SELECT COUNT(*) FROM orders WHERE {where}", params) or 0)

    def rejection_summary(self) -> list[dict[str, Any]]:
        return self.db.fetchall(
            "SELECT reject_rule AS rule, COUNT(*) AS count FROM orders WHERE status = 'rejected' "
            "GROUP BY reject_rule ORDER BY count DESC"
        )

    # ------------------------------------------------------------------ fills / transactions
    def insert_fills(self, fills: Iterable[Fill]) -> None:
        rows = [tuple(_value(getattr(f, c)) for c in FILL_COLUMNS) for f in fills]
        if rows:
            self.db.executemany(
                f"INSERT INTO transactions({','.join(FILL_COLUMNS)}) VALUES ({_placeholders(len(FILL_COLUMNS))})", rows
            )

    def _transaction_where(self, f: TransactionFilters) -> tuple[str, list[Any]]:
        clauses, params = ["1 = 1"], []
        if f.symbol:
            clauses.append("t.symbol = ?")
            params.append(f.symbol)
        if f.strategy:
            clauses.append("t.strategy = ?")
            params.append(f.strategy)
        if f.side:
            clauses.append("t.side = ?")
            params.append(f.side)
        if f.start_ts is not None:
            clauses.append("t.ts >= ?")
            params.append(f.start_ts)
        if f.end_ts is not None:
            clauses.append("t.ts <= ?")
            params.append(f.end_ts)
        if f.search:
            like = _like(f.search)
            clauses.append(
                "(t.symbol LIKE ? ESCAPE '\\' OR t.strategy LIKE ? ESCAPE '\\' OR t.reason LIKE ? ESCAPE '\\' "
                "OR t.id LIKE ? ESCAPE '\\' OR t.order_id LIKE ? ESCAPE '\\' OR o.reason LIKE ? ESCAPE '\\')"
            )
            params += [like] * 6
        return " AND ".join(clauses), params

    def list_transactions(self, filters: TransactionFilters, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        where, params = self._transaction_where(filters)
        return self.db.fetchall(
            "SELECT t.*, o.order_type, o.source, o.limit_price, o.stop_price, o.reason AS order_reason, "
            "o.client_order_id, o.created_ts AS order_created_ts, o.signal_id "
            f"FROM transactions t JOIN orders o ON o.id = t.order_id WHERE {where} "
            "ORDER BY t.ts DESC, t.created_at DESC, t.id LIMIT ? OFFSET ?",
            [*params, limit, offset],
        )

    def count_transactions(self, filters: TransactionFilters) -> int:
        where, params = self._transaction_where(filters)
        return int(
            self.db.scalar(f"SELECT COUNT(*) FROM transactions t JOIN orders o ON o.id = t.order_id WHERE {where}", params)
            or 0
        )

    def get_transaction(self, transaction_id: str) -> dict[str, Any] | None:
        return self.db.fetchone("SELECT * FROM transactions WHERE id = ?", (transaction_id,))

    def fills_for_symbol(self, symbol: str, until_ts: int | None = None) -> list[dict[str, Any]]:
        if until_ts is None:
            return self.db.fetchall("SELECT * FROM transactions WHERE symbol = ? ORDER BY ts", (symbol,))
        return self.db.fetchall(
            "SELECT * FROM transactions WHERE symbol = ? AND ts <= ? ORDER BY ts", (symbol, until_ts)
        )

    # ------------------------------------------------------------------ trades
    def insert_trades(self, trades: Iterable[Trade]) -> None:
        rows = [tuple(_value(getattr(t, c)) for c in TRADE_COLUMNS) for t in trades]
        if rows:
            self.db.executemany(
                f"INSERT INTO trades({','.join(TRADE_COLUMNS)}) VALUES ({_placeholders(len(TRADE_COLUMNS))})", rows
            )

    def list_trades(
        self, strategy: str | None = None, symbol: str | None = None, limit: int = 1000, offset: int = 0
    ) -> list[dict[str, Any]]:
        clauses, params = ["1 = 1"], []
        if strategy:
            clauses.append("strategy = ?")
            params.append(strategy)
        if symbol:
            clauses.append("symbol = ?")
            params.append(symbol)
        return self.db.fetchall(
            f"SELECT * FROM trades WHERE {' AND '.join(clauses)} ORDER BY exit_ts DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        )

    def all_trades(self) -> list[dict[str, Any]]:
        return self.db.fetchall("SELECT * FROM trades ORDER BY exit_ts")

    # ------------------------------------------------------------------ signals
    def insert_signals(self, signals: Iterable[Signal]) -> None:
        rows = [tuple(_value(getattr(s, c)) for c in SIGNAL_COLUMNS) for s in signals]
        if rows:
            # UNIQUE(strategy, symbol, ts, action) makes signal recording idempotent.
            self.db.executemany(
                f"INSERT OR IGNORE INTO signals({','.join(SIGNAL_COLUMNS)}) VALUES ({_placeholders(len(SIGNAL_COLUMNS))})",
                rows,
            )

    def list_signals(
        self,
        strategy: str | None = None,
        symbol: str | None = None,
        outcome: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses, params = ["1 = 1"], []
        for column, value in (("strategy", strategy), ("symbol", symbol), ("outcome", outcome)):
            if value:
                clauses.append(f"{column} = ?")
                params.append(value)
        return self.db.fetchall(
            f"SELECT * FROM signals WHERE {' AND '.join(clauses)} ORDER BY ts DESC, created_at DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        )

    def count_signals(self, strategy: str | None = None, symbol: str | None = None, outcome: str | None = None) -> int:
        clauses, params = ["1 = 1"], []
        for column, value in (("strategy", strategy), ("symbol", symbol), ("outcome", outcome)):
            if value:
                clauses.append(f"{column} = ?")
                params.append(value)
        return int(self.db.scalar(f"SELECT COUNT(*) FROM signals WHERE {' AND '.join(clauses)}", params) or 0)

    def signal_counts_by_strategy(self) -> dict[str, dict[str, int]]:
        rows = self.db.fetchall("SELECT strategy, outcome, COUNT(*) AS n FROM signals GROUP BY strategy, outcome")
        result: dict[str, dict[str, int]] = {}
        for r in rows:
            result.setdefault(r["strategy"], {})[r["outcome"]] = r["n"]
        return result

    def get_signal(self, signal_id: str) -> dict[str, Any] | None:
        return self.db.fetchone("SELECT * FROM signals WHERE id = ?", (signal_id,))

    # ------------------------------------------------------------------ equity
    def insert_equity(self, point: EquityPoint) -> None:
        self.db.execute(
            f"INSERT OR REPLACE INTO equity_snapshots({','.join(EQUITY_COLUMNS)}) VALUES ({_placeholders(len(EQUITY_COLUMNS))})",
            tuple(getattr(point, c) for c in EQUITY_COLUMNS),
        )

    def list_equity(self) -> list[dict[str, Any]]:
        return self.db.fetchall(f"SELECT {','.join(EQUITY_COLUMNS)} FROM equity_snapshots ORDER BY ts")

    # ------------------------------------------------------------------ logs
    def insert_logs(self, entries: list[dict[str, Any]]) -> None:
        if not entries:
            return
        self.db.executemany(
            "INSERT INTO logs(created_at, level, category, message, context) VALUES (?, ?, ?, ?, ?)",
            [
                (
                    e["created_at"],
                    e["level"],
                    e["category"],
                    e["message"],
                    json.dumps(e["context"], default=str) if e.get("context") else None,
                )
                for e in entries
            ],
        )

    def prune_logs(self, keep: int) -> None:
        self.db.execute(
            "DELETE FROM logs WHERE id <= (SELECT id FROM logs ORDER BY id DESC LIMIT 1 OFFSET ?)", (keep,)
        )

    def list_logs(
        self,
        levels: list[str] | None = None,
        category: str | None = None,
        search: str | None = None,
        before_id: int | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses, params = ["1 = 1"], []
        if levels:
            clauses.append(f"level IN ({_placeholders(len(levels))})")
            params += levels
        if category:
            clauses.append("category = ?")
            params.append(category)
        if search:
            clauses.append("message LIKE ? ESCAPE '\\'")
            params.append(_like(search))
        if before_id is not None:
            clauses.append("id < ?")
            params.append(before_id)
        rows = self.db.fetchall(
            f"SELECT * FROM logs WHERE {' AND '.join(clauses)} ORDER BY id DESC LIMIT ?", [*params, limit]
        )
        for row in rows:
            row["context"] = json.loads(row["context"]) if row["context"] else None
        return rows

    def log_counts(self) -> dict[str, int]:
        rows = self.db.fetchall("SELECT level, COUNT(*) AS n FROM logs GROUP BY level")
        return {r["level"]: r["n"] for r in rows}

    def clear_logs(self) -> None:
        self.db.execute("DELETE FROM logs")

    # ------------------------------------------------------------------ backtests
    def save_backtest(self, backtest_id: str, name: str, config: dict[str, Any], metrics: dict[str, Any], result: dict[str, Any]) -> None:
        self.db.execute(
            "INSERT INTO backtests(id, created_at, name, config, metrics, result) VALUES (?, ?, ?, ?, ?, ?)",
            (backtest_id, utcnow_iso(), name, json.dumps(config, default=str), json.dumps(metrics), json.dumps(result)),
        )

    def list_backtests(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.fetchall(
            "SELECT id, created_at, name, config, metrics FROM backtests ORDER BY created_at DESC LIMIT ?", (limit,)
        )
        for row in rows:
            row["config"] = json.loads(row["config"])
            row["metrics"] = json.loads(row["metrics"])
        return rows

    def get_backtest(self, backtest_id: str) -> dict[str, Any] | None:
        row = self.db.fetchone("SELECT * FROM backtests WHERE id = ?", (backtest_id,))
        if row is None:
            return None
        return {
            "id": row["id"],
            "created_at": row["created_at"],
            "name": row["name"],
            "config": json.loads(row["config"]),
            "metrics": json.loads(row["metrics"]),
            **json.loads(row["result"]),
        }

    def delete_backtest(self, backtest_id: str) -> bool:
        cursor = self.db.execute("DELETE FROM backtests WHERE id = ?", (backtest_id,))
        return cursor.rowcount > 0

    # ------------------------------------------------------------------ maintenance
    TABLES = ("orders", "transactions", "trades", "signals", "positions", "equity_snapshots", "logs", "backtests", "instruments")

    def table_counts(self) -> dict[str, int]:
        # Table names come from the constant tuple above, never from user input.
        return {t: int(self.db.scalar(f"SELECT COUNT(*) FROM {t}") or 0) for t in self.TABLES}

    def reset_simulation_data(self) -> None:
        with self.db.transaction():
            for table in ("transactions", "trades", "signals", "positions", "equity_snapshots", "orders", "account", "sim_state"):
                self.db.execute(f"DELETE FROM {table}")
