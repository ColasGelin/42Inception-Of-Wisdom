"""HTTP routes of the Observer (dashboard tab 1, Suggestions, Demo).

GET  /api/status           what the Observer knows about the target right now
GET  /api/logs?n=200       the last n log lines
GET  /api/logs/stream      live log lines        (Server-Sent Events)
GET  /api/events           history, then live events (Server-Sent Events)
POST /api/demo/{bug}       plant a demo bug: import | env | syntax | route | clean
"""

import asyncio
import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from iow.bus import EventBus, bus, log_bus

router = APIRouter(prefix="/api")

PLANT_SCRIPT = "/app/p1/target/bugs/plant.sh"
DEMO_BUGS = {"import", "env", "syntax", "route", "clean"}
KEEPALIVE_S = 15


@router.get("/status")
def status(request: Request):
    state = request.app.state.target.to_dict()
    state["crashes_seen"] = request.app.state.detector.crashes_seen
    return state


@router.get("/logs")
def logs(n: int = 200):
    return {"lines": log_bus.history()[-n:]}


def _sse(source: EventBus, event_name: str, history: bool) -> StreamingResponse:
    """A response that never ends: one `data:` block per item, as items are published."""

    async def stream():
        inbox = source.subscribe()                 # subscribe and read history with no await in between,
        backlog = source.history() if history else []   # so no item can slip through the gap
        try:
            for item in backlog:
                yield f"event: {event_name}\ndata: {json.dumps(item)}\n\n"
            while True:
                try:
                    item = await asyncio.wait_for(inbox.get(), KEEPALIVE_S)
                    yield f"event: {event_name}\ndata: {json.dumps(item)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"          # comment line: keeps proxies from closing an idle stream
        finally:
            source.unsubscribe(inbox)              # browser tab closed: leave the group chat

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/events")
def events(history: bool = True):
    return _sse(bus, "event", history)


@router.get("/logs/stream")
def logs_stream(history: bool = False):
    return _sse(log_bus, "log", history)


@router.post("/demo/{bug}")
async def plant(bug: str):
    if bug not in DEMO_BUGS:
        raise HTTPException(404, f"unknown bug {bug!r}, expected one of {sorted(DEMO_BUGS)}")
    proc = await asyncio.create_subprocess_exec(
        PLANT_SCRIPT, bug, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    out, _ = await proc.communicate()
    return {"bug": bug, "ok": proc.returncode == 0, "output": out.decode().strip().splitlines()}
