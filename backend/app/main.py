"""FastAPI backend of the Process and Thread Management Simulator.

Run (from the backend folder):  python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import scenarios as sc
from .agent_client import AgentError
from .environments import Environments
from .session import Session
from .terminals import Terminals

logging.basicConfig(level=os.environ.get("PTSIM_LOG", "INFO"),
                    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
log = logging.getLogger("ptsim")

DIST_DIR = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
DEV_ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173"}

SCENARIOS = sc.load_scenarios()
ENVS = Environments()
SESSION = Session(ENVS, SCENARIOS)
TERMINALS = Terminals()


# --------------------------------------------------------------------------
# Live-state hub: broadcasts OS snapshots to all connected UI clients every 1s
# --------------------------------------------------------------------------
class Hub:
    def __init__(self):
        self.clients: set[WebSocket] = set()
        self.wake = asyncio.Event()
        self.task: asyncio.Task | None = None

    def payload(self, snap: dict) -> str:
        return json.dumps({"type": "snapshot", "data": snap, "environments": ENVS.status()})

    # Send the latest process snapshot to every open window.
    async def broadcast(self, snap: dict) -> None:
        text = self.payload(snap)
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(text)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    async def run(self) -> None:
        while True:
            try:
                if self.clients:
                    snap = await run_in_threadpool(SESSION.snapshot)
                    await self.broadcast(snap)
            except Exception:  # noqa: BLE001
                log.exception("snapshot loop error")
            try:
                await asyncio.wait_for(self.wake.wait(), 1.0)
            except asyncio.TimeoutError:
                pass
            self.wake.clear()


HUB = Hub()


@asynccontextmanager
async def lifespan(app: FastAPI):
    ENVS.probe_async()
    HUB.task = asyncio.create_task(HUB.run())
    yield
    HUB.task.cancel()
    TERMINALS.close_all()
    await run_in_threadpool(ENVS.stop_all)


app = FastAPI(title="Process and Thread Management Simulator", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.add_middleware(CORSMiddleware, allow_origins=sorted(DEV_ORIGINS), allow_methods=["*"], allow_headers=["*"])


def origin_allowed(origin: str | None, host: str | None) -> bool:
    """The simulator controls shells and processes: only our own UI may talk to it."""
    if not origin:
        return True  # non-browser clients (curl, tests)
    if origin in DEV_ORIGINS:
        return True
    return bool(host) and urlparse(origin).netloc == host


@app.middleware("http")
async def check_origin(request: Request, call_next):
    if request.method != "GET" and not origin_allowed(request.headers.get("origin"), request.headers.get("host")):
        return JSONResponse({"detail": "origin not allowed"}, status_code=403)
    return await call_next(request)


@app.exception_handler(AgentError)
async def agent_error_handler(_request: Request, exc: AgentError):
    return JSONResponse({"detail": str(exc)}, status_code=400)


# --------------------------------------------------------------------------
# REST API
# --------------------------------------------------------------------------
class LoadBody(BaseModel):
    scenario_id: str
    env: str | None = None


class ProcessBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    parent: str | None = None
    env: str | None = None


class ThreadBody(BaseModel):
    process: str
    name: str = Field(min_length=1, max_length=60)
    task: str = "timer"


class TerminateBody(BaseModel):
    cascade: bool = True


async def _changed(result):
    HUB.wake.set()
    return result


@app.get("/api/health")
async def health():
    return {"ok": True, "environments": ENVS.status()}


@app.get("/api/scenarios")
async def list_scenarios():
    """Return the 5 predefined scenarios, thread tasks, and 3 SRS management modes."""
    return {"scenarios": [sc.summary(s) for s in SCENARIOS],
            "tasks": sc.TASK_CATALOG,
            "modes": [
                {"key": "process", "label": "Process Management"},
                {"key": "thread", "label": "Thread Management"},
                {"key": "combined", "label": "Combined Process and Thread Management"},
            ]}


@app.post("/api/session/load")
async def load_scenario(body: LoadBody):
    """Load a predefined scenario by creating its processes and threads in the target OS."""
    snap = await run_in_threadpool(SESSION.load, body.scenario_id, body.env)
    return await _changed(snap)


@app.post("/api/refresh")
async def refresh():
    """Re-read process and thread information from the operating system now."""
    HUB.wake.set()
    return {"data": await run_in_threadpool(SESSION.snapshot)}


@app.post("/api/processes")
async def add_process(body: ProcessBody):
    made = await run_in_threadpool(SESSION.add_process, body.name, body.parent, body.env)
    return await _changed(made)


@app.post("/api/threads")
async def add_thread(body: ThreadBody):
    made = await run_in_threadpool(SESSION.add_thread, body.process, body.name, body.task)
    return await _changed(made)


@app.post("/api/processes/{lid}/terminate")
async def terminate_process(lid: str, body: TerminateBody):
    result = await run_in_threadpool(SESSION.terminate, lid, body.cascade)
    return await _changed(result)


@app.post("/api/processes/clear-terminated")
async def clear_terminated():
    await run_in_threadpool(SESSION.clear_terminated)
    return await _changed({"ok": True})


# --------------------------------------------------------------------------
# WebSockets: live state + the two terminals
# --------------------------------------------------------------------------
@app.websocket("/ws/state")
async def ws_state(ws: WebSocket):
    if not origin_allowed(ws.headers.get("origin"), ws.headers.get("host")):
        await ws.close(code=1008)
        return
    await ws.accept()
    HUB.clients.add(ws)
    try:
        await ws.send_text(HUB.payload(await run_in_threadpool(SESSION.snapshot)))
        while True:
            await ws.receive_text()  # the client never needs to send; this detects disconnects
    except WebSocketDisconnect:
        pass
    finally:
        HUB.clients.discard(ws)


# Pass keystrokes to the shell and shell output back to Xterm.js.
@app.websocket("/ws/terminal/{kind}")
async def ws_terminal(ws: WebSocket, kind: str):
    if not origin_allowed(ws.headers.get("origin"), ws.headers.get("host")):
        await ws.close(code=1008)
        return
    session = TERMINALS.get(kind)
    if session is None:
        await ws.close(code=1008)
        return
    await ws.accept()
    await run_in_threadpool(session.ensure_started)
    queue = session.subscribe(asyncio.get_running_loop())   # subscribe after start: no duplicated output
    await ws.send_text(json.dumps({"type": "output", "data": session.buffer}))

    async def pump():
        while True:
            data = await queue.get()
            await ws.send_text(json.dumps({"type": "output", "data": data}))

    pump_task = asyncio.create_task(pump())
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            if msg.get("type") == "input":
                session.write(str(msg.get("data", "")))
            elif msg.get("type") == "resize":
                session.resize(int(msg.get("rows", 24)), int(msg.get("cols", 80)))
    except (WebSocketDisconnect, ValueError):
        pass
    finally:
        pump_task.cancel()
        session.unsubscribe(queue)


# --------------------------------------------------------------------------
# The built UI (frontend/dist) is served by the backend itself
# --------------------------------------------------------------------------
if DIST_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(DIST_DIR), html=True), name="ui")
else:
    @app.get("/")
    async def no_ui():
        raise HTTPException(404, "The UI is not built yet. Run setup.bat (or: cd frontend && npm install && npm run build).")
