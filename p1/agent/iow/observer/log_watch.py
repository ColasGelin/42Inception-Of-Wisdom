"""Log watcher: streams the target's stdout and stderr, line by line.

container.logs(stream=True, follow=True) is a blocking generator: it runs in a helper thread.
The stream ends every time the container stops, so the watcher re-attaches in a loop.
Docker timestamps (timestamps=True) let it skip lines it already read after re-attaching.
"""

import asyncio
import logging
from datetime import datetime, timezone

import docker
from docker.errors import NotFound

from iow.observer.backoff import Backoff, short_error

log = logging.getLogger("iow.observer.logs")


def docker_time(ts: str) -> float | None:
    """Docker's log timestamp as unix time. It has 9 decimals, Python reads at most 6."""
    try:
        return datetime.fromisoformat(ts.rstrip("Z")[:26] + "+00:00").timestamp()
    except ValueError:
        return None


class LogWatcher:
    def __init__(self, cfg: dict, detector, log_bus):
        self.name = cfg["container"]
        self.detector = detector
        self.log_bus = log_bus            # live lines for the dashboard
        self.backoff = Backoff()
        self.last_ts = ""                 # Docker timestamp of the last line read
        # Lines older than this are shown in the dashboard but never analysed: a container keeps
        # its logs across restarts, so the first attach would replay old, already-fixed tracebacks.
        self.watch_from = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        self.loop: asyncio.AbstractEventLoop | None = None

    async def run(self) -> None:
        self.loop = asyncio.get_running_loop()
        while True:
            try:
                await asyncio.to_thread(self._follow)
                self.backoff.reset()
                await asyncio.sleep(1)                  # container stopped: check again soon
            except NotFound:
                await asyncio.sleep(2)                  # target removed: wait for it to come back
            except Exception as exc:                    # Docker down
                delay = self.backoff.next()
                log.warning("logs: %s, retrying in %.0fs", short_error(exc), delay)
                await asyncio.sleep(delay)

    # --- runs in the helper thread --------------------------------------------

    def _follow(self) -> None:
        container = docker.from_env().containers.get(self.name)
        kwargs = {"stream": True, "follow": True, "timestamps": True}
        if not self.last_ts:
            kwargs["tail"] = 50                         # first attach: a little history, not all of it
        buffer = b""
        for chunk in container.logs(**kwargs):         # waits here for the next output
            buffer += chunk
            *lines, buffer = buffer.split(b"\n")
            for raw in lines:
                self._handle(raw.decode("utf-8", "replace"))
        if buffer:
            self._handle(buffer.decode("utf-8", "replace"))

    def _handle(self, raw: str) -> None:
        ts, _, text = raw.partition(" ")                # "2026-12-16T21:16:19.678Z  INFO: ..."
        if ts <= self.last_ts:
            return                                      # already read before re-attaching
        self.last_ts = ts
        self.loop.call_soon_threadsafe(self._on_line, text, docker_time(ts), ts >= self.watch_from)

    # --- runs on the event loop ------------------------------------------------

    def _on_line(self, text: str, at: float | None, analyse: bool) -> None:
        self.log_bus.publish(text)
        if analyse:
            self.detector.on_log_line(text, at)
