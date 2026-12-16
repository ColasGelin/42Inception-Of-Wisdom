import asyncio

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
