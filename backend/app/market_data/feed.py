"""Historical replay feed with deterministic fault injection.

The live paper-trading simulator consumes bars from this feed one timeline step at a
time. To exercise robustness, the feed can (optionally) inject three kinds of faults:

* **missing** bars are never delivered,
* **delayed** bars arrive one step late (and are discarded if a newer bar for the same
  instrument has already been processed),
* **invalid** bars are corrupted and must be rejected by validation.

Fault decisions are a deterministic hash of ``(seed, symbol, ts)`` so that a restarted
simulator reconstructs exactly which bars were (not) received.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from app.core.timeutil import ts_to_iso
from app.engine.models import Bar
from app.market_data.store import MarketDataStore
from app.market_data.validation import validate_bar


@dataclass(frozen=True, slots=True)
class FaultSettings:
    missing_pct: float = 0.0
    delayed_pct: float = 0.0
    invalid_pct: float = 0.0
    seed: int = 42
    stale_after: int = 3

    @property
    def active(self) -> bool:
        return (self.missing_pct + self.delayed_pct + self.invalid_pct) > 0


@dataclass
class SymbolFeedState:
    symbol: str
    end_ts: int
    status: str = "waiting"
    last_bar_ts: int | None = None
    bars_received: int = 0
    bars_invalid: int = 0
    bars_missing: int = 0
    bars_delayed: int = 0
    bars_discarded: int = 0
    consecutive_missing: int = 0
    last_issue: str | None = None
    last_issue_ts: int | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["last_bar_iso"] = ts_to_iso(self.last_bar_ts)
        data["last_issue_iso"] = ts_to_iso(self.last_issue_ts)
        return data


@dataclass
class Delivery:
    bars: list[tuple[str, Bar]] = field(default_factory=list)
    issues: list[tuple[str, str, str]] = field(default_factory=list)  # (level, symbol, message)


def fault_for(settings: FaultSettings, symbol: str, ts: int) -> str | None:
    if not settings.active:
        return None
    digest = hashlib.blake2b(f"{settings.seed}:{symbol}:{ts}".encode(), digest_size=8).digest()
    u = int.from_bytes(digest, "big") / 2**64 * 100
    if u < settings.missing_pct:
        return "missing"
    if u < settings.missing_pct + settings.delayed_pct:
        return "delayed"
    if u < settings.missing_pct + settings.delayed_pct + settings.invalid_pct:
        return "invalid"
    return None


def _corrupt(bar: Bar, ts: int) -> Bar:
    variant = ts % 3
    if variant == 0:
        return Bar(bar.ts, bar.open, bar.low * 0.98, bar.high * 1.02, bar.close, bar.volume)  # high < low
    if variant == 1:
        return Bar(bar.ts, bar.open, bar.high, bar.low, float("nan"), bar.volume)
    return Bar(bar.ts, -abs(bar.open), bar.high, bar.low, bar.close, bar.volume)


class ReplayFeed:
    def __init__(self, store: MarketDataStore, symbols: list[str], faults: FaultSettings) -> None:
        self._store = store
        self.symbols = list(symbols)
        self.faults = faults
        self._delayed: dict[str, list[Bar]] = {}
        self.states: dict[str, SymbolFeedState] = {
            s: SymbolFeedState(symbol=s, end_ts=store.range(s)[1]) for s in self.symbols
        }

    def received_mask(self, symbol: str, replay_start_ts: int, upto_ts: int) -> np.ndarray:
        """Boolean mask over the symbol's bars: which bars a strategy may see (were received)."""
        ts = self._store.timestamps(symbol)
        mask = np.ones(ts.shape[0], dtype=bool)
        if not self.faults.active:
            return mask
        lo = int(np.searchsorted(ts, replay_start_ts, side="left"))
        hi = int(np.searchsorted(ts, upto_ts, side="right"))
        for i in range(lo, hi):
            if fault_for(self.faults, symbol, int(ts[i])) in ("missing", "invalid"):
                mask[i] = False
        return mask

    def deliver(self, ts: int) -> Delivery:
        delivery = Delivery()
        for symbol in self.symbols:
            state = self.states[symbol]
            for late in self._delayed.pop(symbol, []):
                if state.last_bar_ts is not None and late.ts <= state.last_bar_ts:
                    state.bars_discarded += 1
                    self._issue(delivery, state, "WARNING", f"Discarded out-of-order late bar {ts_to_iso(late.ts)}", ts)
                    continue
                self._accept(delivery, state, late)
                self._issue(delivery, state, "INFO", f"Late bar {ts_to_iso(late.ts)} delivered one step late", ts)

            index = self._store.index_of(symbol, ts)
            if index is None:
                if ts > state.end_ts:
                    state.status = "ended"
                continue
            bar = self._store.bar_at(symbol, index)
            fault = fault_for(self.faults, symbol, ts)
            if fault == "missing":
                state.bars_missing += 1
                state.consecutive_missing += 1
                self._issue(delivery, state, "WARNING", f"Bar {ts_to_iso(ts)} missing from feed", ts)
                self._update_status(state)
                continue
            if fault == "delayed":
                state.bars_delayed += 1
                self._delayed.setdefault(symbol, []).append(bar)
                self._issue(delivery, state, "INFO", f"Bar {ts_to_iso(ts)} delayed", ts)
                state.status = "delayed"
                continue
            if fault == "invalid":
                bar = _corrupt(bar, ts)
            reason = validate_bar(bar)
            if reason is not None:
                state.bars_invalid += 1
                state.consecutive_missing += 1
                self._issue(delivery, state, "WARNING", f"Rejected invalid bar {ts_to_iso(ts)}: {reason}", ts)
                self._update_status(state)
                continue
            self._accept(delivery, state, bar)

        delivery.bars.sort(key=lambda item: (item[1].ts, item[0]))
        return delivery

    def _accept(self, delivery: Delivery, state: SymbolFeedState, bar: Bar) -> None:
        delivery.bars.append((state.symbol, bar))
        state.bars_received += 1
        state.last_bar_ts = bar.ts
        state.consecutive_missing = 0
        self._update_status(state)

    def _issue(self, delivery: Delivery, state: SymbolFeedState, level: str, message: str, ts: int) -> None:
        state.last_issue = message
        state.last_issue_ts = ts
        delivery.issues.append((level, state.symbol, f"{state.symbol}: {message}"))

    def _update_status(self, state: SymbolFeedState) -> None:
        if state.consecutive_missing >= self.faults.stale_after:
            state.status = "stale"
        elif state.consecutive_missing > 0:
            state.status = "degraded"
        else:
            state.status = "ok"

    def stale_symbols(self) -> set[str]:
        return {s for s, st in self.states.items() if st.status == "stale"}

    def snapshot(self) -> list[dict[str, Any]]:
        return [self.states[s].to_dict() for s in self.symbols]
