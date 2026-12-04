"""Order matching against OHLC bars.

Execution rules (chosen to avoid optimistic or look-ahead fills):

* Orders are only eligible on bars that open *after* the bar on which they were created.
  A signal computed on the close of bar ``t`` can therefore fill at the open of ``t+1``
  at the earliest - never at the close of the bar that produced it.
* Market orders fill at the bar open, plus half the spread and slippage.
* Buy limits fill if the bar opens at/below the limit (at the open) or trades strictly
  below it (at the limit). Sell limits mirror this. No slippage is applied to limits.
* Buy stops trigger if the bar opens at/above the stop (fill at the open: gap risk) or
  trades through it (fill at the stop), then pay spread and slippage. Sell stops mirror.
* Stop-loss and take-profit brackets: if a bar's range touches both levels and the open
  did not already gap through one of them, the stop-loss is assumed to fill first
  (the conservative choice, since intrabar order is unknown).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.engine.costs import CostModel
from app.engine.models import Bar, Order, OrderType, Position, Side


@dataclass(frozen=True, slots=True)
class Execution:
    price: float
    base_price: float
    spread_per_unit: float
    slippage_per_unit: float
    trigger: str


def _aggressive(side: Side, base: float, costs: CostModel, trigger: str) -> Execution:
    price, spread, slip = costs.aggressive_price(side, base)
    return Execution(price=price, base_price=base, spread_per_unit=spread, slippage_per_unit=slip, trigger=trigger)


def _passive(base: float, trigger: str) -> Execution:
    return Execution(price=base, base_price=base, spread_per_unit=0.0, slippage_per_unit=0.0, trigger=trigger)


def match_order(order: Order, bar: Bar, costs: CostModel) -> Execution | None:
    """Return the execution for ``order`` on ``bar``, or ``None`` if it does not fill."""
    if order.order_type is OrderType.MARKET:
        return _aggressive(order.side, bar.open, costs, "market_open")

    if order.order_type is OrderType.LIMIT:
        limit = order.limit_price
        if limit is None:
            return None
        if order.side is Side.BUY:
            if bar.open <= limit:
                return _passive(bar.open, "limit_open")
            if bar.low < limit:
                return _passive(limit, "limit")
            return None
        if bar.open >= limit:
            return _passive(bar.open, "limit_open")
        if bar.high > limit:
            return _passive(limit, "limit")
        return None

    if order.order_type is OrderType.STOP:
        stop = order.stop_price
        if stop is None:
            return None
        if order.side is Side.BUY:
            if bar.open >= stop:
                return _aggressive(Side.BUY, bar.open, costs, "stop_gap")
            if bar.high >= stop:
                return _aggressive(Side.BUY, stop, costs, "stop")
            return None
        if bar.open <= stop:
            return _aggressive(Side.SELL, bar.open, costs, "stop_gap")
        if bar.low <= stop:
            return _aggressive(Side.SELL, stop, costs, "stop")
        return None

    return None  # pragma: no cover - exhaustive


def check_brackets(position: Position, bar: Bar, costs: CostModel) -> tuple[Execution, str] | None:
    """Evaluate a long position's stop-loss / take-profit against ``bar``.

    Returns ``(execution, reason)`` where reason is ``stop_loss`` or ``take_profit``.
    """
    sl = position.stop_loss
    tp = position.take_profit
    # Gaps at the open are resolved first: the open is the first tradable price.
    if sl is not None and bar.open <= sl:
        return _aggressive(Side.SELL, bar.open, costs, "stop_loss_gap"), "stop_loss"
    if tp is not None and bar.open >= tp:
        return _passive(bar.open, "take_profit_gap"), "take_profit"
    sl_hit = sl is not None and bar.low <= sl
    tp_hit = tp is not None and bar.high > tp
    if sl_hit:
        # Conservative: when both are inside the range, assume the stop filled first.
        return _aggressive(Side.SELL, sl, costs, "stop_loss"), "stop_loss"  # type: ignore[arg-type]
    if tp_hit:
        return _passive(tp, "take_profit"), "take_profit"  # type: ignore[arg-type]
    return None
