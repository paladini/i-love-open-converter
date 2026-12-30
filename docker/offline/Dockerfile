# Test-only layer over the already-built Essentials image. Never publish this stage.
ARG APP_IMAGE=iloc-essentials:ci
FROM ${APP_IMAGE}
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /bin/
COPY pyproject.toml uv.lock /qa/
WORKDIR /qa
RUN uv sync --locked --only-group dev --no-install-project \
    && apt-get update \
    && apt-get install -y --no-install-recommends chromium-headless-shell strace \
    && rm -rf /var/lib/apt/lists/*
COPY docker/offline/check.py /qa/
ENV DATA_DIR=/tmp/iloc WORKER_POLL_SECONDS=0.1
CMD ["/app/.venv/bin/python", "/qa/check.py"]
