#!/bin/sh
# target-init: fill the code volume with the clean target code, once.
# Runs before the target and the agent start. Does nothing if the volume is already a repository,
# so a restart never erases auto-heal commits or the index the agent built.
set -eu

SRC=/src

if [ -d "$SRC/.git" ]; then
    echo "seed: volume already seeded ($(git -C "$SRC" rev-parse --short HEAD)), nothing to do"
    exit 0
fi

echo "seed: copying clean code into the volume"
cp -a /seed/. "$SRC/"

cd "$SRC"
git init -q -b main
git -c user.name="iow-seed" -c user.email="iow-seed@localhost" add -A
git -c user.name="iow-seed" -c user.email="iow-seed@localhost" commit -q -m "seed: clean target code"
echo "seed: repository created at $(git rev-parse --short HEAD)"
