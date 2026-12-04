"""Strictly validated request models. Unknown fields are rejected (``extra='forbid'``)."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.engine.models import OrderType, Side

SYMBOL_PATTERN = r"^[A-Z0-9][A-Z0-9._\-]{0,19}$"
STRATEGY_PATTERN = r"^[a-z][a-z0-9_]{1,39}$"
ORDER_ID_PATTERN = r"^[a-f0-9]{32}$"

Symbol = Annotated[str, StringConstraints(pattern=SYMBOL_PATTERN)]
StrategyKey = Annotated[str, StringConstraints(pattern=STRATEGY_PATTERN)]
ClientOrderId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_\-]{8,64}$")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OrderRequest(StrictModel):
    client_order_id: ClientOrderId
    symbol: Symbol
    side: Side
    order_type: OrderType = OrderType.MARKET
    quantity: float = Field(gt=0, le=1e9, allow_inf_nan=False)
    limit_price: float | None = Field(default=None, gt=0, le=1e12, allow_inf_nan=False)
    stop_price: float | None = Field(default=None, gt=0, le=1e12, allow_inf_nan=False)
    stop_loss_pct: float | None = Field(default=None, ge=0, le=95, allow_inf_nan=False)
    take_profit_pct: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)

    @model_validator(mode="after")
    def _prices_match_type(self) -> OrderRequest:
        if self.order_type is OrderType.LIMIT and self.limit_price is None:
            raise ValueError("limit_price is required for limit orders.")
        if self.order_type is OrderType.STOP and self.stop_price is None:
            raise ValueError("stop_price is required for stop orders.")
        if self.order_type is OrderType.MARKET and (self.limit_price is not None or self.stop_price is not None):
            raise ValueError("Market orders must not include limit_price or stop_price.")
        if self.order_type is OrderType.LIMIT and self.stop_price is not None:
            raise ValueError("Limit orders must not include stop_price.")
        if self.order_type is OrderType.STOP and self.limit_price is not None:
            raise ValueError("Stop orders must not include limit_price.")
        return self


class ClosePositionRequest(StrictModel):
    client_order_id: ClientOrderId
    symbol: Symbol
    strategy: StrategyKey


class StrategyConfigUpdate(StrictModel):
    enabled: bool | None = None
    params: dict[Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")], float] | None = Field(default=None, max_length=20)
    symbols: list[Symbol] | None = Field(default=None, max_length=50)
    allocation_pct: float | None = Field(default=None, gt=0, le=100, allow_inf_nan=False)
    # Explicit null means "inherit the default"; omit the field to leave it unchanged.
    stop_loss_pct: float | None = Field(default=None, ge=0, le=95, allow_inf_nan=False)
    take_profit_pct: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)


class ResetRequest(StrictModel):
    confirm: Literal["RESET"]
    initial_balance: float | None = Field(default=None, ge=100, le=100_000_000, allow_inf_nan=False)


class EmergencyStopRequest(StrictModel):
    reason: str | None = Field(default=None, max_length=200)


class ConfirmRequest(StrictModel):
    confirm: Literal["CONFIRM"]


class InstrumentUpdate(StrictModel):
    enabled: bool


class BacktestStrategySpec(StrictModel):
    key: StrategyKey
    params: dict[Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")], float] | None = Field(default=None, max_length=20)
    allocation_pct: float = Field(default=10.0, gt=0, le=100, allow_inf_nan=False)
    stop_loss_pct: float | None = Field(default=None, ge=0, le=95, allow_inf_nan=False)
    take_profit_pct: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)


class BacktestRequest(StrictModel):
    name: str | None = Field(default=None, max_length=80)
    symbols: list[Symbol] = Field(min_length=1, max_length=10)
    strategies: list[BacktestStrategySpec] = Field(min_length=1, max_length=10)
    start_date: date
    end_date: date
    initial_balance: float = Field(default=10_000.0, ge=100, le=100_000_000, allow_inf_nan=False)
    commission_pct: float = Field(default=0.05, ge=0, le=5, allow_inf_nan=False)
    commission_fixed: float = Field(default=0.0, ge=0, le=1_000, allow_inf_nan=False)
    spread_bps: float = Field(default=2.0, ge=0, le=500, allow_inf_nan=False)
    slippage_bps: float = Field(default=3.0, ge=0, le=500, allow_inf_nan=False)
    apply_risk_rules: bool = True
    oos_pct: float = Field(default=30.0, ge=0, le=80, allow_inf_nan=False)

    @model_validator(mode="after")
    def _check(self) -> BacktestRequest:
        if self.end_date <= self.start_date:
            raise ValueError("end_date must be after start_date.")
        if len(set(self.symbols)) != len(self.symbols):
            raise ValueError("Instruments must be unique.")
        if len({s.key for s in self.strategies}) != len(self.strategies):
            raise ValueError("Each strategy may only be selected once.")
        return self
