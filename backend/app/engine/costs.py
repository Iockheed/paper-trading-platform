"""Transaction cost model: commissions, bid/ask spread and slippage."""

from __future__ import annotations

from dataclasses import dataclass

from app.engine.models import Side
from app.settings_schema import CostSettings


@dataclass(frozen=True, slots=True)
class CostModel:
    """Costs applied to every simulated fill.

    Bar prices are treated as mid prices. Orders that cross the spread (market orders,
    triggered stops) pay half the spread plus adverse slippage. Limit orders fill at their
    limit (or a better opening price) with no slippage. Commission applies to every fill.
    """

    commission_pct: float = 0.05
    commission_fixed: float = 0.0
    spread_bps: float = 2.0
    slippage_bps: float = 3.0

    @classmethod
    def from_settings(cls, settings: CostSettings) -> CostModel:
        return cls(
            commission_pct=settings.commission_pct,
            commission_fixed=settings.commission_fixed,
            spread_bps=settings.spread_bps,
            slippage_bps=settings.slippage_bps,
        )

    @property
    def half_spread_fraction(self) -> float:
        return self.spread_bps / 2.0 / 10_000.0

    @property
    def slippage_fraction(self) -> float:
        return self.slippage_bps / 10_000.0

    def commission(self, notional: float) -> float:
        return self.commission_fixed + abs(notional) * self.commission_pct / 100.0

    def aggressive_price(self, side: Side, base_price: float) -> tuple[float, float, float]:
        """Price for an order that crosses the spread.

        Returns ``(fill_price, spread_cost_per_unit, slippage_cost_per_unit)``.
        """
        spread = base_price * self.half_spread_fraction
        slippage = base_price * self.slippage_fraction
        if side is Side.BUY:
            return base_price + spread + slippage, spread, slippage
        return base_price - spread - slippage, spread, slippage

    def estimated_buy_cost(self, quantity: float, reference_price: float) -> float:
        price, _, _ = self.aggressive_price(Side.BUY, reference_price)
        notional = quantity * price
        return notional + self.commission(notional)
