"""Startup guard: the server refuses non-loopback binding unless explicitly allowed."""

from __future__ import annotations

import pytest

from app import __main__ as entry
from app.config import AppConfig


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "127.0.0.5"])
def test_loopback_hosts(host: str) -> None:
    assert entry.is_loopback(host)


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "::", "example.com", ""])
def test_non_loopback_hosts(host: str) -> None:
    assert not entry.is_loopback(host)


def test_refuses_public_bind(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(entry, "get_config", lambda: AppConfig(host="0.0.0.0", _env_file=None))
    started: list[bool] = []
    monkeypatch.setattr(entry.uvicorn, "run", lambda *a, **k: started.append(True))
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 2
    assert not started


def test_allows_public_bind_when_opted_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(entry, "get_config", lambda: AppConfig(host="0.0.0.0", allow_non_loopback=True, _env_file=None))
    started: list[dict[str, object]] = []
    monkeypatch.setattr(entry.uvicorn, "run", lambda *a, **k: started.append(k))
    entry.main()
    assert started and started[0]["host"] == "0.0.0.0"
