"""Shared fixtures and helpers."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.config import AppConfig
from app.container import Services, build_services
from app.engine.core import CoreState, TradingCore
from app.engine.costs import CostModel
from app.engine.models import Bar
from app.engine.portfolio import Portfolio
from app.engine.risk import RiskManager
from app.main import create_app
from app.market_data.store import InstrumentInfo
from app.settings_schema import RiskSettings

CSRF = {"X-Requested-With": "paper-trading-lab"}
T0 = 1_704_067_200  # 2024-01-01T00:00:00Z (a Monday)
HOUR = 3600


def make_frame(closes: np.ndarray | list[float], start: int = T0, step: int = HOUR, wick: float = 0.004) -> pd.DataFrame:
    closes = np.asarray(closes, dtype=float)
    opens = np.concatenate(([closes[0]], closes[:-1]))
    return pd.DataFrame(
        {
            "ts": start + np.arange(closes.size, dtype=np.int64) * step,
            "open": opens,
            "high": np.maximum(opens, closes) * (1 + wick),
            "low": np.minimum(opens, closes) * (1 - wick),
            "close": closes,
            "volume": np.full(closes.size, 1000.0),
        }
    )


def random_walk(n: int = 600, seed: int = 7, start: float = 100.0, vol: float = 0.012) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return start * np.exp(np.cumsum(rng.normal(0, vol, n)))


def instrument(symbol: str = "AAA", qty_step: float = 1.0) -> InstrumentInfo:
    return InstrumentInfo(
        symbol=symbol, name=symbol, asset_class="equity", timeframe="1h", timeframe_seconds=HOUR,
        source="test", file_name=f"{symbol}.csv", qty_step=qty_step,
    )


def bar(ts: int, o: float, h: float, lo: float, c: float) -> Bar:
    return Bar(ts=ts, open=o, high=h, low=lo, close=c, volume=1000.0)


def make_core(
    balance: float = 10_000.0,
    risk: RiskSettings | None = None,
    costs: CostModel | None = None,
    steps: dict[str, float] | None = None,
) -> TradingCore:
    portfolio = Portfolio(balance)
    return TradingCore(
        portfolio=portfolio,
        risk=RiskManager(risk or RiskSettings.permissive()),
        costs=costs or CostModel(commission_pct=0.0, commission_fixed=0.0, spread_bps=0.0, slippage_bps=0.0),
        qty_steps=steps or {"AAA": 1.0, "BBB": 1.0},
        state=CoreState(peak_equity=balance, risk_peak_equity=balance),
    )


@pytest.fixture
def config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        _env_file=None,
        env="test",
        database_path=tmp_path / "test.db",
        user_data_dir=tmp_path / "user",
        backup_dir=tmp_path / "backups",
        rate_limit_per_minute=100_000,
        rate_limit_write_per_minute=10_000,
        log_level="INFO",
    )


@pytest.fixture
def services(config: AppConfig) -> Iterator[Services]:
    svc = build_services(config)
    try:
        yield svc
    finally:
        svc.close()


@pytest.fixture
def client(config: AppConfig) -> Iterator[TestClient]:
    app = create_app(config)
    with TestClient(app, headers=CSRF) as test_client:
        yield test_client
