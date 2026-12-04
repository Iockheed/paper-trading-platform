"""HTTP API: validation, security controls and end-to-end behaviour through FastAPI."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.routes.history import _csv_safe
from app.config import AppConfig
from app.main import create_app
from tests.conftest import CSRF


def step(client: TestClient, n: int = 16) -> None:
    """Advance the replay. DEMO-TECH trades 14:00-20:00 UTC and the replay starts at midnight."""
    for _ in range(n):
        assert client.post("/api/simulation/step").status_code == 200


def order_body(**overrides) -> dict:
    body = {"client_order_id": uuid.uuid4().hex, "symbol": "DEMO-TECH", "side": "buy", "order_type": "market", "quantity": 2}
    body.update(overrides)
    return body


# ------------------------------------------------------------------------------ basics
def test_health_and_meta(client: TestClient) -> None:
    health = client.get("/api/health").json()
    assert health["status"] == "ok" and health["instruments_loaded"] == 6
    meta = client.get("/api/meta").json()
    assert "virtual" in meta["disclaimer"].lower() or "simulated" in meta["disclaimer"].lower()
    assert meta["mode"].startswith("paper-trading")


def test_security_headers(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"
    assert "default-src 'self'" in response.headers["content-security-policy"]


# ------------------------------------------------------------------------------ CSRF / CORS / hosts
def test_state_changing_requests_require_csrf_header(config: AppConfig) -> None:
    with TestClient(create_app(config)) as raw:
        assert raw.post("/api/simulation/step").status_code == 403
        assert raw.post("/api/simulation/step", headers={"X-Requested-With": "XMLHttpRequest"}).status_code == 403
        assert raw.post("/api/simulation/step", headers=CSRF).status_code == 200
        assert raw.get("/api/overview").status_code == 200  # reads do not need the header


def test_cross_origin_writes_are_blocked(client: TestClient) -> None:
    assert client.post("/api/simulation/step", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/simulation/step", headers={"Origin": "http://127.0.0.1:5173"}).status_code == 200


def test_cors_only_allows_local_origins(client: TestClient) -> None:
    ok = client.options(
        "/api/orders", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-requested-with,content-type"}
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    bad = client.options("/api/orders", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers


def test_untrusted_host_header_is_rejected(client: TestClient) -> None:
    assert client.get("/api/health", headers={"Host": "attacker.example"}).status_code == 400


def test_rate_limiting(tmp_path) -> None:
    config = AppConfig(_env_file=None, env="test", database_path=tmp_path / "rl.db", user_data_dir=tmp_path / "u", rate_limit_per_minute=60, rate_limit_write_per_minute=10)
    with TestClient(create_app(config), headers=CSRF) as limited:
        codes = [limited.post("/api/simulation/pause").status_code for _ in range(14)]
        assert codes[:10] == [200] * 10 and 429 in codes[10:]
        response = limited.post("/api/simulation/pause")
        assert response.status_code == 429 and int(response.headers["retry-after"]) >= 1


# ------------------------------------------------------------------------------ validation
@pytest.mark.parametrize(
    "body",
    [
        order_body(quantity=-1),
        order_body(quantity=0),
        order_body(symbol="demo tech; drop"),
        order_body(side="short"),
        order_body(order_type="limit"),  # limit without price
        order_body(order_type="market", limit_price=10),
        order_body(client_order_id="x"),
        order_body(leverage=10),  # unknown field
        order_body(quantity="NaN"),
    ],
)
def test_invalid_orders_are_rejected_with_422(client: TestClient, body: dict) -> None:
    response = client.post("/api/orders", json=body)
    assert response.status_code == 422
    assert response.json()["detail"]


def test_order_lifecycle_and_idempotency(client: TestClient) -> None:
    body = order_body(quantity=3)
    first = client.post("/api/orders", json=body)
    assert first.status_code == 201 and first.json()["order"]["status"] == "pending"
    again = client.post("/api/orders", json=body)
    assert again.status_code == 200 and again.json()["duplicate"] and again.json()["order"]["id"] == first.json()["order"]["id"]
    step(client)
    positions = client.get("/api/positions").json()["positions"]
    assert any(p["symbol"] == "DEMO-TECH" and p["strategy"] == "manual" and p["quantity"] == 3 for p in positions)
    tx = client.get("/api/transactions", params={"symbol": "DEMO-TECH", "strategy": "manual"}).json()
    assert tx["total"] == 1 and tx["transactions"][0]["side"] == "buy"
    close = client.post("/api/positions/close", json={"client_order_id": uuid.uuid4().hex, "symbol": "DEMO-TECH", "strategy": "manual"})
    assert close.status_code == 201
    step(client, 2)
    trades = client.get("/api/trades", params={"strategy": "manual"}).json()["trades"]
    assert len(trades) == 1 and trades[0]["exit_reason"] == "manual"


def test_rejected_orders_are_recorded_and_explained(client: TestClient) -> None:
    response = client.post("/api/orders", json=order_body(quantity=1_000_000))
    assert response.status_code == 201
    order = response.json()["order"]
    assert order["status"] == "rejected" and order["reject_rule"] and len(order["reject_reason"]) > 15
    rejected = client.get("/api/orders", params={"status": "rejected"}).json()
    assert rejected["total"] >= 1


def test_cancel_unknown_order(client: TestClient) -> None:
    assert client.delete(f"/api/orders/{'0' * 32}").status_code == 404
    assert client.delete("/api/orders/not-a-valid-id").status_code == 422


def test_sql_injection_attempts_are_harmless(client: TestClient) -> None:
    client.post("/api/orders", json=order_body())
    step(client)
    for payload in ("' OR '1'='1", "%' OR 1=1 --", "x'); DROP TABLE transactions; --", "_%"):
        response = client.get("/api/transactions", params={"search": payload})
        assert response.status_code == 200 and response.json()["total"] == 0
        assert client.get("/api/logs", params={"search": payload}).status_code == 200
    assert client.get("/api/transactions").json()["total"] >= 1  # table intact
    assert client.get("/api/transactions", params={"symbol": "DEMO-TECH' OR 1=1"}).status_code == 422


def test_csv_export(client: TestClient) -> None:
    client.post("/api/orders", json=order_body())
    step(client)
    response = client.get("/api/transactions/export.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    lines = response.text.strip().splitlines()
    assert lines[0].startswith("transaction_id,") and len(lines) >= 2


def test_csv_formula_injection_is_neutralized() -> None:
    assert _csv_safe("=HYPERLINK(\"http://x\")") == "'=HYPERLINK(\"http://x\")"
    assert _csv_safe("+1+1") == "'+1+1"
    assert _csv_safe("@SUM(A1)") == "'@SUM(A1)"
    assert _csv_safe("DEMO-TECH") == "DEMO-TECH"
    assert _csv_safe(-5.0) == -5.0  # numbers are untouched


# ------------------------------------------------------------------------------ settings / admin
def test_settings_validation(client: TestClient) -> None:
    settings = client.get("/api/settings").json()["settings"]
    assert settings["risk"]["allow_leverage"] is False
    assert settings["simulation"]["initial_balance"] == 10_000
    assert client.put("/api/settings/risk", json={"max_position_pct": -5}).status_code == 422
    assert client.put("/api/settings/risk", json={"unknown_rule": 1}).status_code == 422
    assert client.put("/api/settings/costs", json={"commission_pct": "lots"}).status_code == 422
    assert client.put("/api/settings/nope", json={}).status_code == 404
    ok = client.put("/api/settings/risk", json={"max_open_positions": 3})
    assert ok.status_code == 200 and ok.json()["value"]["max_open_positions"] == 3
    assert client.get("/api/settings").json()["settings"]["risk"]["max_open_positions"] == 3


def test_reset_requires_confirmation(client: TestClient) -> None:
    assert client.post("/api/simulation/reset", json={}).status_code == 422
    assert client.post("/api/simulation/reset", json={"confirm": "yes"}).status_code == 422
    response = client.post("/api/simulation/reset", json={"confirm": "RESET", "initial_balance": 50_000})
    assert response.status_code == 200
    assert client.get("/api/overview").json()["account"]["equity"] == 50_000


def test_emergency_stop_via_api(client: TestClient) -> None:
    assert client.post("/api/simulation/emergency-stop", json={"reason": "drill"}).json()["status"] == "halted"
    assert client.post("/api/simulation/step").status_code == 409
    assert client.post("/api/simulation/start").status_code == 409
    assert client.post("/api/simulation/clear-emergency").json()["status"] == "paused"


def test_strategy_configuration(client: TestClient) -> None:
    strategies = {s["key"]: s for s in client.get("/api/strategies").json()["strategies"]}
    assert set(strategies) >= {"ema_crossover", "rsi_reversion", "macd_momentum", "bollinger_reversion", "buy_and_hold"}
    bad = client.put("/api/strategies/ema_crossover", json={"params": {"fast": 50, "slow": 20}})
    assert bad.status_code == 422
    assert client.put("/api/strategies/unknown_strategy", json={"enabled": True}).status_code == 404
    ok = client.put("/api/strategies/macd_momentum", json={"enabled": True, "symbols": ["DEMO-BANK"], "params": {"fast": 8, "slow": 21, "signal": 5}})
    assert ok.status_code == 200
    updated = {s["key"]: s for s in client.get("/api/strategies").json()["strategies"]}["macd_momentum"]
    assert updated["config"]["enabled"] and updated["config"]["params"]["fast"] == 8
    assert "macd_momentum" in client.get("/api/simulation/status").json()["active_strategies"]


def test_backtest_api(client: TestClient) -> None:
    body = {"symbols": ["DEMO-TECH"], "strategies": [{"key": "ema_crossover"}], "start_date": "2024-03-01", "end_date": "2024-12-31"}
    created = client.post("/api/backtests", json=body)
    assert created.status_code == 201
    result = created.json()
    assert result["metrics"]["trades"] >= 0 and result["benchmark"] is not None
    listing = client.get("/api/backtests").json()["backtests"]
    assert listing and listing[0]["id"] == result["id"]
    assert client.get(f"/api/backtests/{result['id']}").status_code == 200
    assert client.delete(f"/api/backtests/{result['id']}").status_code == 200
    assert client.post("/api/backtests", json={**body, "end_date": "2024-01-01"}).status_code == 422
    assert client.post("/api/backtests", json={**body, "strategies": [{"key": "no_such"}]}).status_code == 422


def test_market_data_never_reveals_future_bars(client: TestClient) -> None:
    for _ in range(30):
        client.post("/api/simulation/step")
    status = client.get("/api/simulation/status").json()
    candles = client.get("/api/market/DEMO-CRYPTO/candles", params={"timeframe": "1h"}).json()["bars"]
    assert candles and candles[-1]["time"] <= status["cursor_ts"]
    indicators = client.get("/api/market/DEMO-CRYPTO/indicators", params={"strategy": "ema_crossover"}).json()
    for plot in indicators["plots"]:
        assert all(point["time"] <= status["cursor_ts"] for point in plot["data"])


def test_csv_upload_validates_and_normalizes(client: TestClient) -> None:
    rows = ["timestamp,open,high,low,close,volume"]
    for i in range(60):
        rows.append(f"{1_704_067_200 + i * 86_400},{100 + i},{102 + i},{99 + i},{101 + i},1000")
    rows.append("garbage,1,1,1,1,1")
    rows.append(f"{1_704_067_200 + 70 * 86_400},10,5,12,11,1")  # inconsistent OHLC
    content = "\n".join(rows).encode()
    response = client.post(
        "/api/instruments/upload",
        data={"symbol": "MY-DATA", "name": "My data", "asset_class": "equity", "qty_step": "1"},
        files={"file": ("../../evil name.csv", content, "text/csv")},
    )
    assert response.status_code == 201, response.text
    report = response.json()["validation"]
    assert report["rows_out"] == 60 and report["dropped_total"] == 2
    instruments = {i["symbol"]: i for i in client.get("/api/instruments").json()["instruments"]}
    assert "MY-DATA" in instruments and instruments["MY-DATA"]["enabled"] is False
    bad_type = client.post("/api/instruments/upload", data={"symbol": "X1"}, files={"file": ("a.exe", b"MZ", "application/octet-stream")})
    assert bad_type.status_code in (415, 422)
    assert client.post("/api/instruments/upload", data={"symbol": "../etc"}, files={"file": ("a.csv", b"x", "text/csv")}).status_code == 422


def test_pine_scripts_are_served_without_traversal(client: TestClient) -> None:
    scripts = client.get("/api/pine").json()["scripts"]
    assert len(scripts) == 10
    first = scripts[0]["path"]
    content = client.get(f"/api/pine/{first}").json()["content"]
    assert content.startswith("//@version=6")
    assert client.get("/api/pine/strategies/..%2F..%2Fapp%2Fconfig.py").status_code in (404, 422)
    assert client.get("/api/pine/other/x.pine").status_code == 422


def test_websocket_streams_events(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        client.post("/api/simulation/step")
        seen = set()
        for _ in range(50):
            message = ws.receive_json()
            seen.add(message["type"])
            if "step" in seen:
                break
        assert "step" in seen
        ws.send_text("ping")
        for _ in range(50):
            if ws.receive_json()["type"] == "pong":
                break
        else:
            pytest.fail("no pong received")


def test_websocket_rejects_foreign_origin(client: TestClient) -> None:
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers={"Origin": "https://evil.example"}) as ws:
            ws.receive_json()
