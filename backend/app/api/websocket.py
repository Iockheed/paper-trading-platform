"""WebSocket endpoint streaming simulation events (steps, status, orders, logs) to the dashboard."""

from __future__ import annotations

import asyncio
import contextlib

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app import __version__
from app.api.security import origin_allowed

router = APIRouter()


@router.websocket("/ws")
async def events_socket(websocket: WebSocket) -> None:
    services = websocket.app.state.services
    origin = websocket.headers.get("origin")
    scheme = "https" if websocket.url.scheme == "wss" else "http"
    if origin and not origin_allowed(origin, websocket.headers.get("host"), scheme, set(services.config.cors_origin_list)):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    queue = services.bus.subscribe()

    async def sender() -> None:
        await websocket.send_json({"type": "hello", "data": {"version": __version__, "status": services.simulator.status_dict()}})
        while True:
            message = await queue.get()
            await websocket.send_json(message)

    async def receiver() -> None:
        while True:
            text = await websocket.receive_text()
            if text == "ping":
                await websocket.send_json({"type": "pong"})

    tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError, Exception):
                await task
        services.bus.unsubscribe(queue)
