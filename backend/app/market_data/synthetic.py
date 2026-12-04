"""Deterministic synthetic OHLCV generator for the bundled demonstration data.

The generated series are entirely artificial (seeded random processes). They do not
represent any real security and contain no third-party market data, so they can be
redistributed freely. Regenerate with::

    python -m app.market_data.synthetic --out ../data/sample
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

START = datetime(2024, 1, 1, tzinfo=UTC)
END = datetime(2025, 12, 31, 23, tzinfo=UTC)


@dataclass(frozen=True)
class SyntheticSpec:
    symbol: str
    name: str
    asset_class: str
    description: str
    start_price: float
    annual_vol: float
    annual_drift: float
    schedule: str  # "equity" (14:00-20:00 UTC Mon-Fri), "fx" (24x5), "crypto" (24x7)
    mean_reversion: float  # 0 = none; >0 = OU reversion speed per year toward a slowly moving anchor
    decimals: int
    qty_step: float
    base_volume: float
    seed: int


SPECS: tuple[SyntheticSpec, ...] = (
    SyntheticSpec(
        "DEMO-TECH", "Demo Tech Growth (synthetic)", "equity",
        "Trending, volatile large-cap style series with regime changes.",
        182.0, 0.32, 0.18, "equity", 0.0, 2, 1, 2_500_000, 28,
    ),
    SyntheticSpec(
        "DEMO-BANK", "Demo Regional Bank (synthetic)", "equity",
        "Moderate-volatility series with mild mean reversion.",
        46.5, 0.24, 0.04, "equity", 1.5, 2, 1, 4_000_000, 5,
    ),
    SyntheticSpec(
        "DEMO-ENERGY", "Demo Energy Producer (synthetic)", "equity",
        "Range-bound, cyclical series with strong mean reversion.",
        74.0, 0.34, 0.0, "equity", 8.0, 2, 1, 3_200_000, 2,
    ),
    SyntheticSpec(
        "DEMO-INDEX", "Demo Broad Index ETF (synthetic)", "etf",
        "Low-volatility diversified index-like series.",
        478.0, 0.15, 0.08, "equity", 0.0, 2, 1, 6_000_000, 4,
    ),
    SyntheticSpec(
        "DEMO-CRYPTO", "Demo Digital Asset (synthetic)", "crypto",
        "24/7 high-volatility series with jumps and regime shifts.",
        42_500.0, 0.62, 0.25, "crypto", 0.0, 2, 0.0001, 850, 7,
    ),
    SyntheticSpec(
        "DEMO-FX", "Demo Currency Pair (synthetic)", "fx",
        "24/5 low-volatility, mean-reverting exchange-rate style series.",
        1.0850, 0.07, 0.0, "fx", 4.0, 5, 1, 120_000_000, 1,
    ),
)


def _schedule(kind: str) -> list[datetime]:
    stamps: list[datetime] = []
    current = START
    step = timedelta(hours=1)
    while current <= END:
        weekday = current.weekday()
        if kind == "crypto":
            stamps.append(current)
        elif kind == "fx":
            if weekday < 5:
                stamps.append(current)
        elif weekday < 5 and 14 <= current.hour <= 20:
            stamps.append(current)
        current += step
    return stamps


def generate(spec: SyntheticSpec) -> pd.DataFrame:
    rng = np.random.default_rng(spec.seed)
    stamps = _schedule(spec.schedule)
    n = len(stamps)
    bars_per_year = {"equity": 252 * 7, "fx": 260 * 24, "crypto": 365 * 24}[spec.schedule]
    dt = 1.0 / bars_per_year
    base_sigma = spec.annual_vol * np.sqrt(dt)

    # Regime-switching drift (bull / neutral / bear) with persistent regimes.
    regimes = np.array([1.6, 0.2, -1.4])
    regime = 1
    variance = base_sigma**2
    log_price = np.log(spec.start_price)
    anchor = log_price
    closes = np.empty(n)
    opens = np.empty(n)
    highs = np.empty(n)
    lows = np.empty(n)
    volumes = np.empty(n)
    prev_close = spec.start_price
    prev_day = None
    shock_prev = 0.0

    for i, stamp in enumerate(stamps):
        if rng.random() < 1.0 / (bars_per_year / 12):  # roughly monthly regime changes
            regime = int(rng.choice(3, p=[0.38, 0.32, 0.30]))
        # GARCH(1,1)-style volatility clustering around the target variance.
        variance = 0.04 * base_sigma**2 + 0.08 * shock_prev**2 + 0.88 * variance
        sigma = float(np.sqrt(variance))
        drift = (spec.annual_drift + regimes[regime] * spec.annual_vol * 0.35) * dt
        if spec.mean_reversion > 0:
            # Ornstein-Uhlenbeck pull (speed = mean_reversion per year) toward a slowly wandering anchor.
            anchor += spec.annual_drift * dt + rng.normal(0, spec.annual_vol * 0.35 * np.sqrt(dt))
            drift = -spec.mean_reversion * (log_price - anchor) * dt + regimes[regime] * spec.annual_vol * 0.1 * dt

        new_day = stamp.date() != prev_day
        gap = 0.0
        if new_day and spec.schedule == "equity" and prev_day is not None:
            gap = rng.normal(0, sigma * 1.8)
        prev_day = stamp.date()

        shock = rng.standard_t(df=5) * sigma * np.sqrt(3 / 5)
        if spec.schedule == "crypto" and rng.random() < 0.002:
            shock += rng.normal(0, sigma * 8)
        shock_prev = shock

        open_price = prev_close * np.exp(gap)
        log_price = np.log(open_price) + drift + shock
        close_price = float(np.exp(log_price))
        span = abs(rng.normal(0, sigma * 0.9))
        high_price = max(open_price, close_price) * np.exp(abs(rng.normal(0, sigma * 0.6)) + span * 0.3)
        low_price = min(open_price, close_price) * np.exp(-abs(rng.normal(0, sigma * 0.6)) - span * 0.3)

        hour_factor = 1.4 if spec.schedule == "equity" and stamp.hour in (14, 20) else 1.0
        vol_factor = 1 + abs(shock) / max(sigma, 1e-12) * 0.35
        volumes[i] = spec.base_volume / 7 * hour_factor * vol_factor * rng.lognormal(0, 0.25)
        opens[i], highs[i], lows[i], closes[i] = open_price, high_price, low_price, close_price
        prev_close = close_price

    d = spec.decimals
    o, h, lo, c = (np.round(a, d) for a in (opens, highs, lows, closes))
    h = np.maximum.reduce([h, o, c])
    lo = np.minimum.reduce([lo, o, c])
    return pd.DataFrame(
        {
            "timestamp": [s.strftime("%Y-%m-%dT%H:%M:%SZ") for s in stamps],
            "open": o,
            "high": h,
            "low": lo,
            "close": c,
            "volume": np.round(volumes, 4 if spec.asset_class == "crypto" else 0),
        }
    )


def write_samples(out_dir: Path) -> list[dict[str, object]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest: list[dict[str, object]] = []
    for spec in SPECS:
        frame = generate(spec)
        file_name = f"{spec.symbol}_1h.csv"
        frame.to_csv(out_dir / file_name, index=False, lineterminator="\n")
        manifest.append(
            {
                "symbol": spec.symbol,
                "name": spec.name,
                "asset_class": spec.asset_class,
                "file": file_name,
                "qty_step": spec.qty_step,
                "description": spec.description + " Synthetic demonstration data - not a real security.",
            }
        )
        print(f"wrote {file_name}: {len(frame):,} bars")
    (out_dir / "instruments.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic demo OHLCV data.")
    parser.add_argument("--out", type=Path, required=True, help="Output directory")
    args = parser.parse_args()
    write_samples(args.out)


if __name__ == "__main__":
    main()
