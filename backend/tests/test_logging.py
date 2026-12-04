"""Log sanitization: secrets are redacted and log injection is prevented."""

from __future__ import annotations

from app.core.logging import sanitize_context, sanitize_text


def test_newlines_and_control_characters_are_removed() -> None:
    forged = "order ok\n2026-01-01 INFO [ptp.system] fake entry\r\x1b[31mred\x00"
    clean = sanitize_text(forged)
    assert "\n" not in clean and "\r" not in clean and "\x1b" not in clean and "\x00" not in clean


def test_secrets_are_redacted() -> None:
    text = sanitize_text("calling https://api.example/q?apikey=ABC123SECRET&symbol=X with Authorization: Bearer tok.en-123")
    assert "ABC123SECRET" not in text and "tok.en-123" not in text
    assert "[REDACTED]" in text and "symbol=X" in text
    assert "hunter2" not in sanitize_text("password = hunter2")


def test_context_redacts_sensitive_keys_recursively() -> None:
    ctx = sanitize_context({"symbol": "AAA", "api_key": "k", "nested": {"Token": "t", "values": [1, 2]}, "obj": object()})
    assert ctx["symbol"] == "AAA" and ctx["api_key"] == "[REDACTED]"
    assert ctx["nested"]["Token"] == "[REDACTED]" and ctx["nested"]["values"] == [1, 2]
    assert isinstance(ctx["obj"], str)


def test_length_is_capped() -> None:
    assert len(sanitize_text("x" * 10_000, max_length=100)) < 130
