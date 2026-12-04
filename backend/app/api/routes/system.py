"""Health, metadata, logs, settings, database management and Pine Script files."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path as FsPath
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, HTTPException, Path, Query
from pydantic import ValidationError

from app import APP_NAME, __version__
from app.api.deps import ServicesDep
from app.api.schemas import ConfirmRequest
from app.core.logging import CATEGORIES, get_logger
from app.settings_schema import SECTIONS
from app.strategies.registry import STRATEGIES

router = APIRouter(prefix="/api", tags=["system"])
log = get_logger("settings")

DISCLAIMER = (
    "Educational simulator. All trading uses virtual funds; no real orders are ever sent to any broker or exchange. "
    "Bundled market data is synthetic. Simulated or backtested results do not predict future performance, "
    "and no strategy here is claimed to be profitable. Nothing in this application is investment advice."
)


@router.get("/health")
def health(services: ServicesDep) -> dict[str, Any]:
    try:
        services.db.scalar("SELECT 1")
        db_ok = True
    except Exception:  # pragma: no cover - reported to the client
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "database": "ok" if db_ok else "error",
        "instruments_loaded": len(services.store.symbols()),
        "simulation": services.simulator.status.value,
        "version": __version__,
    }


@router.get("/meta")
def meta(services: ServicesDep) -> dict[str, Any]:
    return {
        "name": APP_NAME,
        "version": __version__,
        "environment": services.config.env,
        "mode": "paper-trading (virtual funds only)",
        "disclaimer": DISCLAIMER,
        "schema_version": services.db.schema_version(),
    }


# ---------------------------------------------------------------------------- logs
@router.get("/logs")
def list_logs(
    services: ServicesDep,
    level: Annotated[list[Literal["DEBUG", "INFO", "WARNING", "ERROR"]] | None, Query()] = None,
    category: Annotated[str | None, Query(pattern=r"^[a-z_]{2,20}$")] = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
    before_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> dict[str, Any]:
    if services.log_handler is not None:
        services.log_handler.flush()
    rows = services.repo.list_logs(levels=level, category=category, search=search, before_id=before_id, limit=limit)
    return {"logs": rows, "counts": services.repo.log_counts(), "categories": list(CATEGORIES)}


# ---------------------------------------------------------------------------- settings
@router.get("/settings")
def get_settings(services: ServicesDep) -> dict[str, Any]:
    return {
        "settings": services.settings.all(),
        "info": {
            "version": __version__,
            "environment": services.config.env,
            "bind_host": services.config.host,
            "port": services.config.port,
            "database_file": FsPath(services.db.path).name,
            "cors_origins": services.config.cors_origin_list,
        },
    }


@router.put("/settings/{section}")
def update_settings(
    section: Annotated[str, Path(pattern=r"^[a-z]{2,20}$")],
    services: ServicesDep,
    changes: Annotated[dict[str, Any], Body()],
) -> dict[str, Any]:
    if section not in SECTIONS:
        raise HTTPException(status_code=404, detail="Unknown settings section.")
    try:
        value = services.settings.update(section, changes)
    except ValidationError as exc:
        messages = [f"{'.'.join(str(p) for p in err['loc']) or section}: {err['msg']}" for err in exc.errors()]
        raise HTTPException(status_code=422, detail=messages) from exc
    if section in ("simulation", "costs", "risk"):
        services.simulator.apply_settings()
    log.info(f"Settings section '{section}' updated.", changed=sorted(changes))
    return {"section": section, "value": value.model_dump(mode="json")}


# ---------------------------------------------------------------------------- database
def _backups(services: ServicesDep) -> list[dict[str, Any]]:
    directory = services.config.path(services.config.backup_dir)
    if not directory.exists():
        return []
    items = []
    for path in sorted(directory.glob("*.db"), reverse=True):
        stat = path.stat()
        items.append(
            {"name": path.name, "size_bytes": stat.st_size, "created_at": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat()}
        )
    return items


@router.get("/database")
def database_info(services: ServicesDep) -> dict[str, Any]:
    return {
        "file": FsPath(services.db.path).name,
        "size_bytes": services.db.size_bytes(),
        "schema_version": services.db.schema_version(),
        "tables": services.repo.table_counts(),
        "backups": _backups(services),
    }


@router.post("/database/backup", status_code=201)
def backup_database(services: ServicesDep) -> dict[str, Any]:
    if services.db.path == ":memory:":
        raise HTTPException(status_code=409, detail="In-memory databases cannot be backed up.")
    name = f"paper_trading_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S_%f')}.db"
    destination = services.config.path(services.config.backup_dir) / name
    services.db.backup(destination)
    log.info(f"Database backup created: {name}")
    return {"backup": name, "backups": _backups(services)}


@router.post("/database/vacuum")
def vacuum_database(services: ServicesDep) -> dict[str, Any]:
    before = services.db.size_bytes()
    services.db.vacuum()
    after = services.db.size_bytes()
    log.info(f"Database compacted: {before:,} -> {after:,} bytes.")
    return {"size_before": before, "size_after": after}


@router.post("/database/clear-logs")
def clear_logs(body: ConfirmRequest, services: ServicesDep) -> dict[str, Any]:
    if services.log_handler is not None:
        services.log_handler.flush()
    services.repo.clear_logs()
    log.info("System logs cleared by user.")
    return {"cleared": True}


# ---------------------------------------------------------------------------- pine scripts
def _pine_catalogue(services: ServicesDep) -> list[dict[str, Any]]:
    root = services.config.path(services.config.pine_dir)
    items = []
    for key, cls in STRATEGIES.items():
        for kind, rel in (("strategy", cls.pine_strategy_file), ("indicator", cls.pine_indicator_file)):
            if rel and (root / rel).is_file():
                items.append({"strategy": key, "strategy_name": cls.name, "kind": kind, "path": rel})
    return items


@router.get("/pine")
def list_pine(services: ServicesDep) -> dict[str, Any]:
    return {"scripts": _pine_catalogue(services)}


@router.get("/pine/{folder}/{filename}")
def get_pine(
    folder: Annotated[Literal["strategies", "indicators"], Path()],
    filename: Annotated[str, Path(pattern=r"^[a-z0-9_]{1,60}\.pine$")],
    services: ServicesDep,
) -> dict[str, Any]:
    rel = f"{folder}/{filename}"
    if rel not in {item["path"] for item in _pine_catalogue(services)}:
        raise HTTPException(status_code=404, detail="Script not found.")
    content = (services.config.path(services.config.pine_dir) / folder / filename).read_text(encoding="utf-8")
    return {"path": rel, "content": content}
