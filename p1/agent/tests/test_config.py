import asyncio
from pathlib import Path

import pytest

from iow import config


@pytest.fixture
def cfg_file(tmp_path):
    path = tmp_path / "iow.config.yml"
    path.write_text("observer:\n  probe_interval_s: 3\n")
    return path


def test_missing_keys_get_defaults(cfg_file):
    cfg = config.load(str(cfg_file))

    assert cfg["observer"]["probe_interval_s"] == 3
    assert cfg["observer"]["dedup_window_s"] == config.DEFAULTS["observer"]["dedup_window_s"]


def test_missing_file_falls_back_to_defaults(tmp_path):
    cfg = config.load(str(tmp_path / "nope.yml"))

    assert cfg["observer"] == config.DEFAULTS["observer"]


def test_reload_updates_held_sections_in_place(cfg_file):
    observer = config.load(str(cfg_file))["observer"]   # what a component keeps a reference to
    cfg_file.write_text("observer:\n  probe_interval_s: 9\n")

    config.apply(config.load_strict(str(cfg_file)))

    assert observer["probe_interval_s"] == 9


async def test_watch_applies_an_edit_and_rejects_broken_yaml(cfg_file):
    observer = config.load(str(cfg_file))["observer"]
    changes = []
    task = asyncio.create_task(config.watch(lambda: changes.append(1), path=str(cfg_file), interval_s=0.01))

    await asyncio.sleep(0.05)
    cfg_file.write_text("observer:\n  probe_interval_s: 7\n")
    await asyncio.sleep(0.05)
    assert observer["probe_interval_s"] == 7

    cfg_file.write_text("observer: [this is: not valid")
    await asyncio.sleep(0.05)
    assert observer["probe_interval_s"] == 7          # broken edit: previous values kept
    assert len(changes) == 1

    task.cancel()


@pytest.mark.parametrize("line", [
    "probe_interval_s: 3s",
    "probe_interval_s: 0",
    "probe_urls: [healthz]",
    "probe_urls: /healthz",
    "base_url: target:8000",
    "http_failure_threshold: 1.5",
    "dedup_window_s: true",
    "restart_loop: 3",
    "restart_loop: {count: many}",
    'error_patterns: ["("]',
])
def test_a_wrong_value_is_rejected_and_named(cfg_file, line):
    cfg_file.write_text(f"observer:\n  {line}\n")

    with pytest.raises(ValueError, match=line.split(":")[0]):
        config.load_strict(str(cfg_file))


def test_a_wrong_value_at_startup_falls_back_to_defaults(cfg_file):
    cfg_file.write_text('observer:\n  error_patterns: ["("]\n')

    assert config.load(str(cfg_file))["observer"] == config.DEFAULTS["observer"]


def test_an_empty_section_keeps_the_defaults(cfg_file):
    cfg_file.write_text("observer:\nloop:\n")

    assert config.load_strict(str(cfg_file)) == config.DEFAULTS


async def test_watch_keeps_every_previous_value_when_one_is_wrong(cfg_file):
    observer = config.load(str(cfg_file))["observer"]
    task = asyncio.create_task(config.watch(lambda: None, path=str(cfg_file), interval_s=0.01))
    await asyncio.sleep(0.05)

    cfg_file.write_text('observer:\n  probe_interval_s: 9\n  error_patterns: ["("]\n')
    await asyncio.sleep(0.05)

    assert observer["probe_interval_s"] == 3
    assert not task.done()
    task.cancel()


def test_the_config_shipped_with_the_target_is_valid():
    config.load_strict(str(Path(__file__).parents[2] / "target/app/iow.config.yml"))
