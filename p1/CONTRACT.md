# P1 → P2 / P3 contract

What the Observer (P1) gives you, and where your code plugs in. Everything runs in **one Python
process**: the `agent` container. P2 lives in `p2/`, P3 in `p3/`; both are importable (`import p2`).

## 1. Receive crash events

```python
from iow.bus import bus

async def wisdom_loop(detector):     # detector: see section 3
    inbox = bus.subscribe()          # your own queue: you get a copy of EVERY event
    while True:
        event = await inbox.get()    # a dict, see below
        if event["level"] != "crash":
            continue                 # suggestions are shown to humans, never patched
        ...
```

- `bus.subscribe()` returns an `asyncio.Queue`. Never call `bus.publish()` from a thread
  (the bus is not thread-safe); from a thread use `loop.call_soon_threadsafe(...)`.
- `bus.history()` returns the last 200 events (oldest first).
- Start your loop as a background task in `iow/main.py` → `lifespan()`, next to the Observer tasks:
  `asyncio.create_task(wisdom_loop(detector), name="wisdom_loop")`.

## 2. The event

```json
{
  "id": "crash-1797457059531-12",
  "level": "crash",
  "kind": "log_pattern",
  "signature": "ModuleNotFoundError:requests",
  "detail": "ModuleNotFoundError: No module named 'requests'",
  "ts": 1797457059.531,
  "time": "2026-12-16T21:37:39+00:00",
  "exit_code": null,
  "http_status": null,
  "url": null,
  "log_excerpt": ["Traceback (most recent call last):", "...", "ModuleNotFoundError: No module named 'requests'"]
}
```

| Field | Meaning |
|---|---|
| `level` | `crash` (heal it) or `suggestion` (a 4xx: show it, never patch it) |
| `kind` | **how** the problem showed up: `exit`, `log_pattern`, `restart_loop`, `http` |
| `signature` | **what** the problem is. One bug seen four ways = four events with the **same** signature |
| `log_excerpt` | the last 30 log lines when the event fired; the real error is the last line |

**Use `signature` for the P3 cooldown and single-flight.** One planted bug produces up to four
events (`log_pattern`, `exit`, `restart_loop`, `http`) that share one signature; if you key the
cooldown on the signature, you heal it once.

Signatures: `<ExceptionType>:<detail>` when the logs had a traceback
(`ModuleNotFoundError:requests`, `KeyError:DATABASE_URL`, `SyntaxError:items.py`), otherwise a
fallback built from plain facts: `exit:<code>`, `http:refused`, `http:timeout`, `http:503:/healthz`.
Suggestions: `http:404:/api/items`.

## 3. Read the target state

`GET /api/status` (or `request.app.state.target.to_dict()` in Python):
`state` (`running` / `restarting` / `exited` / `missing`), `exit_code`, `restart_count`,
`docker_connected`, `http` (last result per probed URL), `crashes_seen`.

To decide "healed" after a patch (P3):

```python
detector.heal_restart()                               # 1. announce it, just BEFORE the restart
await asyncio.to_thread(container.restart)            # 2. blocking call, so in a thread
# 3. healed = no new crash event during the grace period, and state stays "running"
```

**Never skip `heal_restart()`.** The Observer reports a problem once per 60 s, so without it a patch
that did not work can look healed: the same crash comes back and nothing is published. The call
makes the Observer ignore the old code until the target starts, then forget past crashes, so every
crash event you receive after the restart comes from your patched code. Call it from the event loop,
never from a thread. Call it before the restart that follows a rollback too.

`detector` is created in `iow/main.py` → `lifespan()`: pass it to your loop, `wisdom_loop(detector)`.

## 4. Configuration

`iow.config.yml` lives at the **root of the target repo** (`/target/iow.config.yml` in the agent).
The `observer:` section is P1's. Fill yours:

```yaml
analyst:
  ...                 # P2
loop:
  grace_period_s: 10  # P3: all timing values MUST be here (subject V.3)
  cooldown_s: 300
  max_per_hour: 6
  hard_cap: 20
  kill_switch: false
```

```python
from iow import config
grace = config.current["loop"]["grace_period_s"]   # read it when you need it
```

The agent **reloads the file live** (checked every 2 s), updating `config.current` in place.
Read values when you use them; do not copy them once at import time. Add defaults for your keys
in `iow/config.py` → `DEFAULTS`, so a missing key never crashes the agent.
A wrong value (`3s` instead of `3`, a bad regex) rejects the whole edit and the previous values stay.
Add the checks for your section in `iow/config.py` → `validate()`.
A reviewer edits the file with `make config`, which commits the change in the target repo. That can
happen **during** a heal, so your rollback must leave this file alone (see section 5).

## 5. The target repository

- Path in the agent: `/target` (a Docker named volume, `iow_target-src`), a git repo on `main`.
- The first commit is the clean code (`seed: clean target code`).
- **Planted bugs are commits** (`demo: plant import bug`). Your pre-loop snapshot is `HEAD` at
  the start of the loop; rolling back to it keeps the bug, which is what the subject asks for.
- **Roll back every file except `iow.config.yml`**, never with `git reset --hard`: a reviewer may have
  switched on `kill_switch` after your snapshot, and a reset would switch it off again. Commit the
  patch before testing it, then to undo it:
  `git restore --source=<snapshot> --staged --worktree -- . ':!iow.config.yml'` and `git commit`.
- The agent runs as UID 1000, like the target. Write files as this user (the default), never as root,
  or the target cannot read its own code. `git` works as is (`safe.directory` is set).
- Restart the target from Python: `docker.from_env().containers.get("iow-target").restart()`,
  after `detector.heal_restart()` (section 3).

## 6. Ollama

`http://ollama:11434` inside the compose network (`OLLAMA_URL` env var). The model
`qwen2.5-coder:1.5b` is pulled on the first `make up` and kept in the `ollama-models` volume.
P1 never calls it.

## 7. Dashboard tabs

One file: `p1/agent/iow/web/index.html`. The **Analyst** and **Wisdom Loop** tabs are already
there (search for `P2:` / `P3:` comments); replace the content of `#panel-analyst` / `#panel-loop`.
Add your API routes with a FastAPI `APIRouter` and `app.include_router(...)` in `iow/main.py`.
Live events in the browser: `new EventSource("/api/events")`, listen for `"event"`.

## 8. Commands

| Command | What it does |
|---|---|
| `make test` | runs `p1/agent/tests` in Docker (add yours there) |
| `make bug-import` / `bug-env` / `bug-syntax` / `bug-route` | plant a demo bug (commit + restart) |
| `make unbug` | restore the original code (as a new commit) |
| `make reset` | throw away the target repo and re-seed it from the image |
| `make config` | edit `iow.config.yml`, applied live |
| `make shell` | shell in the agent as UID 1000 (`cd /target`) |
