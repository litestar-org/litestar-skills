# Railway Deployment

- [Service Configuration](#service-configuration)
- [Deploy Scripts](#deploy-scripts)
- [Environment Variables and Databases](#environment-variables-and-databases)
- [Dockerfile Constraints and CLI](#dockerfile-constraints-and-cli)

Deploy Litestar on Railway as two services from one repository: web API (`railway.app.json`) and non-sleeping background worker (`railway.worker.json`).

## Service Configuration

### `railway.app.json` (web API)

```json
{
  "$schema": "https://railway.com/railway.schema.json",
  "build": {
    "builder": "DOCKERFILE",
    "dockerfilePath": "tools/deploy/docker/Dockerfile.distroless"
  },
  "deploy": {
    "startCommand": "app run --host 0.0.0.0 --port $PORT",
    "healthcheckPath": "/health",
    "healthcheckTimeout": 30,
    "restartPolicyType": "ON_FAILURE",
    "restartPolicyMaxRetries": 5
  }
}
```

### `railway.worker.json` (background worker)

```json
{
  "$schema": "https://railway.com/railway.schema.json",
  "build": {
    "builder": "DOCKERFILE",
    "dockerfilePath": "tools/deploy/docker/Dockerfile.worker"
  },
  "deploy": {
    "startCommand": "app workers run",
    "restartPolicyType": "ON_FAILURE",
    "restartPolicyMaxRetries": 5
  }
}
```

For `litestar-queues`, set `"startCommand": "litestar queues run --max-concurrency 10 --drain-timeout 30.0"` (or `run-consumer --backend <broker>`). Omit `healthcheckPath` on workers and **disable Railway sleep/serverless** because workers poll queues rather than HTTP.

## Deploy Scripts

```bash
#!/usr/bin/env bash
set -euo pipefail

# advanced-alchemy: app database upgrade --no-prompt
# sqlspec:          app db upgrade --no-prompt
app database upgrade --no-prompt
exec app run --host 0.0.0.0 --port "${PORT:-8000}"
```

Worker entrypoint: `exec app workers run` (`litestar-saq`) or `exec litestar queues run` (`litestar-queues`).

## Environment Variables and Databases

```bash
LITESTAR_APP=app.server.asgi:create_app
SECRET_KEY=<generated-secret>
DATABASE_URL=postgresql+asyncpg://<railway-postgres-url>
SAQ_REDIS_URL=redis://<railway-redis-url>
LITESTAR_TRUSTED_PROXIES=*
DATABASE_POOL_DISABLED=true
SAQ_USE_SERVER_LIFESPAN=false
SAQ_WEB_ENABLED=false
```

Add managed PostgreSQL (`DATABASE_URL` auto-injected) and Redis (reference as `${{Redis.REDIS_URL}}`) services in the Railway project.

## Dockerfile Constraints and CLI

- Do not use BuildKit `--mount=type=cache`; Railway's builder rejects cache mounts. Use [docker-distroless.md](docker-distroless.md).
- Bind `--port $PORT` because Railway assigns `$PORT` dynamically.
- Ensure `/health` returns `200` within `healthcheckTimeout`.

```bash
npm install -g @railway/cli
railway login && railway link
railway up
railway logs
railway variables set SECRET_KEY=my-secret
```
