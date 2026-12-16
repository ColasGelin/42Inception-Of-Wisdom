# Build context = repository root (see docker-compose.yml), so p1, p2 and p3 all go in one image.
FROM python:3.12-slim

# git: P3 commits and rolls back. setpriv (util-linux): drops root in entrypoint.sh. nano: make config.
RUN apt-get update && apt-get install -y --no-install-recommends git util-linux nano \
    && rm -rf /var/lib/apt/lists/*

COPY p1/agent/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Same UID as the target: files the agent writes in the code volume stay readable by the target.
# /target is the code volume mount point; owned by iow so the named volume is writable.
RUN useradd --uid 1000 --create-home iow \
    && mkdir -p /target && chown iow:iow /target \
    && git config --system --add safe.directory /target

COPY --chown=iow:iow p1 /app/p1
COPY --chown=iow:iow p2 /app/p2
COPY --chown=iow:iow p3 /app/p3
RUN chmod +x /app/p1/agent/entrypoint.sh /app/p1/agent/edit_config.sh

# "import iow" finds p1/agent/iow; "import p2" / "import p3" find the mates' packages.
ENV PYTHONPATH=/app/p1/agent:/app \
    PYTHONUNBUFFERED=1 \
    IOW_CONFIG=/target/iow.config.yml
WORKDIR /app/p1/agent
EXPOSE 8080

# Starts as root only to join the Docker socket's group, then runs as iow (UID 1000).
ENTRYPOINT ["/app/p1/agent/entrypoint.sh"]
CMD ["uvicorn", "iow.main:app", "--host", "0.0.0.0", "--port", "8080"]
