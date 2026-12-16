FROM python:3.12-slim

# git: used by seed.sh (target-init) to turn the code volume into a repository.
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

# Dependencies are baked into the image, not into the code volume.
# "requests" is deliberately NOT installed: the import bug relies on it.
COPY app/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Same UID as the agent, so both can read and write the shared code volume.
RUN useradd --uid 1000 --create-home iow

# The clean code is kept in the image at /seed; target-init copies it into the volume.
COPY --chown=iow:iow app/ /seed/
COPY seed.sh /usr/local/bin/seed.sh
# A new named volume takes the owner of its mount point in the image:
# creating /app and /src as iow makes the volume writable by UID 1000.
RUN chmod +x /usr/local/bin/seed.sh \
    && mkdir -p /app /src && chown iow:iow /app /src

USER iow
WORKDIR /app
EXPOSE 8000

# /app is the code volume (target-src). The app is loaded from it at every start.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--app-dir", "/app"]
