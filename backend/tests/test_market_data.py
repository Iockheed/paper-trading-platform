"""Data validation, resampling, synthetic data and the fault-injecting replay feed."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.engine.models import Bar
from app.market_data.feed import FaultSettings, ReplayFeed, fault_for
from app.market_data.store import MarketDataStore, resample
from app.market_data.synthetic import SPECS, generate
from app.market_data.validation import DataValidationError, normalize_ohlcv, validate_bar
from tests.conftest import HOUR, T0, make_frame, random_walk
from tests.conftest import instrument as info


def test_normalize_drops_invalid_rows_and_reports_them() -> None:
    raw = pd.DataFrame(
        {
            "Date": ["2024-01-01T00:00:00Z", "2024-01-01T01:00:00Z", "not a date", "2024-01-01T03:00:00Z",
                     "2024-01-01T04:00:00Z", "2024-01-01T05:00:00Z", "2024-01-01T02:00:00Z", "2024-01-01T01:00:00Z"],
            "Open": [10, 11, 12, "x", -1, 10, 12, 11],
            "High": [11, 12, 13, 14, 12, 9, 13, 12],
            "Low": [9, 10, 11, 12, 10, 8, 11, 10],
            "Close": [10.5, 11.5, 12.5, 13, 11, 8.5, 12.5, 11.5],
        }
    )
    clean, report = normalize_ohlcv(raw)
    assert report.rows_in == 8
    assert report.dropped_bad_timestamp == 1
    assert report.dropped_non_numeric == 1
    assert report.dropped_non_positive == 1
    assert report.dropped_inconsistent_ohlc == 1  # high 9 < open 10
    assert report.dropped_duplicates == 1  # second 01:00 row
    assert report.reordered
    assert clean["ts"].is_monotonic_increasing and clean["ts"].is_unique
    assert list(clean.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert (clean["volume"] == 0).all()
    assert len(clean) == 3
    assert report.inferred_timeframe_seconds == HOUR


def test_normalize_accepts_epoch_milliseconds_and_numeric_strings() -> None:
    ms = pd.DataFrame({"timestamp": [T0 * 1000, (T0 + HOUR) * 1000], "open": [1, 2], "high": [2, 3], "low": [1, 2], "close": [2, 3]})
    clean, _ = normalize_ohlcv(ms)
    assert clean["ts"].tolist() == [T0, T0 + HOUR]
    as_text = ms.astype(str)
    clean_text, _ = normalize_ohlcv(as_text)
    assert clean_text["ts"].tolist() == [T0, T0 + HOUR]


@pytest.mark.parametrize(
    "frame",
    [
        pd.DataFrame(),
        pd.DataFrame({"timestamp": [1], "open": [1], "high": [1], "low": [1]}),
        pd.DataFrame({"timestamp": ["x"], "open": [1], "high": [1], "low": [1], "close": [1]}),
    ],
)
def test_normalize_rejects_unusable_data(frame: pd.DataFrame) -> None:
    with pytest.raises(DataValidationError):
        normalize_ohlcv(frame)


def test_validate_bar() -> None:
    assert validate_bar(Bar(T0, 10, 11, 9, 10.5, 100)) is None
    assert "non-finite" in (validate_bar(Bar(T0, 10, 11, 9, float("nan"), 100)) or "")
    assert "non-positive" in (validate_bar(Bar(T0, -1, 11, 9, 10, 100)) or "")
    assert "inconsistent" in (validate_bar(Bar(T0, 10, 9, 11, 10, 100)) or "")
    assert "negative volume" in (validate_bar(Bar(T0, 10, 11, 9, 10, -5)) or "")


def test_resample_to_four_hours() -> None:
    frame = make_frame([1, 2, 3, 4, 5, 6, 7, 8], start=T0)
    out = resample(frame, 4 * HOUR)
    assert len(out) == 2
    first = out.iloc[0]
    assert first["ts"] == T0 and first["open"] == frame["open"].iat[0] and first["close"] == 4
    assert first["high"] == frame["high"].iloc[:4].max() and first["low"] == frame["low"].iloc[:4].min()
    assert first["volume"] == 4000


def test_store_history_never_returns_future_bars() -> None:
    store = MarketDataStore()
    store.load_frame(info(), make_frame(random_walk(50)))
    cut = T0 + 10 * HOUR
    history = store.history("AAA", cut)
    assert len(history) == 11 and history["ts"].max() == cut
    assert store.last_close_until("AAA", T0 - 1) is None


def test_synthetic_data_is_deterministic_and_valid() -> None:
    spec = SPECS[0]
    a, b = generate(spec), generate(spec)
    pd.testing.assert_frame_equal(a, b)
    clean, report = normalize_ohlcv(a.rename(columns={"ts": "timestamp"}) if "ts" in a.columns else a)
    assert report.dropped_total == 0 and len(clean) == len(a)


def _feed(faults: FaultSettings, n: int = 300) -> tuple[ReplayFeed, MarketDataStore]:
    store = MarketDataStore()
    store.load_frame(info("AAA"), make_frame(random_walk(n, seed=1)))
    store.load_frame(info("BBB"), make_frame(random_walk(n, seed=2)))
    return ReplayFeed(store, ["AAA", "BBB"], faults), store


def test_feed_without_faults_delivers_everything() -> None:
    feed, _ = _feed(FaultSettings())
    delivered = sum(len(feed.deliver(T0 + i * HOUR).bars) for i in range(300))
    assert delivered == 600
    assert all(s["status"] == "ok" for s in feed.snapshot())


def test_feed_faults_are_deterministic_and_handled() -> None:
    faults = FaultSettings(missing_pct=5, delayed_pct=5, invalid_pct=5, seed=7, stale_after=2)
    assert [fault_for(faults, "AAA", T0 + i) for i in range(200)] == [fault_for(faults, "AAA", T0 + i) for i in range(200)]
    feed, _ = _feed(faults)
    seen: dict[str, list[int]] = {"AAA": [], "BBB": []}
    for i in range(300):
        delivery = feed.deliver(T0 + i * HOUR)
        for symbol, b in delivery.bars:
            assert validate_bar(b) is None, "an invalid bar was delivered to the engine"
            seen[symbol].append(b.ts)
    for symbol, stamps in seen.items():
        assert stamps == sorted(stamps), "bars must be delivered in order (late out-of-order bars are discarded)"
        state = feed.states[symbol]
        assert state.bars_missing > 0 and state.bars_invalid > 0 and state.bars_delayed > 0
        assert state.bars_received + state.bars_missing + state.bars_invalid + state.bars_discarded == 300
    # Strategies only ever see bars that were actually received.
    mask = feed.received_mask("AAA", T0, T0 + 299 * HOUR)
    expected = np.array([fault_for(faults, "AAA", T0 + i * HOUR) not in ("missing", "invalid") for i in range(300)])
    assert np.array_equal(mask, expected)


def test_feed_marks_symbol_stale_after_consecutive_missing_bars() -> None:
    faults = FaultSettings(missing_pct=100, seed=1, stale_after=3)
    feed, _ = _feed(faults, n=10)
    for i in range(2):
        feed.deliver(T0 + i * HOUR)
    assert feed.states["AAA"].status == "degraded"
    feed.deliver(T0 + 2 * HOUR)
    assert feed.stale_symbols() == {"AAA", "BBB"}
