"""Live simulator: persistence, restart recovery, idempotent orders and emergency stop."""

from __future__ import annotations

import asyncio

import pytest

from app.config import AppConfig
from app.container import build_services
from app.db.repositories import TransactionFilters
from app.engine.models import OrderStatus, OrderType, Side
from app.engine.simulator import NotFoundError, SimStatus, SimulationError


def run_steps(services, n: int) -> None:
    for _ in range(n):
        services.simulator.step_sync()


def fingerprint(services) -> dict:
    sim = services.simulator
    p = sim.core.portfolio
    return {
        "cursor": sim.core.state.cursor_ts,
        "cash": round(p.cash, 6),
        "equity": round(p.equity, 6),
        "realized": round(p.realized_pnl, 6),
        "positions": sorted((x.symbol, x.strategy, x.quantity, round(x.avg_price, 6)) for x in p.all_positions()),
        "pending": sorted((o.symbol, o.strategy, o.side.value, o.quantity) for o in sim.core.pending.values()),
        "fills": services.repo.count_transactions(TransactionFilters()),
        "trades": len(services.repo.all_trades()),
    }


def test_fresh_start_has_default_balance(services) -> None:
    snap = services.simulator.account_snapshot()
    assert snap["initial_balance"] == 10_000
    assert snap["equity"] == 10_000 and snap["cash"] == 10_000
    assert services.simulator.status is SimStatus.IDLE
    assert services.simulator.core.risk.settings.allow_leverage is False


def test_restart_recovers_exact_state_and_continues_identically(config: AppConfig, tmp_path) -> None:
    """A run interrupted by a restart must end in exactly the same state as an uninterrupted run."""
    uninterrupted_cfg = config.model_copy(update={"database_path": tmp_path / "a.db"})
    interrupted_cfg = config.model_copy(update={"database_path": tmp_path / "b.db"})

    a = build_services(uninterrupted_cfg)
    a.simulator.place_order(client_order_id="manual-order-1", symbol="DEMO-TECH", side=Side.BUY, order_type=OrderType.MARKET, quantity=3)
    run_steps(a, 500)
    expected = fingerprint(a)
    a.close()

    b = build_services(interrupted_cfg)
    b.simulator.place_order(client_order_id="manual-order-1", symbol="DEMO-TECH", side=Side.BUY, order_type=OrderType.MARKET, quantity=3)
    run_steps(b, 260)
    before_restart = fingerprint(b)
    b.close()

    restarted = build_services(interrupted_cfg)
    assert fingerprint(restarted) == before_restart
    assert restarted.simulator.status is SimStatus.PAUSED
    run_steps(restarted, 240)
    assert fingerprint(restarted) == expected
    assert expected["fills"] > 5 and expected["trades"] > 0
    restarted.close()


def test_running_status_is_recovered_as_paused(config: AppConfig) -> None:
    svc = build_services(config)
    svc.simulator.status = SimStatus.RUNNING
    svc.simulator._save_account_and_state()
    svc.close()
    again = build_services(config)
    assert again.was_running
    assert again.simulator.status is SimStatus.PAUSED
    again.close()


def test_client_order_id_is_idempotent_across_restart(config: AppConfig) -> None:
    svc = build_services(config)
    first, dup = svc.simulator.place_order(client_order_id="same-id-123", symbol="DEMO-INDEX", side=Side.BUY, order_type=OrderType.MARKET, quantity=1)
    assert not dup
    second, dup2 = svc.simulator.place_order(client_order_id="same-id-123", symbol="DEMO-INDEX", side=Side.BUY, order_type=OrderType.MARKET, quantity=1)
    assert dup2 and second.id == first.id
    svc.close()
    again = build_services(config)
    third, dup3 = again.simulator.place_order(client_order_id="same-id-123", symbol="DEMO-INDEX", side=Side.BUY, order_type=OrderType.MARKET, quantity=1)
    assert dup3 and third.id == first.id
    assert again.repo.count_orders(None) == 1
    again.close()


def test_every_fill_is_recorded_once_and_matches_orders(services) -> None:
    run_steps(services, 400)
    db = services.db
    fills = db.scalar("SELECT COUNT(*) FROM transactions")
    filled_orders = db.scalar("SELECT COUNT(*) FROM orders WHERE status = 'filled'")
    assert fills == filled_orders > 0
    assert db.scalar("SELECT COUNT(*) FROM (SELECT order_id FROM transactions GROUP BY order_id HAVING COUNT(*) > 1)") == 0
    # Signals are unique per (strategy, symbol, bar, action).
    assert db.scalar("SELECT COUNT(*) FROM (SELECT 1 FROM signals GROUP BY strategy, symbol, ts, action HAVING COUNT(*) > 1)") == 0
    # Accounting identity from persisted records.
    p = services.simulator.core.portfolio
    assert p.equity == pytest.approx(p.initial_balance + p.realized_pnl + p.unrealized_pnl, abs=1e-6)
    realized_from_fills = db.scalar("SELECT COALESCE(SUM(realized_pnl), 0) - SUM(commission) FROM transactions")
    assert p.realized_pnl == pytest.approx(realized_from_fills, abs=1e-6)
    cash_from_fills = 10_000 + db.scalar(
        "SELECT COALESCE(SUM(CASE WHEN side = 'sell' THEN quantity * price ELSE -quantity * price END) - SUM(commission), 0) FROM transactions"
    )
    assert p.cash == pytest.approx(cash_from_fills, abs=1e-6)


