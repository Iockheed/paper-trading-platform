"""Account overview, equity curve, positions and simulated order management."""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Query, Response, status

from app.api.deps import ServicesDep
from app.api.schemas import ORDER_ID_PATTERN, SYMBOL_PATTERN, ClosePositionRequest, OrderRequest
from app.core.timeutil import ts_to_iso
from app.engine.simulator import NotFoundError, SimulationError

router = APIRouter(prefix="/api", tags=["trading"])


def _order_view(order: dict[str, Any]) -> dict[str, Any]:
    return {
        **order,
        "created_iso": ts_to_iso(order.get("created_ts")),
        "filled_iso": ts_to_iso(order.get("filled_ts")),
    }


@router.get("/overview")
def overview(services: ServicesDep) -> dict[str, Any]:
    return services.analytics.overview()


@router.get("/equity")
def equity_curve(services: ServicesDep, max_points: Annotated[int, Query(ge=10, le=10_000)] = 1500) -> dict[str, Any]:
    account = services.simulator.account_snapshot()
    return {"initial_balance": account["initial_balance"], "points": services.analytics.equity_curve(max_points)}


@router.get("/positions")
def positions(services: ServicesDep) -> dict[str, Any]:
    snapshot = services.simulator.account_snapshot()
    return {"positions": snapshot["positions"], "cash": snapshot["cash"], "equity": snapshot["equity"]}


@router.get("/orders")
def list_orders(
    services: ServicesDep,
    order_status: Annotated[Literal["pending", "filled", "cancelled", "rejected", "all"], Query(alias="status")] = "all",
    symbol: Annotated[str | None, Query(pattern=SYMBOL_PATTERN)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> dict[str, Any]:
    status_filter = None if order_status == "all" else order_status
    rows = services.repo.list_orders(status=status_filter, symbol=symbol, limit=limit, offset=offset)
    return {"orders": [_order_view(r) for r in rows], "total": services.repo.count_orders(status_filter, symbol)}


@router.post("/orders", status_code=status.HTTP_201_CREATED)
def place_order(request: OrderRequest, services: ServicesDep, response: Response) -> dict[str, Any]:
    order, duplicate = services.simulator.place_order(
        client_order_id=request.client_order_id,
        symbol=request.symbol,
        side=request.side,
        order_type=request.order_type,
        quantity=request.quantity,
        limit_price=request.limit_price,
        stop_price=request.stop_price,
        stop_loss_pct=request.stop_loss_pct,
        take_profit_pct=request.take_profit_pct,
    )
    if duplicate:
        response.status_code = status.HTTP_200_OK
    return {"order": _order_view(order.to_dict()), "duplicate": duplicate}


@router.delete("/orders/{order_id}")
def cancel_order(
    services: ServicesDep, order_id: Annotated[str, Path(pattern=ORDER_ID_PATTERN)]
) -> dict[str, Any]:
    order = services.simulator.cancel_order(order_id)
    return {"order": _order_view(order.to_dict())}


@router.post("/positions/close", status_code=status.HTTP_201_CREATED)
def close_position(request: ClosePositionRequest, services: ServicesDep, response: Response) -> dict[str, Any]:
    order, duplicate = services.simulator.close_position(request.symbol, request.strategy, request.client_order_id)
    if duplicate:
        response.status_code = status.HTTP_200_OK
    return {"order": _order_view(order.to_dict()), "duplicate": duplicate}


@router.post("/positions/close-all")
def close_all_positions(services: ServicesDep) -> dict[str, Any]:
    snapshot = services.simulator.account_snapshot()
    results: list[dict[str, Any]] = []
    for pos in snapshot["positions"]:
        try:
            order, _ = services.simulator.close_position(pos["symbol"], pos["strategy"], f"closeall-{uuid.uuid4().hex}")
            results.append({"symbol": pos["symbol"], "strategy": pos["strategy"], "status": order.status.value, "reason": order.reject_reason})
        except (SimulationError, NotFoundError) as exc:
            results.append({"symbol": pos["symbol"], "strategy": pos["strategy"], "status": "skipped", "reason": str(exc)})
    return {"results": results}
