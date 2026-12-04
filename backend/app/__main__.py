"""Run the server: ``python -m app`` (binds to 127.0.0.1 by default)."""

from __future__ import annotations

import ipaddress
import sys

import uvicorn

from app.config import get_config


def is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def main() -> None:
    config = get_config()
    if not is_loopback(config.host) and not config.allow_non_loopback:
        print(
            f"Refusing to bind to {config.host!r}: this app has no authentication and is meant for local use only.\n"
            "Use APP_HOST=127.0.0.1, or set APP_ALLOW_NON_LOOPBACK=true if you understand the risk.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    print(f"Paper Trading Lab (virtual funds only) -> http://{config.host}:{config.port}", flush=True)
    uvicorn.run(
        "app.main:app",
        host=config.host,
        port=config.port,
        log_level=config.log_level.lower(),
        reload=config.env == "development",
        server_header=False,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
