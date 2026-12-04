# Sample data (synthetic)

All CSV files in this folder are **artificial**. They were produced by a seeded random-process
generator (`backend/app/market_data/synthetic.py`) and do not represent, track or resemble any
real security, index, currency or digital asset. Because they contain no third-party market
data, they can be redistributed freely with this project.

| File | Instrument | Schedule | Character |
|---|---|---|---|
| `DEMO-TECH_1h.csv` | Demo Tech Growth | Mon–Fri 14:00–20:00 UTC | trending, volatile, regime changes |
| `DEMO-BANK_1h.csv` | Demo Regional Bank | Mon–Fri 14:00–20:00 UTC | moderate volatility, mild mean reversion |
| `DEMO-ENERGY_1h.csv` | Demo Energy Producer | Mon–Fri 14:00–20:00 UTC | range-bound, strong mean reversion |
| `DEMO-INDEX_1h.csv` | Demo Broad Index ETF | Mon–Fri 14:00–20:00 UTC | low volatility |
| `DEMO-CRYPTO_1h.csv` | Demo Digital Asset | 24/7 | high volatility with jumps |
| `DEMO-FX_1h.csv` | Demo Currency Pair | Mon–Fri 24h | low volatility, mean reverting |

- Bars: 1 hour, from 2024-01-01 to 2025-12-31 (UTC).
- Columns: `timestamp` (ISO-8601, UTC), `open`, `high`, `low`, `close`, `volume`.
- `instruments.json` lists the instruments, their lot size (`qty_step`) and descriptions.

Results produced on this data say nothing about how any strategy would behave on real markets.

## Regenerating

From the `backend` folder, with the virtual environment active:

```powershell
python -m app.market_data.synthetic --out ..\data\sample
```

The generator is deterministic (fixed seeds), so this reproduces the same files.

## Using your own data

Upload a CSV on **Settings → Market data** (columns `timestamp, open, high, low, close`, optional
`volume`). Only use data whose licence allows you to store and use it this way. The app does
not download market data from anywhere.
