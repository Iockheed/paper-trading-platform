"""FastAPI application factory."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import APP_NAME, __version__
from app.api import websocket
from app.api.routes import backtests, history, market, simulation, strategies, system, trading
from app.api.security import CSRF_HEADER, SecurityMiddleware
from app.config import AppConfig, get_config
from app.container import build_services
from app.core.logging import get_logger, sanitize_text
from app.engine.backtest import BacktestError
from app.engine.simulator import NotFoundError, SimulationError
from app.market_data.validation import DataValidationError
from app.services.instruments import InstrumentError

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}

FRONTEND_MISSING = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Paper Trading Lab</title>
<style>body{background:#121314;color:#d4d4d8;font:15px/1.6 system-ui,sans-serif;max-width:640px;margin:12vh auto;padding:0 24px}
code{background:#1c1d20;padding:2px 6px;border-radius:4px}</style></head><body>
<h1>Paper Trading Lab - API is running</h1>
<p>The dashboard has not been built yet. Run <code>install.bat</code> (or <code>npm run build</code> inside
<code>frontend</code>) and reload this page.</p><p>Interactive API documentation: <a style="color:#a1a1aa" href="/api/docs">/api/docs</a></p>
</body></html>"""


def create_app(config: AppConfig | None = None) -> FastAPI:
    config = config or get_config()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        services = build_services(config)
        app.state.services = services
        services.bus.bind_loop(asyncio.get_running_loop())
        system_log = get_logger("system")
        system_log.info(f"{APP_NAME} {__version__} started in PAPER TRADING mode (virtual funds only).")
        if config.host not in LOOPBACK_HOSTS:
            system_log.warning(
                f"Server is bound to '{config.host}', which may expose it on your network. "
                "Use APP_HOST=127.0.0.1 unless you understand the risk."
            )
        if config.sim_auto_resume and services.was_running:
            try:
                await services.simulator.start()
            except SimulationError as exc:
                system_log.warning(f"Could not auto-resume the simulation: {exc}")
        try:
            yield
        finally:
            await services.simulator.shutdown()
            system_log.info("Shutting down; simulation state saved.")
            services.bus.bind_loop(None)
            services.close()

    app = FastAPI(
        title=f"{APP_NAME} API",
        version=__version__,
        description="Educational paper-trading simulator. Virtual funds only - no real orders are ever placed.",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )

    # Middleware: the last one added is the outermost.
    app.add_middleware(SecurityMiddleware, config=config)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type", CSRF_HEADER],
        max_age=600,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.allowed_host_list)

    _register_error_handlers(app)
    for module in (trading, simulation, market, strategies, backtests, history, system):
        app.include_router(module.router)
    app.include_router(websocket.router)
    _mount_frontend(app, config.path(config.frontend_dist))
    return app


def _register_error_handlers(app: FastAPI) -> None:
    log = get_logger("api")

    @app.exception_handler(SimulationError)
    async def _simulation_error(_: Request, exc: SimulationError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(NotFoundError)
    async def _not_found(_: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(BacktestError)
    async def _backtest_error(_: Request, exc: BacktestError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(DataValidationError)
    async def _data_error(_: Request, exc: DataValidationError) -> JSONResponse:
        return JSONResponse({"detail": f"Data validation failed: {exc}"}, status_code=422)

    @app.exception_handler(InstrumentError)
    async def _instrument_error(_: Request, exc: InstrumentError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        messages = []
        for err in exc.errors():
            location = ".".join(str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path"))
            messages.append(f"{location}: {err.get('msg')}" if location else str(err.get("msg")))
        return JSONResponse({"detail": messages}, status_code=422)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.exception(f"Unhandled error on {request.method} {sanitize_text(request.url.path, 200)}")
        return JSONResponse({"detail": "Internal error. See System Logs for details."}, status_code=500)


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    index = dist / "index.html"
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False, response_model=None)
    async def spa(full_path: str) -> FileResponse | HTMLResponse:
        if full_path.startswith(("api/", "ws")):
            raise HTTPException(status_code=404, detail="Not found.")
        if not index.is_file():
            return HTMLResponse(FRONTEND_MISSING)
        if full_path:
            candidate = (dist / full_path).resolve()
            if candidate.is_file() and dist.resolve() in candidate.parents:
                return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


app = create_app()
