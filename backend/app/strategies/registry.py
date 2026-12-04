"""Registry of available strategies. Add a new ``Strategy`` subclass to ``STRATEGIES`` to extend."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.strategies.base import Strategy
from app.strategies.examples import BollingerReversion, BuyAndHold, EmaCrossover, MacdMomentum, RsiReversion

STRATEGIES: dict[str, type[Strategy]] = {
    cls.key: cls for cls in (EmaCrossover, RsiReversion, MacdMomentum, BollingerReversion, BuyAndHold)
}

# Default demo configuration (seeded on first start). Allocation is % of equity per entry.
DEFAULT_CONFIGS: dict[str, dict[str, Any]] = {
    "ema_crossover": {"enabled": True, "symbols": ["DEMO-TECH", "DEMO-CRYPTO"], "allocation_pct": 10.0},
    "rsi_reversion": {"enabled": True, "symbols": ["DEMO-ENERGY", "DEMO-FX"], "allocation_pct": 10.0},
    "macd_momentum": {"enabled": False, "symbols": ["DEMO-BANK"], "allocation_pct": 10.0},
    "bollinger_reversion": {"enabled": True, "symbols": ["DEMO-BANK"], "allocation_pct": 10.0},
    "buy_and_hold": {"enabled": True, "symbols": ["DEMO-INDEX"], "allocation_pct": 20.0},
}


def get_strategy_class(key: str) -> type[Strategy]:
    try:
        return STRATEGIES[key]
    except KeyError as exc:
        raise KeyError(f"Unknown strategy '{key}'.") from exc


def create_strategy(key: str, params: Mapping[str, Any] | None = None) -> Strategy:
    return get_strategy_class(key)(params)
