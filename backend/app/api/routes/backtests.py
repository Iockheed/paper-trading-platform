"""Backtest execution and history."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path
from starlette.concurrency import run_in_threadpool

from app.api.deps import ServicesDep
from app.api.schemas import BacktestRequest
from app.core.logging import get_logger
from app.engine.backtest import BacktestInput, BacktestStrategyInput
from app.engine.costs import CostModel
from app.strategies.registry import STRATEGIES

router = APIRouter(prefix="/api/backtests", tags=["backtests"])
log = get_logger("backtest")


@router.post("", status_code=201)
async def run_backtest(request: BacktestRequest, services: ServicesDep) -> dict[str, Any]:
    if services.backtest_lock.locked():
        raise HTTPException(status_code=409, detail="A backtest is already running. Please wait for it to finish.")
    risk = services.settings.risk()
    strategies = []
    for spec in request.strategies:
        cls = STRATEGIES.get(spec.key)
        if cls is None:
            raise HTTPException(status_code=422, detail=f"Unknown strategy '{spec.key}'.")
        try:
            params = cls.validate_params(spec.params or {})
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"{cls.name}: {exc}") from exc
        sl = spec.stop_loss_pct
        if sl is None:
            sl = cls.default_stop_loss_pct if cls.default_stop_loss_pct is not None else risk.default_stop_loss_pct
        tp = spec.take_profit_pct
        if tp is None:
            tp = cls.default_take_profit_pct if cls.default_take_profit_pct is not None else risk.default_take_profit_pct
        if not request.apply_risk_rules and spec.stop_loss_pct is None and cls.default_stop_loss_pct is None:
            sl = 0.0
        if not request.apply_risk_rules and spec.take_profit_pct is None and cls.default_take_profit_pct is None:
            tp = 0.0
        strategies.append(BacktestStrategyInput(spec.key, params, spec.allocation_pct, sl, tp))

    name = (request.name or "").strip() or " + ".join(STRATEGIES[s.key].name for s in request.strategies)
    spec_input = BacktestInput(
        name=name,
        symbols=request.symbols,
        strategies=strategies,
        start_date=request.start_date,
        end_date=request.end_date,
        initial_balance=request.initial_balance,
        costs=CostModel(
            commission_pct=request.commission_pct,
            commission_fixed=request.commission_fixed,
            spread_bps=request.spread_bps,
            slippage_bps=request.slippage_bps,
        ),
        risk=risk,
        apply_risk_rules=request.apply_risk_rules,
        oos_pct=request.oos_pct,
    )
    async with services.backtest_lock:
        result = await run_in_threadpool(services.backtester.run, spec_input)
    backtest_id = uuid.uuid4().hex
    config = request.model_dump(mode="json")
    config["resolved_strategies"] = [
        {"key": s.key, "params": s.params, "allocation_pct": s.allocation_pct, "stop_loss_pct": s.stop_loss_pct, "take_profit_pct": s.take_profit_pct}
        for s in strategies
    ]
    config["risk_settings"] = risk.model_dump(mode="json") if request.apply_risk_rules else None
    services.repo.save_backtest(backtest_id, name, config, result["metrics"], {k: v for k, v in result.items() if k != "metrics"})
    m = result["metrics"]
    log.info(
        f"Backtest '{name}' finished in {result['duration_ms']:.0f} ms: return {m['total_return_pct']}%, "
        f"benchmark {m['benchmark_return_pct']}%, {m['trades']} trades, max drawdown {m['max_drawdown_pct']}%.",
        backtest_id=backtest_id,
    )
    return {"id": backtest_id, "name": name, "config": config, **result}


@router.get("")
def list_backtests(services: ServicesDep) -> dict[str, Any]:
    return {"backtests": services.repo.list_backtests()}


@router.get("/{backtest_id}")
def get_backtest(backtest_id: Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")], services: ServicesDep) -> dict[str, Any]:
    result = services.repo.get_backtest(backtest_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Backtest not found.")
    return result


@router.delete("/{backtest_id}")
def delete_backtest(backtest_id: Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")], services: ServicesDep) -> dict[str, Any]:
    if not services.repo.delete_backtest(backtest_id):
        raise HTTPException(status_code=404, detail="Backtest not found.")
    return {"deleted": backtest_id}
