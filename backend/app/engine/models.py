"""Domain objects of the simulation engine."""

from __future__ import annotations

import math
import uuid
from dataclasses import asdict, dataclass, fields
from enum import Enum, StrEnum
from typing import Any

EPSILON = 1e-9
MANUAL_STRATEGY = "manual"


def new_id() -> str:
    return uuid.uuid4().hex


def floor_to_step(quantity: float, step: float) -> float:
    """Round a quantity down to the instrument's lot size."""
    if step <= 0 or not math.isfinite(quantity) or quantity <= 0:
        return 0.0
    units = math.floor(quantity / step + 1e-9)
    decimals = max(0, -math.floor(math.log10(step))) if step < 1 else 0
    return round(units * step, decimals + 2)


def is_multiple_of_step(quantity: float, step: float) -> bool:
    if step <= 0:
        return False
    units = quantity / step
    return abs(units - round(units)) < 1e-6


class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"


class OrderType(StrEnum):
    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"


class OrderStatus(StrEnum):
    PENDING = "pending"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


class OrderSource(StrEnum):
    STRATEGY = "strategy"
    MANUAL = "manual"
    RISK = "risk"


class SignalOutcome(StrEnum):
    ORDER_CREATED = "order_created"
    REJECTED = "rejected"
    IGNORED = "ignored"


def _plain(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


class _Record:
    """Mixin providing dict conversion for dataclass records."""

    def to_dict(self) -> dict[str, Any]:
        return {k: _plain(v) for k, v in asdict(self).items()}  # type: ignore[call-overload]

    @classmethod
    def column_names(cls) -> list[str]:
        return [f.name for f in fields(cls)]  # type: ignore[arg-type]


@dataclass(slots=True)
class Bar:
    ts: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass(slots=True)
class Order(_Record):
    id: str
    client_order_id: str
    symbol: str
    strategy: str
    source: OrderSource
    side: Side
    order_type: OrderType
    quantity: float
    created_ts: int
    created_at: str
    limit_price: float | None = None
    stop_price: float | None = None
    stop_loss_pct: float | None = None
    take_profit_pct: float | None = None
    status: OrderStatus = OrderStatus.PENDING
    filled_ts: int | None = None
    fill_price: float | None = None
    filled_quantity: float | None = None
    commission: float = 0.0
    reason: str = ""
    reject_reason: str | None = None
    reject_rule: str | None = None
    signal_id: str | None = None
    updated_at: str = ""

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> Order:
        data = {name: row[name] for name in cls.column_names()}
        data["source"] = OrderSource(data["source"])
        data["side"] = Side(data["side"])
        data["order_type"] = OrderType(data["order_type"])
        data["status"] = OrderStatus(data["status"])
        return cls(**data)


@dataclass(slots=True)
class Fill(_Record):
    id: str
    order_id: str
    symbol: str
    strategy: str
    side: Side
    quantity: float
    price: float
    notional: float
    commission: float
    spread_cost: float
    slippage_cost: float
    realized_pnl: float
    cash_after: float
    position_after: float
    ts: int
    created_at: str
    reason: str = ""


@dataclass(slots=True)
class Position(_Record):
    symbol: str
    strategy: str
    quantity: float
    avg_price: float
    opened_ts: int
    last_price: float
    stop_loss: float | None = None
    take_profit: float | None = None
    trade_realized: float = 0.0
    trade_commission: float = 0.0
    entry_qty: float = 0.0
    entry_value: float = 0.0
    exit_qty: float = 0.0
    exit_value: float = 0.0

    @property
    def market_value(self) -> float:
        return self.quantity * self.last_price

    @property
    def cost_basis(self) -> float:
        return self.quantity * self.avg_price

    @property
    def unrealized_pnl(self) -> float:
        return self.quantity * (self.last_price - self.avg_price)

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> Position:
        return cls(**{name: row[name] for name in cls.column_names()})


@dataclass(slots=True)
class Trade(_Record):
    """A completed round trip (flat -> long -> flat)."""

    id: str
    symbol: str
    strategy: str
    quantity: float
    entry_price: float
    exit_price: float
    entry_ts: int
    exit_ts: int
    gross_pnl: float
    commission: float
    net_pnl: float
    return_pct: float
    exit_reason: str


@dataclass(slots=True)
class Signal(_Record):
    id: str
    ts: int
    symbol: str
    strategy: str
    action: Side
    price: float
    explanation: str
    outcome: SignalOutcome
    outcome_detail: str | None
    order_id: str | None
    created_at: str


@dataclass(slots=True)
class EquityPoint(_Record):
    ts: int
    equity: float
    cash: float
    positions_value: float
    realized_pnl: float
    unrealized_pnl: float
    drawdown_pct: float
