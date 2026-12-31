# Docker Standard Multi-Stage Build

- [Complete Dockerfile](#complete-dockerfile)
- [Key Decisions](#key-decisions)
- [Standard vs Distroless](#standard-vs-distroless)

Multi-stage Dockerfile using `python:slim` when a shell is required for debugging or exec probes. For production, prefer [docker-distroless.md](docker-distroless.md).

## Complete Dockerfile

```dockerfile
# syntax=docker/dockerfile:1
ARG PYTHON_VERSION=3.13
ARG DEBIAN_VERSION=trixie
ARG BUILDER_IMAGE=python:${PYTHON_VERSION}-slim-${DEBIAN_VERSION}

FROM ${BUILDER_IMAGE} AS python-base

RUN --mount=type=cache,id=apt-cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,id=apt-lib,target=/var/lib/apt,sharing=locked \
    apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends tini ca-certificates \
    && rm -rf /var/log/* /tmp/* \
    && mkdir -p /workspace/app

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
COPY --from=oven/bun:latest /usr/local/bin/bun /usr/local/bin/bun

FROM python-base AS builder

ARG UV_INSTALL_ARGS="--no-dev"

ENV GRPC_PYTHON_BUILD_WITH_CYTHON=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_SYSTEM_PYTHON=1 \
    PATH="/workspace/app/.venv/bin:/usr/local/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PYTHONHASHSEED=random \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    DATABASE_POOL_DISABLED=true \
    SAQ_USE_SERVER_LIFESPAN=false \
    SAQ_WEB_ENABLED=false

RUN --mount=type=cache,id=apt-cache-builder,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,id=apt-lib-builder,target=/var/lib/apt,sharing=locked \
    apt-get install -y --no-install-recommends build-essential curl git \
    && rm -rf /var/log/* /tmp/*

WORKDIR /workspace/app

COPY pyproject.toml uv.lock README.md ./
COPY src/js/web/package.json src/js/web/bun.lock ./src/js/web/

WORKDIR /workspace/app/src/js/web
RUN bun install --frozen-lockfile
WORKDIR /workspace/app

RUN --mount=type=cache,id=uv-cache,target=/root/.cache/uv \
    uv venv \
    && uv sync ${UV_INSTALL_ARGS} --frozen --no-install-project --no-editable \
    && uv export ${UV_INSTALL_ARGS} --frozen --no-hashes --no-emit-project \
       --output-file=requirements.txt

COPY src/ ./src/

RUN --mount=type=cache,id=uv-cache,target=/root/.cache/uv \
    uv run app assets build \
    && uv sync ${UV_INSTALL_ARGS} --frozen --no-editable \
    && uv build --wheel --clear

FROM python-base AS runtime

ARG LITESTAR_APP="app.server.asgi:create_app"

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PATH="/workspace/app/.venv/bin:/usr/local/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PYTHONHASHSEED=random \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    LITESTAR_APP="${LITESTAR_APP}"

RUN groupadd --system --gid 65532 nonroot \
    && useradd --no-create-home --system --uid 65532 --gid 65532 nonroot \
    && mkdir -p /workspace/app \
    && chown -R nonroot:nonroot /workspace

COPY --from=builder --chown=65532:65532 /workspace/app/requirements.txt /tmp/requirements.txt
COPY --from=builder --chown=65532:65532 /workspace/app/dist/*.whl /tmp/

WORKDIR /workspace/app

RUN --mount=type=cache,id=uv-cache,target=/root/.cache/uv \
    uv venv /workspace/app/.venv \
    && uv pip install --quiet --no-cache-dir --no-deps --requirement=/tmp/requirements.txt \
    && uv pip install --quiet --no-cache-dir --no-deps /tmp/*.whl \
    && rm -rf /tmp/* \
    && chown -R nonroot:nonroot /workspace/app

USER nonroot
STOPSIGNAL SIGINT
EXPOSE 8000

ENTRYPOINT ["tini", "--"]
CMD ["litestar", "run", "--host", "0.0.0.0", "--port", "8000"]
```

## Key Decisions

| Decision | Rationale |
| --- | --- |
| `--mount=type=cache` on apt + uv | Faster rebuilds (unsupported on Railway; use distroless variant) |
| `uv build --wheel --clear` | Runtime installs a built wheel, not an editable checkout |
| `UV_COMPILE_BYTECODE=1` | Pre-compiles `.pyc` to trim cold-start latency |
| `UV_LINK_MODE=copy` | Overlay filesystems disallow hardlinks |
| `tini` + `STOPSIGNAL SIGINT` | Proper PID 1 signal forwarding and Granian graceful drain |
| Non-root UID `65532` | Matches distroless `nonroot` |

## Standard vs Distroless

| Need | Standard | Distroless |
| --- | --- | --- |
| Shell access / exec probes | Yes | No |
| CVE surface / size | Moderate / ~150-200MB | **Minimal / ~80-120MB** |
| Production default | Acceptable | **Preferred** |
