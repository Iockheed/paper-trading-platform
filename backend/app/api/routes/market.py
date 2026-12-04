"""Instruments, candles, strategy indicator overlays, trade markers and feed status.

Chart data is only ever served up to the simulation cursor, so the dashboard never
reveals "future" bars that the simulated strategies have not seen yet.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

import numpy as np
from fastapi import APIRouter, File, Form, HTTPException, Path, Query, UploadFile

from app.api.deps import ServicesDep
from app.api.schemas import STRATEGY_PATTERN, SYMBOL_PATTERN, InstrumentUpdate
from app.core.timeutil import TIMEFRAMES, bucket_start
from app.engine.simulator import SimStatus
from app.market_data.store import resample
from app.services.instruments import ASSET_CLASSES
from app.strategies.registry import STRATEGIES

router = APIRouter(prefix="/api", tags=["market"])

ChartTimeframe = Literal["1h", "4h", "1D", "1W"]
SymbolPath = Annotated[str, Path(pattern=SYMBOL_PATTERN)]
ALLOWED_UPLOAD_TYPES = {"text/csv", "application/vnd.ms-excel", "application/octet-stream", "text/plain", "application/csv"}


def _require_symbol(services: ServicesDep, symbol: str) -> None:
    if not services.store.has(symbol):
        raise HTTPException(status_code=404, detail=f"Unknown or unloaded instrument '{symbol}'.")


def _timeframe_seconds(services: ServicesDep, symbol: str, timeframe: str) -> int:
    base = services.store.info(symbol).timeframe_seconds
    tf = TIMEFRAMES[timeframe]
    if tf < base:
        raise HTTPException(status_code=422, detail=f"Timeframe {timeframe} is finer than the data ({services.store.info(symbol).timeframe}).")
    return tf


def _finite_points(times: np.ndarray, values: np.ndarray) -> list[dict[str, float]]:
    mask = np.isfinite(values)
    return [{"time": int(t), "value": float(v)} for t, v in zip(times[mask].tolist(), values[mask].tolist(), strict=True)]


@router.get("/instruments")
def list_instruments(services: ServicesDep) -> dict[str, Any]:
    return {"instruments": services.instruments.describe(), "asset_classes": list(ASSET_CLASSES)}


@router.put("/instruments/{symbol}")
def update_instrument(symbol: SymbolPath, body: InstrumentUpdate, services: ServicesDep) -> dict[str, Any]:
    known = {i.symbol for i in services.repo.list_instruments()}
    if symbol not in known:
        raise HTTPException(status_code=404, detail="Unknown instrument.")
    if services.simulator.status is SimStatus.RUNNING:
        raise HTTPException(status_code=409, detail="Pause the simulation before enabling or disabling instruments.")
    if not body.enabled:
        snapshot = services.simulator.account_snapshot()
        if any(p["symbol"] == symbol for p in snapshot["positions"]) or any(o["symbol"] == symbol for o in snapshot["pending_orders"]):
            raise HTTPException(status_code=409, detail="Close positions and cancel pending orders for this instrument first.")
    if body.enabled and not services.store.has(symbol):
        raise HTTPException(status_code=409, detail="This instrument's data could not be loaded; see System Logs.")
    services.repo.set_instrument_enabled(symbol, body.enabled)
    services.simulator.reload_instruments()
    return {"symbol": symbol, "enabled": body.enabled}


@router.post("/instruments/upload", status_code=201)
async def upload_instrument(
    services: ServicesDep,
    file: Annotated[UploadFile, File()],
    symbol: Annotated[str, Form(pattern=SYMBOL_PATTERN)],
    name: Annotated[str, Form(max_length=80)] = "",
    asset_class: Annotated[str, Form(max_length=20)] = "other",
    qty_step: Annotated[float, Form(gt=0, le=1_000_000)] = 1.0,
) -> dict[str, Any]:
    filename = (file.filename or "").lower()
    if not filename.endswith(".csv"):
        raise HTTPException(status_code=422, detail="Only .csv files are accepted.")
    if file.content_type and file.content_type.split(";")[0].strip() not in ALLOWED_UPLOAD_TYPES:
        raise HTTPException(status_code=415, detail=f"Unsupported content type '{file.content_type}'.")
    limit = services.config.max_upload_mb * 1024 * 1024
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(status_code=413, detail=f"File exceeds the {services.config.max_upload_mb} MB limit.")
    if symbol in services.simulator.symbols:
        raise HTTPException(status_code=409, detail="Disable this instrument before replacing its data.")
    info, report = services.instruments.upload(
        symbol=symbol, name=name, asset_class=asset_class, qty_step=qty_step, content=content
    )
    return {"instrument": info.to_dict(), "validation": report.to_dict()}


@router.delete("/instruments/{symbol}")
def delete_instrument(symbol: SymbolPath, services: ServicesDep) -> dict[str, Any]:
    if symbol in services.simulator.symbols:
        raise HTTPException(status_code=409, detail="Disable this instrument before deleting it.")
    try:
        services.instruments.delete(symbol)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Unknown instrument.") from exc
    return {"deleted": symbol}


@router.get("/market/status")
def market_status(services: ServicesDep) -> dict[str, Any]:
    return services.simulator.feed_status()


@router.get("/market/{symbol}/candles")
def candles(
    symbol: SymbolPath,
    services: ServicesDep,
    timeframe: ChartTimeframe = "1h",
    limit: Annotated[int, Query(ge=10, le=20_000)] = 2000,
) -> dict[str, Any]:
    _require_symbol(services, symbol)
    tf = _timeframe_seconds(services, symbol, timeframe)
    until = services.simulator.visible_until()
    frame = services.simulator.history_view(symbol, until)
    if tf > services.store.info(symbol).timeframe_seconds:
        frame = resample(frame, tf)
    frame = frame.iloc[-limit:]
    bars = [
        {"time": t, "open": o, "high": h, "low": lo, "close": c, "volume": v}
        for t, o, h, lo, c, v in zip(
            frame["ts"].tolist(),
            frame["open"].tolist(),
            frame["high"].tolist(),
            frame["low"].tolist(),
            frame["close"].tolist(),
            frame["volume"].tolist(),
            strict=True,
        )
    ]
    info = services.store.info(symbol)
    return {
        "symbol": symbol,
        "name": info.name,
        "timeframe": timeframe,
        "base_timeframe": info.timeframe,
        "qty_step": info.qty_step,
        "visible_until": until,
        "bars": bars,
    }


@router.get("/market/{symbol}/indicators")
def indicators(
    symbol: SymbolPath,
    services: ServicesDep,
    strategy: Annotated[str, Query(pattern=STRATEGY_PATTERN)],
    timeframe: ChartTimeframe = "1h",
    limit: Annotated[int, Query(ge=10, le=20_000)] = 2000,
) -> dict[str, Any]:
    _require_symbol(services, symbol)
    cls = STRATEGIES.get(strategy)
    if cls is None:
        raise HTTPException(status_code=404, detail="Unknown strategy.")
    tf = _timeframe_seconds(services, symbol, timeframe)
    config = services.repo.list_strategy_configs().get(strategy)
    try:
        instance = cls(config["params"] if config else None)
    except ValueError:
        instance = cls()
    history = services.simulator.history_view(symbol, services.simulator.visible_until())
    if len(history) < 2:
        return {"strategy": strategy, "name": cls.name, "plots": [], "levels": [], "signals": []}
    ind = instance.compute(history)
    times = history["ts"].to_numpy(dtype=np.int64)
    if tf > services.store.info(symbol).timeframe_seconds:
        # Sample each indicator at the close of every higher-timeframe bucket (value known at that time).
        buckets = bucket_start(times, tf)
        last_in_bucket = np.flatnonzero(np.append(np.diff(buckets) != 0, True))
        ind = ind.iloc[last_in_bucket]
        times = buckets[last_in_bucket]
    if len(times) > limit:
        ind = ind.iloc[-limit:]
        times = times[-limit:]
    plots = []
    for plot in instance.plots():
        values = ind[plot.column].to_numpy(dtype=float)
        plots.append(
            {"column": plot.column, "label": plot.label, "pane": plot.pane, "kind": plot.kind, "color": plot.color,
             "data": _finite_points(times, values)}
        )
    signal_values = ind["signal"].to_numpy()
    if instance.signal_mode == "level":
        signals: list[dict[str, Any]] = []
    else:
        idx = np.flatnonzero(signal_values != 0)
        signals = [{"time": int(times[i]), "action": "buy" if signal_values[i] > 0 else "sell"} for i in idx]
    return {
        "strategy": strategy,
        "name": cls.name,
        "params": instance.params,
        "plots": plots,
        "levels": [{"value": v, "label": label} for v, label in instance.levels()],
        "signals": signals,
    }


@router.get("/market/{symbol}/markers")
def markers(symbol: SymbolPath, services: ServicesDep, timeframe: ChartTimeframe = "1h") -> dict[str, Any]:
    _require_symbol(services, symbol)
    tf = _timeframe_seconds(services, symbol, timeframe)
    fills = services.repo.fills_for_symbol(symbol, services.simulator.visible_until())
    base = services.store.info(symbol).timeframe_seconds
    result = []
    for f in fills:
        t = int(bucket_start(np.array([f["ts"]]), tf)[0]) if tf > base else int(f["ts"])
        result.append(
            {
                "time": t,
                "side": f["side"],
                "price": f["price"],
                "quantity": f["quantity"],
                "strategy": f["strategy"],
                "reason": f["reason"],
            }
        )
    return {"symbol": symbol, "markers": result}
