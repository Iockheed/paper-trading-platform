"""Strategy catalogue, configuration, performance and signal history."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Query

from app.api.deps import ServicesDep
from app.api.schemas import STRATEGY_PATTERN, SYMBOL_PATTERN, StrategyConfigUpdate
from app.core.logging import get_logger
from app.core.timeutil import ts_to_iso
from app.strategies.registry import STRATEGIES

router = APIRouter(prefix="/api", tags=["strategies"])
log = get_logger("settings")


@router.get("/strategies")
def list_strategies(services: ServicesDep) -> dict[str, Any]:
    configs = services.repo.list_strategy_configs()
    risk = services.settings.risk()
    items = []
    for key, cls in STRATEGIES.items():
        cfg = configs.get(key) or {}
        description = cls.describe()
        instance_params = cfg.get("params") or cls.default_params()
        try:
            plots = [
                {"column": p.column, "label": p.label, "pane": p.pane, "kind": p.kind}
                for p in cls(instance_params).plots()
            ]
        except ValueError:
            plots = []
        items.append(
            {
                **description,
                "plots": plots,
                "config": {
                    "enabled": bool(cfg.get("enabled", False)),
                    "params": instance_params,
                    "symbols": cfg.get("symbols", []),
                    "allocation_pct": cfg.get("allocation_pct", 10.0),
                    "stop_loss_pct": cfg.get("stop_loss_pct"),
                    "take_profit_pct": cfg.get("take_profit_pct"),
                    "updated_at": cfg.get("updated_at"),
                },
                "effective_stop_loss_pct": cfg.get("stop_loss_pct")
                if cfg.get("stop_loss_pct") is not None
                else (cls.default_stop_loss_pct if cls.default_stop_loss_pct is not None else risk.default_stop_loss_pct),
                "effective_take_profit_pct": cfg.get("take_profit_pct")
                if cfg.get("take_profit_pct") is not None
                else (cls.default_take_profit_pct if cls.default_take_profit_pct is not None else risk.default_take_profit_pct),
            }
        )
    return {"strategies": items}


@router.put("/strategies/{key}")
def update_strategy(
    key: Annotated[str, Path(pattern=STRATEGY_PATTERN)], body: StrategyConfigUpdate, services: ServicesDep
) -> dict[str, Any]:
    cls = STRATEGIES.get(key)
    if cls is None:
        raise HTTPException(status_code=404, detail="Unknown strategy.")
    current = services.repo.list_strategy_configs().get(key) or {
        "enabled": False,
        "params": cls.default_params(),
        "symbols": [],
        "allocation_pct": 10.0,
        "stop_loss_pct": None,
        "take_profit_pct": None,
    }
    updated = dict(current)
    fields = body.model_fields_set
    if "enabled" in fields and body.enabled is not None:
        updated["enabled"] = body.enabled
    if "params" in fields and body.params is not None:
        try:
            updated["params"] = cls.validate_params({**current["params"], **body.params})
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if "symbols" in fields and body.symbols is not None:
        known = set(services.store.symbols())
        unknown = [s for s in body.symbols if s not in known]
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown instrument(s): {', '.join(unknown)}.")
        updated["symbols"] = sorted(set(body.symbols))
    if "allocation_pct" in fields and body.allocation_pct is not None:
        updated["allocation_pct"] = body.allocation_pct
    if "stop_loss_pct" in fields:
        updated["stop_loss_pct"] = body.stop_loss_pct
    if "take_profit_pct" in fields:
        updated["take_profit_pct"] = body.take_profit_pct
    services.repo.upsert_strategy_config(key, updated)
    services.simulator.reload_strategies()
    log.info(
        f"Strategy '{cls.name}' updated: enabled={updated['enabled']}, params={updated['params']}, "
        f"instruments={updated['symbols']}, allocation={updated['allocation_pct']}%. Applies from the next bar.",
        strategy=key,
    )
    return {"key": key, "config": updated}


@router.get("/strategies/performance")
def strategy_performance(services: ServicesDep) -> dict[str, Any]:
    return {"strategies": services.analytics.strategy_performance()}


@router.get("/signals")
def list_signals(
    services: ServicesDep,
    strategy: Annotated[str | None, Query(pattern=STRATEGY_PATTERN)] = None,
    symbol: Annotated[str | None, Query(pattern=SYMBOL_PATTERN)] = None,
    outcome: Literal["order_created", "rejected", "ignored"] | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> dict[str, Any]:
    rows = services.repo.list_signals(strategy=strategy, symbol=symbol, outcome=outcome, limit=limit, offset=offset)
    for row in rows:
        row["time_iso"] = ts_to_iso(row["ts"])
    return {"signals": rows, "total": services.repo.count_signals(strategy, symbol, outcome)}
