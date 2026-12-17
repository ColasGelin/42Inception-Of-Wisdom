"""The agent process: one FastAPI app that hosts P1 (and later P2 / P3).

At startup it loads the config and starts the three Observer sensors as background tasks.
They run forever; a failure inside one of them is retried, never raised to here.
"""

import asyncio
import logging
from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from iow import config
from iow.bus import bus, log_bus
from iow.observer import routes as observer_routes
from iow.observer.detector import Detector
from iow.observer.docker_watch import DockerWatcher
from iow.observer.http_probe import HttpProber
from iow.observer.log_watch import LogWatcher
from iow.observer.state import TargetState

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)   # one line per probe would flood the logs
log = logging.getLogger("iow")


def publish_event(event) -> None:
    log.info("event %s/%s %s (%s)", event.level, event.kind, event.signature, event.detail)
    bus.publish(event.to_dict())


@asynccontextmanager
async def lifespan(app: FastAPI):
    cfg = config.load()
    obs = cfg["observer"]
    state = TargetState(name=obs["container"])
    detector = Detector(obs, publish=publish_event)

    app.state.config, app.state.target, app.state.detector = cfg, state, detector
    tasks = [
        asyncio.create_task(config.watch(on_change=detector.reconfigure), name="config_watch"),
        asyncio.create_task(DockerWatcher(obs, detector, state).run(), name="docker_watch"),
        asyncio.create_task(LogWatcher(obs, detector, log_bus).run(), name="log_watch"),
        asyncio.create_task(HttpProber(obs, detector, state).run(), name="http_probe"),
    ]
    log.info("observer started, watching %s", obs["container"])
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(title="Inception-of-Wisdom agent", lifespan=lifespan)
app.include_router(observer_routes.router)


WEB_DIR = Path(__file__).parent / "web"


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/ping")
def ping():
    return {"ok": True, "target": app.state.config["observer"]["container"]}
