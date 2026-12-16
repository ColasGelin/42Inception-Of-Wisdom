"""Loads iow.config.yml from the target project root, and reloads it live when it changes.

Every value has a default here, so a missing file or a missing key never stops the agent.
The file wins over the defaults, key by key.

`current` is THE live config of the process. Components keep a reference to its sections
(e.g. current["observer"]); a reload updates those dicts in place, so they see new values
without a restart. P2 / P3 should read their values from config.current["analyst"] / ["loop"]
at the moment they need them, not copy them at import time.
"""

import asyncio
import copy
import logging
import os

import yaml

log = logging.getLogger("iow.config")

CONFIG_PATH = os.environ.get("IOW_CONFIG", "/target/iow.config.yml")

DEFAULTS = {
    "observer": {
        "container": "iow-target",
        "base_url": "http://target:8000",
        "probe_urls": ["/", "/healthz"],
        "probe_interval_s": 3,
        "probe_timeout_s": 2,
        "http_failure_threshold": 2,
        "error_patterns": ["Traceback", r"\w+Error:", r"\w+Exception:"],
        "restart_loop": {"count": 3, "window_s": 60},
        "dedup_window_s": 60,
        "suggestion_window_s": 600,
        "log_buffer_lines": 500,
        "log_excerpt_lines": 30,
    },
    "analyst": {},
    "loop": {},
}

current: dict = copy.deepcopy(DEFAULTS)


def _merge(base: dict, override: dict) -> dict:
    """Return base with override applied on top, recursing into nested dicts."""
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_strict(path: str = CONFIG_PATH) -> dict:
    """Read and merge the file. Raises on a missing file or bad YAML."""
    with open(path) as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError("top level must be a mapping")
    return _merge(DEFAULTS, data)


def load(path: str = CONFIG_PATH) -> dict:
    """First load at startup: falls back to DEFAULTS on any error, then becomes `current`."""
    try:
        new = load_strict(path)
        log.info("config loaded from %s", path)
    except FileNotFoundError:
        log.warning("config %s not found, using defaults", path)
        new = copy.deepcopy(DEFAULTS)
    except Exception as exc:  # bad YAML must not kill the agent
        log.error("config %s unreadable (%s), using defaults", path, exc)
        new = copy.deepcopy(DEFAULTS)
    apply(new)
    return current


def apply(new: dict) -> None:
    """Copy `new` into `current` IN PLACE, so every holder of a section sees the new values."""
    for key, value in new.items():
        if isinstance(value, dict) and isinstance(current.get(key), dict):
            current[key].clear()
            current[key].update(value)
        else:
            current[key] = value


async def watch(on_change, path: str = CONFIG_PATH, interval_s: float = 2.0) -> None:
    """Re-read the file whenever its modification time changes. A broken edit keeps the old values."""
    last = os.stat(path).st_mtime if os.path.exists(path) else None
    while True:
        await asyncio.sleep(interval_s)
        try:
            mtime = os.stat(path).st_mtime
        except FileNotFoundError:
            continue
        if mtime == last:
            continue
        last = mtime
        try:
            apply(load_strict(path))
            log.info("config reloaded from %s", path)
            on_change()
        except Exception as exc:
            log.error("config edit rejected (%s), keeping the previous values", exc)
