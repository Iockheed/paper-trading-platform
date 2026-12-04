"""Composition root: builds and wires all application services."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from app.config import AppConfig
from app.core.events import EventBus
from app.core.logging import DatabaseLogHandler, get_logger, setup_logging
from app.db.database import Database
from app.db.repositories import Repository
from app.engine.backtest import BacktestEngine
from app.engine.simulator import LiveSimulator
from app.market_data.store import MarketDataStore
from app.services.analytics import AnalyticsService
from app.services.instruments import InstrumentService
from app.services.settings_service import SettingsService
from app.strategies.registry import DEFAULT_CONFIGS, STRATEGIES


@dataclass
class Services:
    config: AppConfig
    db: Database
    repo: Repository
    bus: EventBus
    settings: SettingsService
    store: MarketDataStore
    instruments: InstrumentService
    simulator: LiveSimulator
    analytics: AnalyticsService
    backtester: BacktestEngine
    log_handler: DatabaseLogHandler | None
    was_running: bool = False
    backtest_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def close(self) -> None:
        if self.log_handler is not None:
            self.log_handler.close()
        self.db.close()


def seed_strategy_configs(repo: Repository) -> None:
    existing = repo.list_strategy_configs()
    for key, cls in STRATEGIES.items():
        if key in existing:
            continue
        defaults = DEFAULT_CONFIGS.get(key, {"enabled": False, "symbols": [], "allocation_pct": 10.0})
        repo.upsert_strategy_config(
            key,
            {
                "enabled": defaults["enabled"],
                "params": cls.default_params(),
                "symbols": list(defaults["symbols"]),
                "allocation_pct": defaults["allocation_pct"],
                "stop_loss_pct": None,
                "take_profit_pct": None,
            },
        )


def build_services(config: AppConfig) -> Services:
    db = Database(config.path(config.database_path) if str(config.database_path) != ":memory:" else ":memory:")
    db.migrate()
    repo = Repository(db)
    bus = EventBus()

    inserted = {"count": 0}

    def persist_logs(batch: list[dict[str, Any]]) -> None:
        repo.insert_logs(batch)
        inserted["count"] += len(batch)
        if inserted["count"] >= 2_000:
            inserted["count"] = 0
            repo.prune_logs(config.log_retention_rows)

    log_dir = None if config.env == "test" else config.path(config.log_dir)
    handler = setup_logging(level=config.log_level, log_dir=log_dir, sink=persist_logs, bus=bus)

    settings = SettingsService(repo, config)
    store = MarketDataStore()
    instruments = InstrumentService(repo, store, config)
    instruments.bootstrap()
    seed_strategy_configs(repo)
    stored_state = repo.load_sim_state()
    was_running = stored_state is not None and stored_state.status == "running"
    simulator = LiveSimulator(repo=repo, store=store, settings=settings, bus=bus)
    get_logger("system").info(
        f"Recovered simulation state: status={simulator.status.value}, equity=${simulator.core.portfolio.equity:,.2f}, "
        f"{len(simulator.core.portfolio.all_positions())} open position(s), {len(simulator.core.pending)} pending order(s)."
    )
    return Services(
        config=config,
        db=db,
        repo=repo,
        bus=bus,
        settings=settings,
        store=store,
        instruments=instruments,
        simulator=simulator,
        analytics=AnalyticsService(repo, simulator),
        backtester=BacktestEngine(store),
        log_handler=handler,
        was_running=was_running,
    )
