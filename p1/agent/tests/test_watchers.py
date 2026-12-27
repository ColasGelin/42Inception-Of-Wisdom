import asyncio
import copy

from iow.config import DEFAULTS
from iow.observer.http_probe import HttpProber
from iow.observer.log_watch import docker_time
from iow.observer.state import TargetState


class FakeDetector:
    def __init__(self):
        self.calls = []

    def on_http(self, path, status, error):
        self.calls.append((path, error))


async def test_probing_survives_an_unusable_url_and_does_not_blame_the_target():
    cfg = copy.deepcopy(DEFAULTS["observer"])
    cfg.update(base_url="http://target:notaport", probe_urls=["/"], probe_interval_s=0.01)
    det = FakeDetector()
    task = asyncio.create_task(HttpProber(cfg, det, TargetState("t")).run())
    await asyncio.sleep(0.1)
    assert not task.done() and det.calls == []

    cfg["base_url"] = "http://127.0.0.1:9"      # fixed: probing goes on by itself (nothing listens there)
    await asyncio.sleep(0.3)
    task.cancel()

    assert ("/", "refused") in det.calls


def test_docker_time_reads_nanoseconds_and_refuses_garbage():
    assert docker_time("1970-01-01T00:00:01.500000999Z") == 1.5
    assert docker_time("not-a-date") is None
