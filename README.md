# Inception-of-Wisdom

A self-healing agent that watches a small service, finds the code behind a crash, asks a local LLM for a fix, applies it, and rolls back with Git when the fix does not work. Everything runs locally in Docker.

## Start

```sh
make up      # build and start everything
make help    # list every target
make down    # stop
```

- Dashboard: http://localhost:4242 (change with `IOW_PORT=xxxx make up`)
- Target service: http://localhost:8000 (change with `TARGET_PORT=xxxx make up`)

## Layout

| Folder | Part |
|---|---|
| `p1/` | Observer + shared base: compose, target app, agent container, dashboard |
| `p2/` | Analyst |
| `p3/` | Wisdom Loop |

*(Full documentation is written in the last step of P1.)*
