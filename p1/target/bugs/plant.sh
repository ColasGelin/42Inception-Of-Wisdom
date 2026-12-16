#!/bin/sh
# Plants one demo bug in the target code (the /target volume), commits it, restarts the target.
# Runs inside the agent container as iow (UID 1000): make bug-<name>, or the dashboard Demo tab.
#
# The bug is committed on purpose: P3 rolls back to "the commit before the heal loop started",
# which must be this buggy commit, not the clean seed (subject: rollback restores the exact state).
set -eu

BUG=${1:-}
REPO=/target
cd "$REPO"

case "$BUG" in
  import)   # crash: a module that is not installed
    grep -q '^import requests' main.py || sed -i '1i import requests' main.py
    ;;
  env)      # crash: a required environment variable that is not set
    grep -q 'DATABASE_URL' settings.py || \
      sed -i 's/^\(\s*\)self.greeting = .*/&\n\1self.database_url = os.environ["DATABASE_URL"]/' settings.py
    ;;
  syntax)   # crash: invalid Python
    sed -i 's/^def list_items():/def list_items(:/' items.py
    ;;
  route)    # gap, not a crash: /api/items now answers 404 (a suggestion)
    sed -i '/@router.get("\/api\/items")/d' items.py
    ;;
  clean)    # put the original code back, as a new commit (history stays linear)
    SEED=$(git rev-list --max-parents=0 HEAD)
    git checkout "$SEED" -- main.py settings.py items.py
    ;;
  *)
    echo "usage: plant.sh import|env|syntax|route|clean" >&2
    exit 2
    ;;
esac

if git diff --quiet HEAD; then
    echo "plant: $BUG already planted, nothing changed"
else
    if [ "$BUG" = clean ]; then MSG="demo: restore the original code"; else MSG="demo: plant $BUG bug"; fi
    git -c user.name="iow-demo" -c user.email="iow-demo@localhost" commit -qam "$MSG"
    echo "plant: $MSG ($(git rev-parse --short HEAD))"
fi

python3 -c "import docker; docker.from_env().containers.get('iow-target').restart(timeout=2)"
echo "plant: target restarted"
