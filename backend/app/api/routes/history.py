"""Transaction history, closed trades and CSV export."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Query
from fastapi.responses import StreamingResponse

from app.api.deps import ServicesDep
from app.api.schemas import STRATEGY_PATTERN, SYMBOL_PATTERN
from app.core.timeutil import date_to_ts, ts_to_iso
from app.db.repositories import TransactionFilters

router = APIRouter(prefix="/api", tags=["history"])

EXPORT_COLUMNS = [
    ("id", "transaction_id"),
    ("ts", "simulated_time_utc"),
    ("symbol", "symbol"),
    ("strategy", "strategy"),
    ("side", "side"),
    ("order_type", "order_type"),
    ("source", "source"),
    ("quantity", "quantity"),
    ("price", "price"),
    ("notional", "notional"),
    ("commission", "commission"),
    ("spread_cost", "spread_cost"),
    ("slippage_cost", "slippage_cost"),
    ("realized_pnl", "realized_pnl_gross"),
    ("cash_after", "cash_after"),
    ("position_after", "position_after"),
    ("order_id", "order_id"),
    ("reason", "reason"),
    ("created_at", "recorded_at_utc"),
]


def _filters(
    search: str | None, symbol: str | None, strategy: str | None, side: str | None, start: date | None, end: date | None
) -> TransactionFilters:
    return TransactionFilters(
        search=search.strip() if search and search.strip() else None,
        symbol=symbol,
        strategy=strategy,
        side=side,
        start_ts=date_to_ts(start) if start else None,
        end_ts=date_to_ts(end) + 86_399 if end else None,
    )


def _csv_safe(value: Any) -> Any:
    """Neutralize spreadsheet formula injection in text cells."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


SearchQ = Annotated[str | None, Query(max_length=100)]
SymbolQ = Annotated[str | None, Query(pattern=SYMBOL_PATTERN)]
StrategyQ = Annotated[str | None, Query(pattern=STRATEGY_PATTERN)]
SideQ = Literal["buy", "sell"] | None


@router.get("/transactions")
def list_transactions(
    services: ServicesDep,
    search: SearchQ = None,
    symbol: SymbolQ = None,
    strategy: StrategyQ = None,
    side: SideQ = None,
    start: date | None = None,
    end: date | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
) -> dict[str, Any]:
    filters = _filters(search, symbol, strategy, side, start, end)
    rows = services.repo.list_transactions(filters, limit=limit, offset=offset)
    for row in rows:
        row["time_iso"] = ts_to_iso(row["ts"])
    return {"transactions": rows, "total": services.repo.count_transactions(filters), "limit": limit, "offset": offset}


@router.get("/transactions/export.csv")
def export_transactions(
    services: ServicesDep,
    search: SearchQ = None,
    symbol: SymbolQ = None,
    strategy: StrategyQ = None,
    side: SideQ = None,
    start: date | None = None,
    end: date | None = None,
) -> StreamingResponse:
    filters = _filters(search, symbol, strategy, side, start, end)
    rows = services.repo.list_transactions(filters, limit=200_000, offset=0)

    def generate() -> Iterator[str]:
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow([header for _, header in EXPORT_COLUMNS])
        for row in rows:
            values = []
            for key, _ in EXPORT_COLUMNS:
                value = ts_to_iso(row[key]) if key == "ts" else row.get(key)
                values.append(_csv_safe(value))
            writer.writerow(values)
            if buffer.tell() > 64_000:
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate(0)
        yield buffer.getvalue()

    return StreamingResponse(
        generate(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="simulated_transactions.csv"'},
    )


@router.get("/transactions/{transaction_id}")
def transaction_detail(
    transaction_id: Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")], services: ServicesDep
) -> dict[str, Any]:
    tx = services.repo.get_transaction(transaction_id)
    if tx is None:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    order = services.repo.get_order(tx["order_id"])
    signal = services.repo.get_signal(order.signal_id) if order and order.signal_id else None
    tx["time_iso"] = ts_to_iso(tx["ts"])
    order_dict = order.to_dict() if order else None
    if order_dict:
        order_dict["created_iso"] = ts_to_iso(order_dict["created_ts"])
        order_dict["filled_iso"] = ts_to_iso(order_dict["filled_ts"])
    if signal:
        signal["time_iso"] = ts_to_iso(signal["ts"])
    return {"transaction": tx, "order": order_dict, "signal": signal}


@router.get("/trades")
def list_trades(
    services: ServicesDep,
    strategy: StrategyQ = None,
    symbol: SymbolQ = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 500,
    offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
) -> dict[str, Any]:
    rows = services.repo.list_trades(strategy=strategy, symbol=symbol, limit=limit, offset=offset)
    for row in rows:
        row["entry_iso"] = ts_to_iso(row["entry_ts"])
        row["exit_iso"] = ts_to_iso(row["exit_ts"])
    return {"trades": rows}
