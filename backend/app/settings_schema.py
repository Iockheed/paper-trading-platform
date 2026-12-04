"""Validated runtime settings (persisted in the ``app_settings`` table, editable from the UI)."""

from __future__ import annotations

import re
from datetime import date
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class SimulationSettings(_Section):
    initial_balance: float = Field(10_000.0, ge=100, le=100_000_000, allow_inf_nan=False)
    seconds_per_bar: float = Field(1.0, ge=0.05, le=30, allow_inf_nan=False)
    start_date: date | None = None
    fault_missing_pct: float = Field(0.0, ge=0, le=50, allow_inf_nan=False)
    fault_delayed_pct: float = Field(0.0, ge=0, le=50, allow_inf_nan=False)
    fault_invalid_pct: float = Field(0.0, ge=0, le=50, allow_inf_nan=False)
    fault_seed: int = Field(42, ge=0, le=2_147_483_647)
    stale_after_bars: int = Field(3, ge=1, le=100)

    @model_validator(mode="after")
    def _faults_total(self) -> SimulationSettings:
        if self.fault_missing_pct + self.fault_delayed_pct + self.fault_invalid_pct > 60:
            raise ValueError("Combined fault injection probability must not exceed 60%.")
        return self


class CostSettings(_Section):
    commission_pct: float = Field(0.05, ge=0, le=5, allow_inf_nan=False)
    commission_fixed: float = Field(0.0, ge=0, le=1_000, allow_inf_nan=False)
    spread_bps: float = Field(2.0, ge=0, le=500, allow_inf_nan=False)
    slippage_bps: float = Field(3.0, ge=0, le=500, allow_inf_nan=False)


class RiskSettings(_Section):
    max_position_pct: float = Field(25.0, gt=0, le=1000, allow_inf_nan=False)
    max_position_value: float = Field(0.0, ge=0, le=1e12, allow_inf_nan=False)
    max_open_positions: int = Field(8, ge=1, le=500)
    default_stop_loss_pct: float = Field(5.0, ge=0, le=95, allow_inf_nan=False)
    default_take_profit_pct: float = Field(10.0, ge=0, le=1000, allow_inf_nan=False)
    max_daily_loss_pct: float = Field(5.0, ge=0, le=100, allow_inf_nan=False)
    max_drawdown_pct: float = Field(25.0, ge=0, le=100, allow_inf_nan=False)
    max_orders_per_day: int = Field(100, ge=0, le=1_000_000)
    min_order_value: float = Field(10.0, ge=0, le=1e12, allow_inf_nan=False)
    max_order_value: float = Field(0.0, ge=0, le=1e12, allow_inf_nan=False)
    allow_leverage: bool = False
    max_leverage: float = Field(1.0, ge=1, le=10, allow_inf_nan=False)
    session_enabled: bool = False
    session_start: str = "14:00"
    session_end: str = "21:00"
    session_days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])
    session_timezone: str = "UTC"

    @field_validator("session_start", "session_end")
    @classmethod
    def _hhmm(cls, value: str) -> str:
        if not _HHMM.match(value):
            raise ValueError("Time must use 24h HH:MM format.")
        return value

    @field_validator("session_days")
    @classmethod
    def _days(cls, value: list[int]) -> list[int]:
        if not value:
            raise ValueError("Select at least one trading day.")
        if any(d < 0 or d > 6 for d in value):
            raise ValueError("Days must be between 0 (Monday) and 6 (Sunday).")
        return sorted(set(value))

    @field_validator("session_timezone")
    @classmethod
    def _tz(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Unknown time zone '{value}'.") from exc
        return value

    @property
    def effective_leverage(self) -> float:
        return self.max_leverage if self.allow_leverage else 1.0

    @classmethod
    def permissive(cls) -> RiskSettings:
        """Only mechanical constraints (cash account, no shorting); no discretionary limits."""
        return cls(
            max_position_pct=100.0,
            max_open_positions=500,
            default_stop_loss_pct=0.0,
            default_take_profit_pct=0.0,
            max_daily_loss_pct=0.0,
            max_drawdown_pct=0.0,
            max_orders_per_day=0,
            min_order_value=0.0,
        )


class UiSettings(_Section):
    theme: Literal["charcoal", "midnight", "light"] = "charcoal"
    density: Literal["comfortable", "compact"] = "comfortable"
    reduce_motion: bool = False
    default_symbol: str | None = Field(None, pattern=r"^[A-Z0-9][A-Z0-9._\-]{0,19}$")
    default_timeframe: Literal["1h", "4h", "1D", "1W"] = "1h"


SECTIONS: dict[str, type[_Section]] = {
    "simulation": SimulationSettings,
    "costs": CostSettings,
    "risk": RiskSettings,
    "ui": UiSettings,
}
