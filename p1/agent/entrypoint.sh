#!/bin/sh
# Runs as root for a few lines, then hands over to UID 1000 for good (privilege drop).
#
# Why: the Docker socket belongs to root and a "docker" group whose number differs per machine.
# We read that number from the socket itself, give iow that group, and drop root.
set -eu

SOCK=/var/run/docker.sock

if [ "$(id -u)" = "0" ]; then
    if [ -S "$SOCK" ]; then
        SOCK_GID=$(stat -c %g "$SOCK")
        if [ "$SOCK_GID" = "0" ]; then
            # Socket owned by root:root (some setups): join group 0 to reach it.
            usermod -aG root iow
        else
            getent group "$SOCK_GID" >/dev/null || groupadd -g "$SOCK_GID" dockersock
            usermod -aG "$(getent group "$SOCK_GID" | cut -d: -f1)" iow
        fi
    else
        echo "entrypoint: $SOCK not mounted; the Observer will report docker as disconnected" >&2
    fi
    # setpriv changes the user but not the environment: HOME must follow, or git reads /root.
    export HOME=/home/iow USER=iow
    exec setpriv --reuid=iow --regid=iow --init-groups "$@"
fi

exec "$@"
