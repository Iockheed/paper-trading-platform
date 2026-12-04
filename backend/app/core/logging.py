"""Structured, sanitized application logging.

* Messages and context are sanitized: credential-like values are redacted, control
  characters and newlines are removed (log-injection protection) and lengths are capped.
* Records from the ``ptp.*`` logger hierarchy are persisted to SQLite asynchronously by a
  background flusher (so logging never blocks or joins a simulation transaction) and are
  streamed to the dashboard over WebSockets.
* A rotating file log is written to ``logs/app.log``.
"""

from __future__ import annotations

import logging
import re
import sys
import threading
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from app.core.events import EventBus

ROOT_LOGGER = "ptp"
CATEGORIES = ("system", "simulation", "signal", "order", "risk", "market_data", "backtest", "api", "settings")

_SENSITIVE_KEY = re.compile(
    r"(?i)(pass(word|wd)?|secret|token|api[_-]?key|apikey|authorization|auth|cookie|session|credential|private[_-]?key)"
)
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9\-._~+/]+=*")
_KEY_VALUE = re.compile(
    r"(?i)\b((?:api[_-]?key|apikey|access[_-]?key|token|secret|password|passwd|pwd|auth)\s*[=:]\s*)"
    r"(\"[^\"]*\"|'[^']*'|[^\s&,;]+)"
)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def sanitize_text(value: object, max_length: int = 2000) -> str:
    """Return a single-line, redacted, length-capped representation of ``value``."""
    text = str(value)
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ").replace("\t", " ")
    text = _CONTROL.sub("", text)
    text = _BEARER.sub(lambda m: f"{m.group(1)} [REDACTED]", text)
    text = _KEY_VALUE.sub(lambda m: f"{m.group(1)}[REDACTED]", text)
    if len(text) > max_length:
        text = text[:max_length] + "...[truncated]"
    return text


def sanitize_context(value: Any, _depth: int = 0) -> Any:
    """Recursively sanitize a JSON-like structure, redacting values under sensitive keys."""
    if _depth > 5:
        return "[depth limit]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return sanitize_text(value, 500)
    if isinstance(value, dict):
        clean: dict[str, Any] = {}
        for key, item in list(value.items())[:50]:
            key_text = sanitize_text(key, 64)
            clean[key_text] = "[REDACTED]" if _SENSITIVE_KEY.search(key_text) else sanitize_context(item, _depth + 1)
        return clean
    if isinstance(value, (list, tuple, set)):
        return [sanitize_context(item, _depth + 1) for item in list(value)[:50]]
    return sanitize_text(repr(value), 500)


class SanitizingFormatter(logging.Formatter):
    """File/console formatter that redacts secrets while keeping tracebacks readable."""

    def format(self, record: logging.LogRecord) -> str:
        record.msg = sanitize_text(record.getMessage())
        record.args = None
        formatted = super().format(record)
        lines = formatted.splitlines()
        return "\n".join(_KEY_VALUE.sub(lambda m: f"{m.group(1)}[REDACTED]", _BEARER.sub("[REDACTED]", ln)) for ln in lines)


def _category(record: logging.LogRecord) -> str:
    explicit = getattr(record, "category", None)
    if explicit:
        return str(explicit)
    parts = record.name.split(".")
    return parts[1] if len(parts) > 1 and parts[0] == ROOT_LOGGER else "system"


class DatabaseLogHandler(logging.Handler):
    """Buffers sanitized log entries and flushes them to a sink from a background thread."""

    def __init__(
        self,
        sink: Callable[[list[dict[str, Any]]], None],
        bus: EventBus | None = None,
        flush_interval: float = 0.5,
        max_buffer: int = 20_000,
    ) -> None:
        super().__init__(level=logging.DEBUG)
        self._sink = sink
        self._bus = bus
        self._buffer: deque[dict[str, Any]] = deque(maxlen=max_buffer)
        self._interval = flush_interval
        self._stop = threading.Event()
        self._flush_lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="log-flusher", daemon=True)
        self._thread.start()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            context = getattr(record, "context", None)
            clean_context = sanitize_context(context) if context else {}
            if record.exc_info and record.exc_info[1] is not None:
                exc = record.exc_info[1]
                clean_context = dict(clean_context or {})
                clean_context["exception"] = sanitize_text(f"{type(exc).__name__}: {exc}", 500)
            entry = {
                "created_at": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                "level": record.levelname,
                "category": _category(record),
                "message": sanitize_text(record.getMessage()),
                "context": clean_context or None,
            }
            self._buffer.append(entry)
            if self._bus is not None:
                self._bus.publish("log", entry)
        except Exception:  # pragma: no cover - logging must never raise
            self.handleError(record)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            self.flush()

    def flush(self) -> None:
        with self._flush_lock:
            if not self._buffer:
                return
            batch: list[dict[str, Any]] = []
            while self._buffer:
                batch.append(self._buffer.popleft())
            try:
                self._sink(batch)
            except Exception as exc:  # pragma: no cover - last-resort reporting
                sys.stderr.write(f"[log-flusher] failed to persist {len(batch)} log entries: {exc}\n")

    def close(self) -> None:
        self._stop.set()
        if self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2)
        self.flush()
        super().close()


def setup_logging(
    *,
    level: str,
    log_dir: Path | None,
    sink: Callable[[list[dict[str, Any]]], None] | None,
    bus: EventBus | None,
) -> DatabaseLogHandler | None:
    """Configure the ``ptp`` logger tree. Safe to call repeatedly (handlers are replaced)."""
    logger = logging.getLogger(ROOT_LOGGER)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:  # pragma: no cover
            pass
    logger.setLevel(level)
    logger.propagate = False

    formatter = SanitizingFormatter("%(asctime)s %(levelname)-7s [%(name)s] %(message)s")
    console = logging.StreamHandler(stream=sys.stdout)
    console.setFormatter(formatter)
    console.setLevel(level)
    logger.addHandler(console)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(log_dir / "app.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
        file_handler.setFormatter(formatter)
        file_handler.setLevel(level)
        logger.addHandler(file_handler)

    db_handler: DatabaseLogHandler | None = None
    if sink is not None:
        db_handler = DatabaseLogHandler(sink, bus)
        db_handler.setLevel(level)
        logger.addHandler(db_handler)
    return db_handler


class AppLogger:
    """Thin wrapper adding a category and structured context to log calls."""

    def __init__(self, category: str) -> None:
        self.category = category
        self._logger = logging.getLogger(f"{ROOT_LOGGER}.{category}")

    def _log(self, level: int, message: str, exc_info: bool = False, **context: Any) -> None:
        self._logger.log(level, message, exc_info=exc_info, extra={"category": self.category, "context": context or None})

    def debug(self, message: str, **context: Any) -> None:
        self._log(logging.DEBUG, message, **context)

    def info(self, message: str, **context: Any) -> None:
        self._log(logging.INFO, message, **context)

    def warning(self, message: str, **context: Any) -> None:
        self._log(logging.WARNING, message, **context)

    def error(self, message: str, **context: Any) -> None:
        self._log(logging.ERROR, message, **context)

    def exception(self, message: str, **context: Any) -> None:
        self._log(logging.ERROR, message, exc_info=True, **context)

    def log(self, level_name: str, message: str, **context: Any) -> None:
        self._log(logging.getLevelName(level_name.upper()), message, **context)


def get_logger(category: str) -> AppLogger:
    return AppLogger(category)
