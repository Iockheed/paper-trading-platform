"""End-to-end simulation through the public API: autonomous loop, live updates, recovery after restart."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.config import AppConfig
from app.main import create_app
from tests.conftest import CSRF


def wait_for(predicate, timeout: float = 20.0, interval: float = 0.1) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(interval)
    raise AssertionError("condition not reached before timeout")


def test_autonomous_simulation_end_to_end(config: AppConfig) -> None:
    with TestClient(create_app(config), headers=CSRF) as client:
        assert client.put("/api/settings/simulation", json={"seconds_per_bar": 0.05}).status_code == 200

        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "hello"
            started = client.post("/api/simulation/start").json()
            assert started["status"] == "running"
            types = set()
            for _ in range(200):
                types.add(ws.receive_json()["type"])
                if {"step", "status"} <= types:
                    break
            assert "step" in types

        wait_for(lambda: client.get("/api/simulation/status").json()["steps_processed"] >= 150)
        paused = client.post("/api/simulation/pause").json()
        assert paused["status"] == "paused"
        steps = paused["steps_processed"]
        time.sleep(0.3)
        assert client.get("/api/simulation/status").json()["steps_processed"] == steps, "pause must stop the loop"

        overview = client.get("/api/overview").json()
        account = overview["account"]
        assert account["equity"] == pytest.approx(
            account["initial_balance"] + account["realized_pnl"] + account["unrealized_pnl"], abs=0.02
        )
        equity_points = client.get("/api/equity").json()["points"]
        assert len(equity_points) >= 100
        assert equity_points[-1]["equity"] == pytest.approx(account["equity"], abs=0.02)
        signals = client.get("/api/signals").json()
        assert signals["total"] > 0
        for s in signals["signals"][:20]:
            assert s["strategy"] and s["symbol"] and s["explanation"] and s["time_iso"]

        # Statistics shown on the dashboard come from recorded trades.
        trades = client.get("/api/trades").json()["trades"]
        performance = overview["performance"]
        assert performance["closed_trades"] == len(trades)
        if trades:
            wins = sum(1 for t in trades if t["net_pnl"] > 0)
            assert performance["wins"] == wins

        logs = client.get("/api/logs", params={"limit": 50}).json()
        assert logs["logs"], "activity must be logged"
        cursor = client.get("/api/simulation/status").json()["cursor_ts"]
        tx_total = client.get("/api/transactions").json()["total"]

    # Restart the whole application on the same database.
    with TestClient(create_app(config), headers=CSRF) as client:
        status = client.get("/api/simulation/status").json()
        assert status["status"] == "paused" and status["cursor_ts"] == cursor
        assert client.get("/api/transactions").json()["total"] == tx_total
        recovered = client.get("/api/overview").json()["account"]
        assert recovered["equity"] == pytest.approx(account["equity"], abs=0.01)
        assert client.post("/api/simulation/step").status_code == 200
        assert client.get("/api/simulation/status").json()["cursor_ts"] > cursor
