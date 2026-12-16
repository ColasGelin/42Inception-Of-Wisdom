"""Loads iow.config.yml from the target project root.

Every value has a default here, so a missing file or a missing key never stops the agent.
The file wins over the defaults, key by key.
"""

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


def _merge(base: dict, override: dict) -> dict:
    """Return base with override applied on top, recursing into nested dicts."""
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load(path: str = CONFIG_PATH) -> dict:
    """Read the YAML file and merge it over DEFAULTS. Falls back to DEFAULTS on any error."""
    try:
        with open(path) as f:
            data = yaml.safe_load(f) or {}
        if not isinstance(data, dict):
            raise ValueError("top level must be a mapping")
        log.info("config loaded from %s", path)
        return _merge(DEFAULTS, data)
    except FileNotFoundError:
        log.warning("config %s not found, using defaults", path)
    except Exception as exc:  # bad YAML must not kill the agent
        log.error("config %s unreadable (%s), using defaults", path, exc)
    return copy.deepcopy(DEFAULTS)
