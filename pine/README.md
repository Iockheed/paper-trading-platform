# Pine Script v6 files

These scripts let you look at the same rules the Paper Trading Lab simulator uses, but on
TradingView. They are **educational examples**. None of them is expected, implied or guaranteed
to be profitable, and nothing here is investment advice.

## Three different things — keep them apart

| | What it is | Where it runs | Places orders? |
|---|---|---|---|
| **TradingView backtest** (`strategies/*.pine`) | A Pine `strategy()` script. TradingView's *Strategy Tester* simulates trades on TradingView's data with its own broker emulator. | TradingView | Simulated inside TradingView only |
| **TradingView visual indicator** (`indicators/*.pine`) | A Pine `indicator()` script that draws the signals (markers, lines, alerts) on a TradingView chart. | TradingView | No |
| **Paper Trading Lab simulator** | This application. It replays local historical data, generates signals in Python and keeps its own virtual $10,000 account in a local SQLite database. | Your computer | Virtual orders in the local database only |

**Nothing connects them.** The app never logs in to TradingView, never asks for TradingView
credentials, does not use browser automation, cookies or undocumented endpoints, and does not
pull market data from TradingView. TradingView does not offer a public paper-trading API, and
this project does not pretend there is one. Results in TradingView and in the app will differ
because the data, the fill model and the cost settings differ (see *Known differences*).

## Files

| Strategy (Strategy Tester) | Indicator (chart signals) | Simulator strategy key |
|---|---|---|
| `strategies/ema_crossover_strategy.pine` | `indicators/ema_crossover_signals.pine` | `ema_crossover` |
| `strategies/rsi_reversion_strategy.pine` | `indicators/rsi_reversion_signals.pine` | `rsi_reversion` |
| `strategies/macd_momentum_strategy.pine` | `indicators/macd_momentum_signals.pine` | `macd_momentum` |
| `strategies/bollinger_reversion_strategy.pine` | `indicators/bollinger_reversion_signals.pine` | `bollinger_reversion` |
| `strategies/buy_and_hold_strategy.pine` | `indicators/buy_and_hold_marker.pine` | `buy_and_hold` |

The Strategy Manager page in the app shows each file and has a *Copy script* button.

## Using them on TradingView

1. Open a chart on TradingView and open the **Pine Editor**.
2. Paste the contents of one file and click **Add to chart**.
3. For a `strategy()` file, open the **Strategy Tester** tab to see TradingView's backtest
   report and the entry/exit markers on the chart. For an `indicator()` file, the signals are
   drawn as markers; you can also create alerts from its `alertcondition()` entries.
4. Adjust the inputs (lengths, stop-loss/take-profit %, date range) in the script settings to
   match what you configured in the app if you want a like-for-like comparison.

## How the scripts avoid look-ahead and repainting

- `calc_on_every_tick = false` and `process_orders_on_close = false`: signals are evaluated on
  the closed bar and market orders fill at the **next** bar's open, which is how the simulator
  fills orders.
- The indicator scripts only plot a signal once `barstate.isconfirmed` is true, so a marker
  never appears and then disappears on a forming bar.
- `ta.*` calls are evaluated on every bar (not inside conditions), so their history is
  consistent.
- No `request.security()` calls with future data and no `lookahead_on`.

## Default settings (match the app's defaults)

- Initial capital 10,000 USD; 10% of equity per entry (buy & hold uses 99%).
- Commission 0.05% per fill; slippage 2 ticks; no pyramiding; long only; margin 100% (no leverage).
- Stop-loss 5% and take-profit 10% where the strategy uses them (0 disables).

## Known differences from the app simulator

- **Data.** The app ships synthetic demo data that does not exist on TradingView. On TradingView
  you will be testing on real instruments, so the numbers will not match.
- **Intrabar order.** When a bar touches both the stop-loss and the take-profit, TradingView's
  broker emulator infers the intrabar path; the simulator conservatively assumes the stop-loss
  filled first.
- **Costs.** TradingView expresses slippage in ticks; the simulator uses basis points plus a
  bid/ask spread, and can add a fixed fee per fill.
- **Risk rules.** The app's portfolio-level rules (max open positions, daily loss limit, max
  drawdown halt, session restrictions, order limits) are not modelled in Pine.
- **Sessions and gaps.** Gap fills for stop and limit orders follow each platform's own rules.

## Licence

These scripts are part of this project and are provided for education. Publishing them on
TradingView is subject to TradingView's House Rules and Terms of Use.
