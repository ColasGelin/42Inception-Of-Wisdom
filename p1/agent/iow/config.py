"""Loads iow.config.yml from the target project root, and reloads it live when it changes.

Every value has a default here, so a missing file or a missing key never stops the agent.
The file wins over the defaults, key by key.
A file with a wrong value is rejected as a whole, before anything is applied (see validate).

`current` is THE live config of the process. Components keep a reference to its sections
(e.g. current["observer"]); a reload updates those dicts in place, so they see new values
without a restart. P2 / P3 should read their values from config.current["analyst"] / ["loop"]
at the moment they need them, not copy them at import time.
"""

import asyncio
import copy
import logging
import os
import re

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
        "heal_restart_timeout_s": 30,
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
        if value is None and isinstance(out.get(key), dict):
            continue                       # "observer:" with every line commented out: keep the defaults
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def _number(value, minimum: float = 0, whole: bool = False) -> bool:
    kinds = int if whole else (int, float)
    return isinstance(value, kinds) and not isinstance(value, bool) and value >= minimum


def validate(cfg: dict) -> None:
    """Raise ValueError naming the first wrong value. P2 / P3: add the checks for your section here."""
    def check(ok: bool, key: str, expected: str) -> None:
        if not ok:
            raise ValueError(f"{key} must be {expected}")

    for section in DEFAULTS:
        check(isinstance(cfg[section], dict), section, "a mapping")

    obs = cfg["observer"]
    check(isinstance(obs["container"], str) and obs["container"], "observer.container", "a container name")
    check(isinstance(obs["base_url"], str) and obs["base_url"].startswith(("http://", "https://")),
          "observer.base_url", "a URL starting with http:// or https://")
    check(isinstance(obs["probe_urls"], list)
          and all(isinstance(p, str) and p.startswith("/") for p in obs["probe_urls"]),
          "observer.probe_urls", "a list of paths starting with /")

    for key in ("probe_interval_s", "probe_timeout_s"):
        check(_number(obs[key], minimum=0.1), f"observer.{key}", "a number of seconds, at least 0.1 (3, not 3s)")
    for key in ("dedup_window_s", "suggestion_window_s", "heal_restart_timeout_s"):
        check(_number(obs[key]), f"observer.{key}", "a number of seconds (60, not 60s)")
    for key in ("http_failure_threshold", "log_buffer_lines", "log_excerpt_lines"):
        check(_number(obs[key], minimum=1, whole=True), f"observer.{key}", "a whole number, at least 1")

    loop = obs["restart_loop"]
    check(isinstance(loop, dict), "observer.restart_loop", "a mapping")
    check(_number(loop["count"], minimum=1, whole=True), "observer.restart_loop.count", "a whole number, at least 1")
    check(_number(loop["window_s"]), "observer.restart_loop.window_s", "a number of seconds (60, not 60s)")

    patterns = obs["error_patterns"]
    check(isinstance(patterns, list) and all(isinstance(p, str) for p in patterns),
          "observer.error_patterns", "a list of regular expressions")
    for pattern in patterns:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"observer.error_patterns: {pattern!r} is not a valid regex ({exc})") from None


def load_strict(path: str = CONFIG_PATH) -> dict:
    """Read, merge and check the file. Raises on a missing file, bad YAML or a wrong value."""
    with open(path) as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError("top level must be a mapping")
    cfg = _merge(DEFAULTS, data)
    validate(cfg)
    return cfg


def load(path: str = CONFIG_PATH) -> dict:
    """First load at startup: falls back to DEFAULTS on any error, then becomes `current`."""
    try:
        new = load_strict(path)
        log.info("config loaded from %s", path)
    except FileNotFoundError:
        log.warning("config %s not found, using defaults", path)
        new = copy.deepcopy(DEFAULTS)
    except Exception as exc:  # bad YAML or a wrong value must not kill the agent
        log.error("config %s rejected (%s), using defaults", path, exc)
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
