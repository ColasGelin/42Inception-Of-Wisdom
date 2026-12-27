"""Docker watcher: follows the target's lifecycle (start, die, destroy) through Docker events.

docker.events() is a blocking generator, so it runs in a helper thread (asyncio.to_thread).
The thread never touches the detector or the state directly: it hands each change to the
event loop with loop.call_soon_threadsafe(...), the only thread-safe door into the loop.
"""

import asyncio
import logging
import time

import docker
from docker.errors import NotFound

from iow.observer.backoff import Backoff, short_error

log = logging.getLogger("iow.observer.docker")

# Docker may announce "die" a few milliseconds before the traceback lines reach the log
# watcher. Waiting a moment lets the exit event carry the real signature.
EXIT_DELAY_S = 1.0


class DockerWatcher:
    def __init__(self, cfg: dict, detector, state):
        self.name = cfg["container"]
        self.detector = detector
        self.state = state
        self.backoff = Backoff()
        self.loop: asyncio.AbstractEventLoop | None = None

    async def run(self) -> None:
        self.loop = asyncio.get_running_loop()
        while True:
            try:
                await asyncio.to_thread(self._watch)           # blocks in the helper thread
                log.warning("docker: event stream ended")
            except Exception as exc:                            # daemon down, socket gone, ...
                log.warning("docker: %s", short_error(exc))
            self.state.docker_connected = False
            delay = self.backoff.next()
            log.info("docker: reconnecting in %.0fs", delay)
            await asyncio.sleep(delay)

    # --- runs in the helper thread --------------------------------------------

    def _to_loop(self, fn, *args) -> None:
        self.loop.call_soon_threadsafe(fn, *args)

    def _watch(self) -> None:
        client = docker.from_env()
        client.ping()
        self._to_loop(self._on_connected)
        self._snapshot(client)
        events = client.events(decode=True, filters={"type": "container", "container": self.name})
        for ev in events:                                       # waits here until Docker sends something
            action = ev.get("Action", "")
            at = ev["timeNano"] / 1e9 if "timeNano" in ev else time.time()   # when it happened, for Docker
            if action == "start":
                self._to_loop(self.detector.on_start, at)
            elif action == "die":
                code = int(ev.get("Actor", {}).get("Attributes", {}).get("exitCode", -1))
                self._to_loop(self.detector.on_die, code)          # now: restart counting stays right
                self._to_loop(self.loop.call_later, EXIT_DELAY_S, self.detector.on_exit, code, at)  # later: real signature
            if action in ("start", "die", "restart", "stop", "destroy", "create", "kill"):
                self._snapshot(client)

    def _snapshot(self, client) -> None:
        try:
            attrs = client.containers.get(self.name).attrs
            self._to_loop(self.state.update_from_container, attrs)
        except NotFound:
            self._to_loop(self.state.mark_missing)

    # --- runs on the event loop ------------------------------------------------

    def _on_connected(self) -> None:
        if not self.state.docker_connected:
            log.info("docker: connected")
        self.state.docker_connected = True
        self.backoff.reset()
