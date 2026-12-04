"""Strategy interface.

A strategy is a pure, stateless function of closed-bar history:

* ``compute(df)`` returns indicator columns plus an int8 ``signal`` column
  (``1`` = enter long, ``-1`` = exit long, ``0`` = nothing) aligned with ``df``.
* Signals at row ``t`` may only use rows ``<= t`` (causality). Orders created from a
  signal at ``t`` are filled by the engine at the open of a later bar.
* ``explain(ind, i, df)`` returns a human-readable explanation for the signal at row ``i``.

Position state (whether a strategy is already long) is handled by the engine, which
keeps strategies simple and makes them impossible to "repaint".
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, ClassVar, Literal

import pandas as pd


@dataclass(frozen=True, slots=True)
class ParamSpec:
    name: str
    label: str
    kind: Literal["int", "float"]
    default: float
    minimum: float
    maximum: float
    step: float
    description: str

    def coerce(self, value: Any) -> int | float:
        if isinstance(value, bool):
            raise ValueError(f"'{self.name}' must be a number.")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"'{self.name}' must be a number.") from exc
        if not math.isfinite(number):
            raise ValueError(f"'{self.name}' must be finite.")
        if self.kind == "int":
            if abs(number - round(number)) > 1e-9:
                raise ValueError(f"'{self.name}' must be an integer.")
            number = int(round(number))
        if number < self.minimum or number > self.maximum:
            raise ValueError(f"'{self.name}' must be between {self.minimum:g} and {self.maximum:g}.")
        return number


@dataclass(frozen=True, slots=True)
class PlotSpec:
    column: str
    label: str
    pane: Literal["price", "lower"]
    kind: Literal["line", "histogram"]
    color: str


class Strategy(ABC):
    key: ClassVar[str]
    name: ClassVar[str]
    summary: ClassVar[str]
    methodology: ClassVar[str]
    params_spec: ClassVar[tuple[ParamSpec, ...]] = ()
    signal_mode: ClassVar[Literal["event", "level"]] = "event"
    # ``None`` inherits the global risk default; ``0`` disables the bracket for this strategy.
    default_stop_loss_pct: ClassVar[float | None] = None
    default_take_profit_pct: ClassVar[float | None] = None
    pine_strategy_file: ClassVar[str] = ""
    pine_indicator_file: ClassVar[str] = ""

    def __init__(self, params: Mapping[str, Any] | None = None) -> None:
        self.params: dict[str, int | float] = self.validate_params(params or {})

    # ------------------------------------------------------------------ parameters
    @classmethod
    def default_params(cls) -> dict[str, int | float]:
        return {p.name: (int(p.default) if p.kind == "int" else float(p.default)) for p in cls.params_spec}

    @classmethod
    def validate_params(cls, params: Mapping[str, Any]) -> dict[str, int | float]:
        known = {p.name: p for p in cls.params_spec}
        unknown = set(params) - set(known)
        if unknown:
            raise ValueError(f"Unknown parameter(s) for {cls.name}: {', '.join(sorted(unknown))}.")
        values = cls.default_params()
        for name, value in params.items():
            values[name] = known[name].coerce(value)
        cls.check_relations(values)
        return values

    @classmethod
    def check_relations(cls, params: dict[str, int | float]) -> None:
        """Override to validate relationships between parameters."""

    # ------------------------------------------------------------------ behaviour
    @property
    @abstractmethod
    def warmup_bars(self) -> int:
        """Bars required before the first valid signal."""

    @abstractmethod
    def compute(self, df: pd.DataFrame) -> pd.DataFrame:
        """Return indicator columns and an int8 ``signal`` column aligned with ``df``."""

    @abstractmethod
    def explain(self, ind: pd.DataFrame, i: int, df: pd.DataFrame) -> str:
        """Explain the signal at row ``i``."""

    def plots(self) -> list[PlotSpec]:
        return []

    def levels(self) -> list[tuple[float, str]]:
        """Horizontal reference levels for the lower pane (e.g. RSI 30/70)."""
        return []

    # ------------------------------------------------------------------ description
    @classmethod
    def describe(cls) -> dict[str, Any]:
        return {
            "key": cls.key,
            "name": cls.name,
            "summary": cls.summary,
            "methodology": cls.methodology,
            "signal_mode": cls.signal_mode,
            "params_spec": [asdict(p) for p in cls.params_spec],
            "default_params": cls.default_params(),
            "default_stop_loss_pct": cls.default_stop_loss_pct,
            "default_take_profit_pct": cls.default_take_profit_pct,
            "pine_strategy_file": cls.pine_strategy_file,
            "pine_indicator_file": cls.pine_indicator_file,
        }


def fmt(value: float) -> str:
    """Compact price formatting for explanations."""
    if not math.isfinite(value):
        return "n/a"
    if abs(value) >= 1000:
        return f"{value:,.2f}"
    if abs(value) >= 1:
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return f"{value:.6f}".rstrip("0").rstrip(".")
