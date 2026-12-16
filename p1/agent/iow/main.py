"""The agent process: one FastAPI app that hosts P1 (and later P2 / P3)."""

import logging
from contextlib import asynccontextmanager

import docker
from fastapi import FastAPI

from iow import config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("iow")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.config = config.load()
    name = app.state.config["observer"]["container"]
    try:
        target = docker.from_env().containers.get(name)
        log.info("docker: connected, target %s is %s", name, target.status)
    except Exception as exc:
        log.warning("docker: cannot see target %s yet (%s)", name, exc)
    yield


app = FastAPI(title="Inception-of-Wisdom agent", lifespan=lifespan)


@app.get("/api/ping")
def ping():
    return {"ok": True, "target": app.state.config["observer"]["container"]}
