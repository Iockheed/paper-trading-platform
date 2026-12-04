"""Strategy interface, parameter validation, and look-ahead / repainting guarantees."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.strategies.base import Strategy
from app.strategies.registry import STRATEGIES, create_strategy
from tests.conftest import make_frame, random_walk


@pytest.fixture(scope="module")
def frame() -> pd.DataFrame:
    # Long enough for every indicator to warm up and produce many signals.
    return make_frame(random_walk(700, seed=11, vol=0.015))


def _signal_strategies() -> list[str]:
    return list(STRATEGIES)


def test_registry_contains_required_strategies() -> None:
    assert set(STRATEGIES) == {"ema_crossover", "rsi_reversion", "macd_momentum", "bollinger_reversion", "buy_and_hold"}
    for cls in STRATEGIES.values():
        info = cls.describe()
        assert info["name"] and info["summary"] and info["methodology"]
        assert info["pine_strategy_file"].endswith(".pine")
        assert info["pine_indicator_file"].endswith(".pine")


@pytest.mark.parametrize("key", _signal_strategies())
def test_no_lookahead_truncated_equals_full(key: str, frame: pd.DataFrame) -> None:
    """Signals and indicators at bar t computed on data[:t+1] equal those computed on all data."""
    strategy = create_strategy(key)
    full = strategy.compute(frame)
    for t in range(strategy.warmup_bars, len(frame), 13):
        truncated = strategy.compute(frame.iloc[: t + 1])
        assert int(truncated["signal"].iat[-1]) == int(full["signal"].iat[t]), f"{key} repaints at bar {t}"
        for column in full.columns:
            a, b = truncated[column].iat[-1], full[column].iat[t]
            assert (pd.isna(a) and pd.isna(b)) or a == pytest.approx(b, rel=1e-9, abs=1e-12), column


@pytest.mark.parametrize("key", _signal_strategies())
def test_future_data_cannot_change_past_signals(key: str, frame: pd.DataFrame) -> None:
    """Perturbing bars after t must leave every signal up to t unchanged (no look-ahead)."""
    strategy = create_strategy(key)
    original = strategy.compute(frame)["signal"].to_numpy()
    cut = 450
    tampered = frame.copy()
    rng = np.random.default_rng(99)
    factor = np.exp(rng.normal(0, 0.05, len(frame) - cut))
    for col in ("open", "high", "low", "close"):
        tampered.loc[cut:, col] = tampered.loc[cut:, col].to_numpy() * factor
    changed = strategy.compute(tampered)["signal"].to_numpy()
    assert np.array_equal(original[:cut], changed[:cut])


@pytest.mark.parametrize("key", ["ema_crossover", "rsi_reversion", "macd_momentum", "bollinger_reversion"])
def test_signals_have_explanations_and_alternate(key: str, frame: pd.DataFrame) -> None:
    strategy = create_strategy(key)
    ind = strategy.compute(frame)
    idx = np.flatnonzero(ind["signal"].to_numpy() != 0)
    assert idx.size > 0, f"{key} produced no signals on the test series"
    for i in idx:
        text = strategy.explain(ind, int(i), frame)
        assert isinstance(text, str) and len(text) > 20
    # No signal may appear during the indicator warm-up period.
    assert not ind["signal"].iloc[: strategy.warmup_bars - 2].any()


def test_buy_and_hold_is_level_based(frame: pd.DataFrame) -> None:
    strategy = create_strategy("buy_and_hold")
    assert strategy.signal_mode == "level"
    assert (strategy.compute(frame)["signal"] == 1).all()
    assert strategy.default_stop_loss_pct == 0.0


def test_parameter_validation() -> None:
    with pytest.raises(ValueError, match="smaller"):
        create_strategy("ema_crossover", {"fast": 30, "slow": 20})
    with pytest.raises(ValueError, match="Unknown parameter"):
        create_strategy("ema_crossover", {"window": 5})
    with pytest.raises(ValueError, match="between"):
        create_strategy("rsi_reversion", {"length": 1})
    with pytest.raises(ValueError, match="integer"):
        create_strategy("macd_momentum", {"fast": 3.5})
    with pytest.raises(ValueError, match="number"):
        create_strategy("bollinger_reversion", {"mult": True})
    with pytest.raises(ValueError, match="below"):
        create_strategy("rsi_reversion", {"oversold": 50, "overbought": 50})
    strategy = create_strategy("bollinger_reversion", {"length": 30, "mult": 2.5})
    assert strategy.params == {"length": 30, "mult": 2.5}


def test_custom_strategy_can_extend_interface(frame: pd.DataFrame) -> None:
    class Momentum(Strategy):
        key = "test_momentum"
        name = "Test momentum"
        summary = "test"
        methodology = "test"

        @property
        def warmup_bars(self) -> int:
            return 2

        def compute(self, df: pd.DataFrame) -> pd.DataFrame:
            out = pd.DataFrame(index=df.index)
            change = df["close"].diff()
            out["signal"] = np.where(change > 0, 1, np.where(change < 0, -1, 0)).astype(np.int8)
            return out

        def explain(self, ind: pd.DataFrame, i: int, df: pd.DataFrame) -> str:
            return "close changed"

    result = Momentum().compute(frame)
    assert set(np.unique(result["signal"])) <= {-1, 0, 1}
