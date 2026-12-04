"""Educational example strategies. Each has an equivalent Pine Script v6 file in ``/pine``.

These are textbook rules used to teach mechanics (signals, execution, costs, risk).
They are not recommendations and no profitability is implied or expected.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.strategies import indicators as ta
from app.strategies.base import ParamSpec, PlotSpec, Strategy, fmt


class EmaCrossover(Strategy):
    key = "ema_crossover"
    name = "EMA Crossover"
    summary = "Trend-following: long when the fast EMA crosses above the slow EMA, exit on the opposite cross."
    methodology = (
        "Computes two exponential moving averages of the close (Pine ta.ema). A bullish crossover "
        "(fast crosses above slow on a closed bar) opens a long position at the next bar's open; a bearish "
        "crossunder closes it. Crossovers lag price, so the rule tends to whipsaw in sideways markets."
    )
    params_spec = (
        ParamSpec("fast", "Fast EMA length", "int", 12, 2, 200, 1, "Bars in the fast exponential moving average."),
        ParamSpec("slow", "Slow EMA length", "int", 26, 3, 400, 1, "Bars in the slow exponential moving average."),
    )
    pine_strategy_file = "strategies/ema_crossover_strategy.pine"
    pine_indicator_file = "indicators/ema_crossover_signals.pine"

    @classmethod
    def check_relations(cls, params: dict[str, int | float]) -> None:
        if params["fast"] >= params["slow"]:
            raise ValueError("Fast EMA length must be smaller than slow EMA length.")

    @property
    def warmup_bars(self) -> int:
        return int(self.params["slow"]) + 1

    def compute(self, df: pd.DataFrame) -> pd.DataFrame:
        close = df["close"]
        out = pd.DataFrame(index=df.index)
        out["ema_fast"] = ta.ema(close, int(self.params["fast"]))
        out["ema_slow"] = ta.ema(close, int(self.params["slow"]))
        out["signal"] = ta.signal_column(
            ta.crossover(out["ema_fast"], out["ema_slow"]), ta.crossunder(out["ema_fast"], out["ema_slow"])
        )
        return out

    def explain(self, ind: pd.DataFrame, i: int, df: pd.DataFrame) -> str:
        fast, slow = int(self.params["fast"]), int(self.params["slow"])
        f, s, c = ind["ema_fast"].iat[i], ind["ema_slow"].iat[i], df["close"].iat[i]
        if ind["signal"].iat[i] > 0:
            return f"EMA({fast}) crossed above EMA({slow}) ({fmt(f)} > {fmt(s)}) at close {fmt(c)}: bullish trend signal."
        return f"EMA({fast}) crossed below EMA({slow}) ({fmt(f)} < {fmt(s)}) at close {fmt(c)}: trend exit."

    def plots(self) -> list[PlotSpec]:
        fast, slow = int(self.params["fast"]), int(self.params["slow"])
        return [
            PlotSpec("ema_fast", f"EMA {fast}", "price", "line", "series-1"),
            PlotSpec("ema_slow", f"EMA {slow}", "price", "line", "series-2"),
        ]


class RsiReversion(Strategy):
    key = "rsi_reversion"
    name = "RSI Mean Reversion"
    summary = "Mean reversion: long when RSI crosses back above the oversold level, exit when it crosses above overbought."
    methodology = (
        "Uses Wilder's Relative Strength Index (Pine ta.rsi). Entry when RSI crosses up through the oversold "
        "threshold on a closed bar (momentum turning up from an extreme); exit when RSI crosses above the overbought "
        "threshold. Strong trends can keep RSI pinned at extremes, so stops matter."
    )
    params_spec = (
        ParamSpec("length", "RSI length", "int", 14, 2, 100, 1, "Lookback for Wilder's RSI."),
        ParamSpec("oversold", "Oversold level", "float", 30, 5, 50, 1, "Entry threshold (cross above)."),
        ParamSpec("overbought", "Overbought level", "float", 70, 50, 95, 1, "Exit threshold (cross above)."),
    )
    pine_strategy_file = "strategies/rsi_reversion_strategy.pine"
    pine_indicator_file = "indicators/rsi_reversion_signals.pine"

    @classmethod
    def check_relations(cls, params: dict[str, int | float]) -> None:
        if params["oversold"] >= params["overbought"]:
            raise ValueError("Oversold level must be below the overbought level.")

    @property
    def warmup_bars(self) -> int:
        return int(self.params["length"]) + 2

    def compute(self, df: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame(index=df.index)
        out["rsi"] = ta.rsi(df["close"], int(self.params["length"]))
        out["signal"] = ta.signal_column(
            ta.crossover(out["rsi"], float(self.params["oversold"])),
            ta.crossover(out["rsi"], float(self.params["overbought"])),
        )
        return out

    def explain(self, ind: pd.DataFrame, i: int, df: pd.DataFrame) -> str:
        length = int(self.params["length"])
        value, prev = ind["rsi"].iat[i], ind["rsi"].iat[i - 1] if i > 0 else np.nan
        if ind["signal"].iat[i] > 0:
            return (
                f"RSI({length}) crossed above oversold {self.params['oversold']:g} "
                f"({prev:.1f} -> {value:.1f}) at close {fmt(df['close'].iat[i])}: potential rebound."
            )
        return (
            f"RSI({length}) crossed above overbought {self.params['overbought']:g} "
            f"({prev:.1f} -> {value:.1f}) at close {fmt(df['close'].iat[i])}: take mean-reversion exit."
        )

    def plots(self) -> list[PlotSpec]:
        return [PlotSpec("rsi", f"RSI {int(self.params['length'])}", "lower", "line", "series-1")]

    def levels(self) -> list[tuple[float, str]]:
        return [(float(self.params["oversold"]), "Oversold"), (float(self.params["overbought"]), "Overbought")]


class MacdMomentum(Strategy):
    key = "macd_momentum"
    name = "MACD Signal Cross"
    summary = "Momentum: long when the MACD line crosses above its signal line, exit on the cross below."
    methodology = (
        "MACD = EMA(fast) - EMA(slow) of the close; the signal line is an EMA of MACD (Pine ta.macd). "
        "A bullish MACD/signal crossover on a closed bar opens a long; a bearish crossunder exits. "
        "Frequent crosses in choppy markets generate costs, which the simulator charges on every fill."
    )
    params_spec = (
        ParamSpec("fast", "Fast length", "int", 12, 2, 100, 1, "Fast EMA length."),
        ParamSpec("slow", "Slow length", "int", 26, 3, 200, 1, "Slow EMA length."),
        ParamSpec("signal", "Signal length", "int", 9, 2, 100, 1, "EMA length of the signal line."),
    )
    pine_strategy_file = "strategies/macd_momentum_strategy.pine"
    pine_indicator_file = "indicators/macd_momentum_signals.pine"

    @classmethod
    def check_relations(cls, params: dict[str, int | float]) -> None:
        if params["fast"] >= params["slow"]:
            raise ValueError("Fast length must be smaller than slow length.")

    @property
    def warmup_bars(self) -> int:
        return int(self.params["slow"]) + int(self.params["signal"]) + 1

    def compute(self, df: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame(index=df.index)
        line, signal, hist = ta.macd(
            df["close"], int(self.params["fast"]), int(self.params["slow"]), int(self.params["signal"])
        )
        out["macd"], out["macd_signal"], out["macd_hist"] = line, signal, hist
        out["signal"] = ta.signal_column(ta.crossover(line, signal), ta.crossunder(line, signal))
        return out

    def explain(self, ind: pd.DataFrame, i: int, df: pd.DataFrame) -> str:
        m, s = ind["macd"].iat[i], ind["macd_signal"].iat[i]
        if ind["signal"].iat[i] > 0:
            return f"MACD crossed above its signal line ({fmt(m)} > {fmt(s)}): bullish momentum."
        return f"MACD crossed below its signal line ({fmt(m)} < {fmt(s)}): momentum fading, exit."

    def plots(self) -> list[PlotSpec]:
        return [
            PlotSpec("macd", "MACD", "lower", "line", "series-1"),
            PlotSpec("macd_signal", "Signal", "lower", "line", "series-2"),
            PlotSpec("macd_hist", "Histogram", "lower", "histogram", "series-3"),
        ]

    def levels(self) -> list[tuple[float, str]]:
        return [(0.0, "Zero")]


class BollingerReversion(Strategy):
    key = "bollinger_reversion"
    name = "Bollinger Band Reversion"
    summary = "Mean reversion: long when price closes back above the lower band, exit when it crosses the middle band."
    methodology = (
        "Bollinger Bands = SMA(length) +/- mult x population standard deviation (Pine ta.bb). A close that "
        "crosses back above the lower band after trading below it opens a long; a cross above the middle band "
        "(the mean) exits. Bands widen in volatile markets, and breakdowns can continue, so stops matter."
    )
    params_spec = (
        ParamSpec("length", "Length", "int", 20, 5, 200, 1, "Bars in the moving average and deviation."),
        ParamSpec("mult", "Std-dev multiplier", "float", 2.0, 0.5, 4.0, 0.1, "Band width in standard deviations."),
    )
    pine_strategy_file = "strategies/bollinger_reversion_strategy.pine"
    pine_indicator_file = "indicators/bollinger_reversion_signals.pine"

    @property
    def warmup_bars(self) -> int:
        return int(self.params["length"]) + 1

    def compute(self, df: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame(index=df.index)
        basis, upper, lower = ta.bollinger(df["close"], int(self.params["length"]), float(self.params["mult"]))
        out["bb_basis"], out["bb_upper"], out["bb_lower"] = basis, upper, lower
        close = df["close"]
        out["signal"] = ta.signal_column(ta.crossover(close, lower), ta.crossover(close, basis))
        return out

    def explain(self, ind: pd.DataFrame, i: int, df: pd.DataFrame) -> str:
        c = df["close"].iat[i]
        if ind["signal"].iat[i] > 0:
            return f"Close {fmt(c)} crossed back above the lower band {fmt(ind['bb_lower'].iat[i])}: oversold rebound."
        return f"Close {fmt(c)} crossed above the middle band {fmt(ind['bb_basis'].iat[i])}: mean reached, exit."

    def plots(self) -> list[PlotSpec]:
        return [
            PlotSpec("bb_upper", "Upper band", "price", "line", "series-2"),
            PlotSpec("bb_basis", "Basis", "price", "line", "series-1"),
            PlotSpec("bb_lower", "Lower band", "price", "line", "series-2"),
        ]


class BuyAndHold(Strategy):
    key = "buy_and_hold"
    name = "Buy & Hold Benchmark"
    summary = "Benchmark: buy once and hold. Used to judge whether active rules add value after costs."
    methodology = (
        "Holds a long position for the whole simulation (re-entering only if the position is closed manually). "
        "It has no stop-loss or take-profit by default so that it remains a passive benchmark."
    )
    params_spec = ()
    signal_mode = "level"
    default_stop_loss_pct = 0.0
    default_take_profit_pct = 0.0
    pine_strategy_file = "strategies/buy_and_hold_strategy.pine"
    pine_indicator_file = "indicators/buy_and_hold_marker.pine"

    @property
    def warmup_bars(self) -> int:
        return 1

    def compute(self, df: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame(index=df.index)
        out["signal"] = np.ones(len(df), dtype=np.int8)
        return out

    def explain(self, ind: pd.DataFrame, i: int, df: pd.DataFrame) -> str:
        return f"Benchmark allocation: hold a long position (close {fmt(df['close'].iat[i])})."
