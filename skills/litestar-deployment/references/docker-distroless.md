# Docker Distroless Production Build

- [Complete Dockerfile](#complete-dockerfile)
- [Why Distroless and Four Stages](#why-distroless-and-four-stages)
- [Multi-Architecture Build](#multi-architecture-build)
- [Build-Time Env Vars and Railway](#build-time-env-vars-and-railway)
- [Pre-Extracted PyApp in Distroless](#pre-extracted-pyapp-in-distroless)

Preferred production Dockerfile using `gcr.io/distroless/cc-debian13:nonroot` (no shell, no package manager, multi-arch `amd64` + `arm64`).

## Complete Dockerfile

```dockerfile
# syntax=docker/dockerfile:1
ARG PYTHON_VERSION=3.13
ARG DEBIAN_VERSION=trixie
ARG BUILDER_IMAGE=python:${PYTHON_VERSION}-slim-${DEBIAN_VERSION}
ARG RUN_IMAGE=gcr.io/distroless/cc-debian13:nonroot

FROM ${BUILDER_IMAGE} AS python-base

RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends tini unzip ca-certificates \
    && rm -rf /var/cache/apt/archives/* /var/lib/apt/lists/* /var/log/* /tmp/*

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

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl git \
    && rm -rf /var/cache/apt/archives/* /var/lib/apt/lists/* /var/log/* /tmp/*

WORKDIR /workspace/app

COPY pyproject.toml uv.lock README.md ./
COPY src/js/web/package.json src/js/web/bun.lock ./src/js/web/

WORKDIR /workspace/app/src/js/web
RUN bun install --frozen-lockfile
WORKDIR /workspace/app

RUN uv venv \
    && uv sync ${UV_INSTALL_ARGS} --frozen --no-install-project --no-editable \
    && uv export ${UV_INSTALL_ARGS} --frozen --no-hashes --no-emit-project \
       --output-file=requirements.txt

COPY src/ ./src/

RUN uv run app assets build \
    && uv sync ${UV_INSTALL_ARGS} --frozen --no-editable \
    && uv build --wheel --clear

FROM python-base AS runtime-prep

ARG TARGETARCH

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

RUN groupadd --system --gid 65532 nonroot \
    && useradd --no-create-home --system --uid 65532 --gid 65532 nonroot \
    && mkdir -p /workspace/app /tmp-root \
    && chmod 1777 /tmp-root \
    && chown -R nonroot:nonroot /workspace /tmp-root

RUN python -m venv --copies /workspace/app/.venv

COPY --from=builder --chown=65532:65532 /workspace/app/requirements.txt /tmp/requirements.txt
COPY --from=builder --chown=65532:65532 /workspace/app/dist/*.whl /tmp/

WORKDIR /workspace/app

RUN uv pip install --quiet --no-cache-dir --no-deps --requirement=/tmp/requirements.txt \
    && uv pip install --quiet --no-cache-dir --no-deps /tmp/*.whl \
    && rm -rf /tmp/*

RUN ARCH_DIR=$([ "$TARGETARCH" = "arm64" ] && echo "aarch64-linux-gnu" || echo "x86_64-linux-gnu") \
    && mkdir -p /runtime-libs/lib /runtime-libs/usr/lib \
    && cp -a /lib/${ARCH_DIR} /runtime-libs/lib/ \
    && cp -a /usr/lib/${ARCH_DIR} /runtime-libs/usr/lib/ \
    && echo "${ARCH_DIR}" > /runtime-libs/arch

FROM ${RUN_IMAGE} AS runtime

ARG LITESTAR_APP="app.server.asgi:create_app"

ENV PATH="/workspace/app/.venv/bin:/usr/local/bin:$PATH" \
    TMPDIR=/tmp \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PYTHONHASHSEED=random \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    LITESTAR_APP="${LITESTAR_APP}"

COPY --from=runtime-prep --chown=65532:65532 /tmp-root /tmp
COPY --from=runtime-prep /usr/local/lib/ /usr/local/lib/
COPY --from=runtime-prep /usr/local/bin/python /usr/local/bin/python
COPY --from=runtime-prep /etc/ld.so.cache /etc/ld.so.cache
COPY --from=runtime-prep /usr/bin/tini /usr/local/bin/tini
COPY --from=runtime-prep /runtime-libs/lib/ /lib/
COPY --from=runtime-prep /runtime-libs/usr/lib/ /usr/lib/
COPY --from=runtime-prep /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/

WORKDIR /workspace/app
COPY --from=runtime-prep --chown=65532:65532 /workspace/app/.venv /workspace/app/.venv

STOPSIGNAL SIGINT
EXPOSE 8000

ENTRYPOINT ["/usr/local/bin/tini", "--"]
CMD ["litestar", "run", "--host", "0.0.0.0", "--port", "8000"]
```

## Why Distroless and Four Stages

| Property | `python:slim` | `distroless/cc-debian13` |
| --- | --- | --- |
| Shell / package manager | Yes | **None** |
| CVE surface / size | Moderate / ~150-200MB | **Minimal / ~80-120MB** |
| Health probes | exec or HTTP | **HTTP only** |

Distroless omits Python, so Stage 3 (`runtime-prep`) builds a venv with a **copied** Python binary (`--copies`) and collects architecture-specific shared libraries (`lib/x86_64-linux-gnu` or `lib/aarch64-linux-gnu`). Copying `/tmp-root` (`65532:65532`, `chmod 1777`) keeps `/tmp` writable for Granian `--log-config` temp files.

## Multi-Architecture Build

```bash
docker buildx build \
    --platform linux/amd64,linux/arm64 \
    -f Dockerfile.distroless \
    -t ghcr.io/myorg/myapp:v1.0.0 \
    --push .
```

BuildKit populates `TARGETARCH` automatically.

## Build-Time Env Vars and Railway

Set `DATABASE_POOL_DISABLED=true`, `SAQ_USE_SERVER_LIFESPAN=false`, and `SAQ_WEB_ENABLED=false` during image builds so `uv run app assets build` never opens live DB or Redis connections. This Dockerfile omits `--mount=type=cache`, making it compatible with Railway's builder.

## Pre-Extracted PyApp in Distroless

Pre-extract an offline PyApp binary during image build so runtime skips extraction and avoids read-only filesystem errors:

```dockerfile
FROM debian:trixie-slim AS pyapp-extract
RUN apt-get update && apt-get install -y --no-install-recommends tini ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 65532 nonroot \
    && useradd --no-create-home --system --uid 65532 --gid 65532 nonroot \
    && mkdir -p /app /tmp-root && chmod 1777 /tmp-root && chown -R 65532:65532 /app /tmp-root

COPY dist/app /usr/local/bin/app
RUN HOME=/app /usr/local/bin/app --help \
    && chown -R 65532:65532 /app

FROM gcr.io/distroless/cc-debian13:nonroot
ENV HOME=/app \
    TMPDIR=/tmp \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
COPY --from=pyapp-extract /usr/bin/tini /usr/local/bin/tini
COPY --from=pyapp-extract /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/
COPY --from=pyapp-extract --chown=65532:65532 /tmp-root /tmp
COPY --from=pyapp-extract --chown=65532:65532 /app /app

STOPSIGNAL SIGTERM
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/tini", "--"]
CMD ["/app/.app/runtime/bin/python", "-m", "app.cli", "run", "--host", "0.0.0.0", "--port", "8080"]
```

Invoke the extracted interpreter directly (`/app/.app/runtime/bin/python -m ...`) so `uv pip` console-script shebangs never break under UID `65532`.
