# One image for every server; docker-compose.yml picks the module to run.
FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY gateway ./gateway
COPY servers ./servers
RUN pip install --no-cache-dir -e . \
    && useradd --uid 1000 --create-home app

# Unprivileged user; uid 1000 matches the usual host user, so files in ./data stay writable.
USER app

ENV MCP_TRANSPORT=streamable-http \
    MCP_HOST=0.0.0.0 \
    PYTHONUNBUFFERED=1
