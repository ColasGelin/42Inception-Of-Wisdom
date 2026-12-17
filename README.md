# Inception-of-Wisdom

A self-healing agent. It watches a small web service, notices when it breaks, finds the code
that probably caused it, asks a **local** LLM for a fix, applies and commits it, restarts the
service, and rolls back with Git if the fix did not work. Everything runs on this machine in Docker.

## Requirements

- Docker with Compose (the `docker compose` plugin or the standalone `docker-compose`)
- About 3 GB of disk for the model, the first start downloads it once

## Start and stop

```sh
make up      # build and start everything (first run: downloads the ~1 GB model)
make down    # stop (keeps the model, the target code and its history)
make help    # list every command
```

| What | Where |
|---|---|
| Dashboard | http://localhost:4242 (change with `IOW_PORT=xxxx make up`) |
| Demo target service | http://localhost:8000 (change with `TARGET_PORT=xxxx make up`) |

## Demo

Open the dashboard, then plant a bug from the **Demo** tab or the terminal:

```sh
make bug-import   # main.py imports a module that is not installed       → crash
make bug-env      # settings.py needs DATABASE_URL, which is not set     → crash
make bug-syntax   # items.py has a syntax error                          → crash
make bug-route    # /api/items is removed and answers 404                → suggestion only
make unbug        # put the original code back
```

A planted crash shows up in the **Observer** tab as up to four events (`log_pattern`, `exit`,
`restart_loop`, `http`) that share **one signature**, for example `ModuleNotFoundError:requests`.
A 404 shows up in **Suggestions**: a gap for a human, never patched automatically.

### Change a setting during the defense

```sh
make config       # edits iow.config.yml in the target repo; the agent applies it within 2 s
```

All timing values (probe interval, dedup windows, restart-loop rule, and P3's grace period,
cooldown, rate limit and hard cap) live in that file. Nothing needs a rebuild or a restart.

## How it is built

```
docker compose
├── target-init   copies the clean target code into a volume and makes it a git repo (runs once)
├── target        the demo FastAPI service, runs from that volume, restart: on-failure
├── ollama        local LLM runtime (qwen2.5-coder:1.5b, < 3B parameters)
├── ollama-pull   downloads the model on the first start only
└── agent         one Python process, dashboard on :8080 inside the network
    ├── P1 Observer     p1/agent/iow/observer   Docker events + logs + HTTP probes → events
    ├── P2 Analyst      p2/                     ChromaDB index + diagnosis
    └── P3 Wisdom Loop  p3/                     patch, commit, restart, verify, roll back
```

| Folder | Content |
|---|---|
| `p1/` | Observer, compose file, target service, agent image, dashboard. Contract for P2/P3: [`p1/CONTRACT.md`](p1/CONTRACT.md) |
| `p2/` | Analyst |
| `p3/` | Wisdom Loop |

### The Observer (P1)

- **Docker events** (start, die) give the state, the exit code and restart loops (3 restarts in 60 s).
- **Logs** are streamed live; a traceback becomes a signature such as `KeyError:DATABASE_URL`.
- **HTTP probes** call `/`, `/healthz` and `/api/items` every 3 s: refused, timeout or 5xx twice
  in a row is a crash; a 4xx is a suggestion.
- **Deduplication:** each (kind, signature) is reported once per 60 s (10 min for suggestions).
- **Resilience:** if Docker disconnects, the agent keeps running and retries after 1, 2, 4 … 30 s.

## Security: the Docker socket

The agent mounts `/var/run/docker.sock` to watch and restart the target. **Access to this socket
is equivalent to root on the host.** Treat the `iow-agent` image as privileged software:

- never push it to a public registry;
- the agent process itself runs as an unprivileged user (UID 1000) that only joins the socket's group;
- it talks only to the local Docker daemon, the target and the local Ollama. No remote LLM is ever called.

## What is never committed

Model weights, embedding models and ChromaDB data live in Docker volumes (`ollama-models`,
`target-src`), never in this repository. `.gitignore` blocks local copies.

```sh
make fclean   # remove containers, images and volumes, including the downloaded model
```

## Tests

```sh
make test     # unit tests, run inside the agent image
```
