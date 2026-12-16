"""HTTP prober: calls each configured URL of the target every few seconds.

Already async (httpx), so it needs no helper thread.
refused / timeout / 5xx -> crash      4xx -> suggestion      2xx / 3xx -> fine
"""

import asyncio
import logging
import time

import httpx

log = logging.getLogger("iow.observer.http")


class HttpProber:
    def __init__(self, cfg: dict, detector, state):
        self.cfg = cfg
        self.detector = detector
        self.state = state

    async def run(self) -> None:
        # Values are read from cfg on every round, so a live config reload applies at once.
        async with httpx.AsyncClient() as client:
            while True:
                for path in list(self.cfg["probe_urls"]):
                    await self._probe(client, path)
                await asyncio.sleep(self.cfg["probe_interval_s"])

    async def _probe(self, client: httpx.AsyncClient, path: str) -> None:
        status, error, started = None, None, time.monotonic()
        try:
            url = self.cfg["base_url"].rstrip("/") + path
            status = (await client.get(url, timeout=self.cfg["probe_timeout_s"])).status_code
        except httpx.TimeoutException:
            error = "timeout"
        except httpx.ConnectError:
            error = "refused"            # also "name not resolved" while the container is down
        except httpx.HTTPError as exc:
            error = type(exc).__name__
        ms = round((time.monotonic() - started) * 1000)
        self.state.http[path] = {"status": status, "error": error, "ms": ms, "ts": time.time()}
        self.detector.on_http(path, status, error)
