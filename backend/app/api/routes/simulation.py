"""Simulation lifecycle control: start, pause, resume, step, reset and emergency stop."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.api.deps import ServicesDep
from app.api.schemas import EmergencyStopRequest, ResetRequest

router = APIRouter(prefix="/api/simulation", tags=["simulation"])


@router.get("/status")
def simulation_status(services: ServicesDep) -> dict[str, Any]:
    return services.simulator.status_dict()


@router.post("/start")
async def start(services: ServicesDep) -> dict[str, Any]:
    return await services.simulator.start()


@router.post("/resume")
async def resume(services: ServicesDep) -> dict[str, Any]:
    return await services.simulator.start()


@router.post("/pause")
async def pause(services: ServicesDep) -> dict[str, Any]:
    return await services.simulator.pause()


@router.post("/step")
async def step(services: ServicesDep) -> dict[str, Any]:
    return await services.simulator.step()


@router.post("/reset")
async def reset(request: ResetRequest, services: ServicesDep) -> dict[str, Any]:
    return await services.simulator.reset(request.initial_balance)


@router.post("/emergency-stop")
async def emergency_stop(services: ServicesDep, request: EmergencyStopRequest | None = None) -> dict[str, Any]:
    reason = (request.reason if request and request.reason else "manual emergency stop").strip() or "manual emergency stop"
    return await services.simulator.emergency_stop(reason)


@router.post("/clear-emergency")
async def clear_emergency(services: ServicesDep) -> dict[str, Any]:
    return await services.simulator.clear_emergency()
