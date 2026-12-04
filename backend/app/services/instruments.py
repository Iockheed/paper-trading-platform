"""Instrument registry: bundled sample data plus validated user CSV uploads.

User uploads are parsed, validated and re-written in normalized form; the raw uploaded
bytes are never stored or executed. File names are derived from a validated symbol only,
so uploads cannot traverse paths or hit reserved Windows device names.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd

from app.config import AppConfig
from app.core.logging import get_logger
from app.core.timeutil import ts_to_iso
from app.db.repositories import Repository
from app.market_data.store import InstrumentInfo, MarketDataStore
from app.market_data.validation import DataValidationError, ValidationReport

SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9._\-]{0,19}$")
ASSET_CLASSES = ("equity", "etf", "crypto", "fx", "commodity", "index", "other")


class InstrumentError(ValueError):
    pass


class InstrumentService:
    def __init__(self, repo: Repository, store: MarketDataStore, config: AppConfig) -> None:
        self.repo = repo
        self.store = store
        self.config = config
        self.sample_dir = config.path(config.sample_data_dir)
        self.user_dir = config.path(config.user_data_dir)
        self.log = get_logger("market_data")

    def _path_for(self, info: InstrumentInfo) -> Path:
        return (self.sample_dir if info.source == "sample" else self.user_dir) / info.file_name

    def bootstrap(self) -> None:
        """Register bundled sample instruments (first run) and load every registered data file."""
        manifest_path = self.sample_dir / "instruments.json"
        manifest: list[dict[str, Any]] = []
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        else:
            self.log.error(f"Sample data manifest not found at {manifest_path.name}; demo instruments unavailable.")
        existing = {i.symbol for i in self.repo.list_instruments()}
        for item in manifest:
            if item["symbol"] in existing:
                continue
            self.repo.upsert_instrument(
                InstrumentInfo(
                    symbol=item["symbol"],
                    name=item["name"],
                    asset_class=item["asset_class"],
                    timeframe="1h",
                    timeframe_seconds=3600,
                    source="sample",
                    file_name=item["file"],
                    qty_step=float(item["qty_step"]),
                    enabled=True,
                    description=item.get("description", ""),
                )
            )
        for info in self.repo.list_instruments():
            try:
                report = self.store.load_csv(info, self._path_for(info))
            except (DataValidationError, OSError, ValueError, pd.errors.ParserError) as exc:
                self.log.error(f"Could not load market data for {info.symbol}: {exc}", symbol=info.symbol)
                continue
            self.repo.upsert_instrument(info)
            self._log_report(info, report)

    def _log_report(self, info: InstrumentInfo, report: ValidationReport) -> None:
        self.log.info(
            f"Loaded {info.symbol}: {report.rows_out:,} bars ({info.timeframe}) "
            f"{ts_to_iso(report.first_ts)} to {ts_to_iso(report.last_ts)}; {report.dropped_total} invalid row(s) dropped.",
            symbol=info.symbol,
        )
        for warning in report.warnings:
            self.log.warning(f"{info.symbol}: {warning}", symbol=info.symbol)

    def describe(self) -> list[dict[str, Any]]:
        result = []
        for info in self.repo.list_instruments():
            loaded = self.store.has(info.symbol)
            report = self.store.report(info.symbol) if loaded else None
            first, last = self.store.range(info.symbol) if loaded else (None, None)
            result.append(
                {
                    **info.to_dict(),
                    "loaded": loaded,
                    "bars": report.rows_out if report else 0,
                    "first_ts": first,
                    "last_ts": last,
                    "first_iso": ts_to_iso(first),
                    "last_iso": ts_to_iso(last),
                    "validation": report.to_dict() if report else None,
                }
            )
        return result

    def upload(
        self,
        *,
        symbol: str,
        name: str,
        asset_class: str,
        qty_step: float,
        content: bytes,
    ) -> tuple[InstrumentInfo, ValidationReport]:
        if not SYMBOL_RE.match(symbol):
            raise InstrumentError("Symbol must be 1-20 characters: A-Z, 0-9, '.', '_' or '-'.")
        if asset_class not in ASSET_CLASSES:
            raise InstrumentError(f"Asset class must be one of: {', '.join(ASSET_CLASSES)}.")
        existing = {i.symbol: i for i in self.repo.list_instruments()}
        if symbol in existing and existing[symbol].source == "sample":
            raise InstrumentError("This symbol is used by a bundled sample instrument; choose another symbol.")
        try:
            raw = pd.read_csv(io.BytesIO(content), dtype=str, keep_default_na=True, on_bad_lines="error")
        except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError, ValueError) as exc:
            raise DataValidationError(f"Could not parse CSV: {exc}") from exc
        info = InstrumentInfo(
            symbol=symbol,
            name=name.strip()[:80] or symbol,
            asset_class=asset_class,
            timeframe="1h",
            timeframe_seconds=3600,
            source="user",
            file_name=f"user_{symbol}.csv",
            qty_step=qty_step,
            enabled=False,
            description="User-supplied data. You are responsible for having the right to use it.",
        )
        report = self.store.load_frame(info, raw)
        self.user_dir.mkdir(parents=True, exist_ok=True)
        frame = self.store.frame(symbol)
        normalized = pd.DataFrame(
            {
                "timestamp": pd.to_datetime(frame["ts"], unit="s", utc=True).dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "open": frame["open"],
                "high": frame["high"],
                "low": frame["low"],
                "close": frame["close"],
                "volume": frame["volume"],
            }
        )
        normalized.to_csv(self.user_dir / info.file_name, index=False, lineterminator="\n")
        self.repo.upsert_instrument(info)
        self.repo.set_instrument_enabled(symbol, False)
        self._log_report(info, report)
        self.log.info(f"Imported user data set {symbol} ({report.rows_out:,} bars). Enable it in Settings to trade it.")
        return info, report

    def delete(self, symbol: str) -> None:
        existing = {i.symbol: i for i in self.repo.list_instruments()}
        info = existing.get(symbol)
        if info is None:
            raise KeyError(symbol)
        if info.source != "user":
            raise InstrumentError("Bundled sample instruments cannot be deleted (disable them instead).")
        path = self._path_for(info)
        if path.exists() and path.parent == self.user_dir:
            path.unlink()
        self.repo.delete_instrument(symbol)
        self.store.remove(symbol)
        self.log.info(f"Deleted user data set {symbol}.")