def test_signals_are_explained(services) -> None:
    run_steps(services, 400)
    rows = services.db.fetchall("SELECT strategy, symbol, ts, action, explanation, outcome FROM signals")
    assert rows
    for row in rows:
        assert row["explanation"] and len(row["explanation"]) > 20
        assert row["strategy"] and row["symbol"] and row["ts"] and row["action"] in ("buy", "sell")


def test_manual_order_validation(services) -> None:
    with pytest.raises(NotFoundError):
        services.simulator.place_order(client_order_id="unknown-sym-1", symbol="NOPE", side=Side.BUY, order_type=OrderType.MARKET, quantity=1)
    order, _ = services.simulator.place_order(client_order_id="too-big-0001", symbol="DEMO-TECH", side=Side.BUY, order_type=OrderType.MARKET, quantity=10_000)
    assert order.status is OrderStatus.REJECTED and order.reject_rule in ("position_size", "buying_power")
    stored = services.repo.get_order(order.id)
    assert stored is not None and stored.status is OrderStatus.REJECTED and stored.reject_reason


def test_cancel_and_close_position(services) -> None:
    sim = services.simulator
    order, _ = sim.place_order(client_order_id="limit-order-1", symbol="DEMO-TECH", side=Side.BUY, order_type=OrderType.LIMIT, quantity=1, limit_price=50.0)
    assert order.status is OrderStatus.PENDING
    cancelled = sim.cancel_order(order.id)
    assert cancelled.status is OrderStatus.CANCELLED
    with pytest.raises(SimulationError):
        sim.cancel_order(order.id)
    sim.place_order(client_order_id="market-order-1", symbol="DEMO-TECH", side=Side.BUY, order_type=OrderType.MARKET, quantity=2)
    run_steps(services, 16)  # DEMO-TECH trades from 14:00 UTC; the replay starts at midnight
    assert sim.core.portfolio.get("DEMO-TECH", "manual") is not None
    close, dup = sim.close_position("DEMO-TECH", "manual", "close-order-1")
    assert not dup and close.side is Side.SELL
    with pytest.raises(SimulationError):
        sim.close_position("DEMO-TECH", "manual", "close-order-2")
    run_steps(services, 3)
    assert sim.core.portfolio.get("DEMO-TECH", "manual") is None


def test_emergency_stop_cancels_pending_and_blocks_trading(services) -> None:
    sim = services.simulator
    pending, _ = sim.place_order(client_order_id="pending-order-1", symbol="DEMO-TECH", side=Side.BUY, order_type=OrderType.LIMIT, quantity=1, limit_price=50.0)
    assert pending.status is OrderStatus.PENDING
    asyncio.run(sim.emergency_stop("test stop"))
    assert sim.status is SimStatus.HALTED and not sim.core.pending
    assert sim.step_sync() is None
    order, _ = sim.place_order(client_order_id="blocked-order-1", symbol="DEMO-TECH", side=Side.BUY, order_type=OrderType.MARKET, quantity=1)
    assert order.status is OrderStatus.REJECTED and order.reject_rule == "emergency_stop"
    with pytest.raises(SimulationError):
        asyncio.run(sim.start())
    asyncio.run(sim.clear_emergency())
    assert sim.status is SimStatus.PAUSED


def test_reset_restores_initial_state(services) -> None:
    run_steps(services, 200)
    asyncio.run(services.simulator.reset(25_000))
    snap = services.simulator.account_snapshot()
    assert snap["initial_balance"] == 25_000 and snap["equity"] == 25_000
    assert services.db.scalar("SELECT COUNT(*) FROM transactions") == 0
    assert services.simulator.core.state.cursor_ts is None


def test_faulty_feed_never_crashes_and_logs_issues(config: AppConfig) -> None:
    svc = build_services(config)
    svc.settings.update("simulation", {"fault_missing_pct": 5, "fault_delayed_pct": 5, "fault_invalid_pct": 5})
    svc.simulator.apply_settings()
    run_steps(svc, 300)
    states = svc.simulator.feed_status()["symbols"]
    assert sum(s["bars_missing"] + s["bars_invalid"] + s["bars_delayed"] for s in states) > 0
    p = svc.simulator.core.portfolio
    assert p.equity == pytest.approx(p.initial_balance + p.realized_pnl + p.unrealized_pnl, abs=1e-6)
    svc.close()
