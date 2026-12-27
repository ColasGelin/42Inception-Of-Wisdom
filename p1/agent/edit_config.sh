#!/bin/sh
# make config: edit iow.config.yml inside the code volume, then commit it in the target repo.
# The agent reloads it within 2 s. Committing matters: P3 rolls back with git, and an
# uncommitted edit would be thrown away by the first rollback.
set -eu

cd /target
${EDITOR:-nano} iow.config.yml

# Same check as the agent's: a wrong value is refused here instead of being committed.
if ! python3 -c 'import sys; from iow import config
try: config.load_strict("iow.config.yml")
except Exception as exc: sys.exit(f"config: rejected: {exc}")'; then
    echo "config: not committed, the agent keeps its previous values; run make config again to fix it" >&2
    exit 1
fi

if git diff --quiet -- iow.config.yml; then
    echo "config: no change"
else
    git -c user.name="iow-config" -c user.email="iow-config@localhost" commit -q -m "config: edit iow.config.yml" -- iow.config.yml
    echo "config: saved and committed as $(git rev-parse --short HEAD); the agent applies it within 2 s"
fi
