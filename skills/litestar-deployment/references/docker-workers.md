# Docker Background Worker Containers

- [Web vs Worker Differences](#web-vs-worker-differences)
- [Worker Dockerfile](#worker-dockerfile)
- [Worker CLI Commands](#worker-cli-commands)
- [Railway and Compose](#railway-and-compose)
- [Kubernetes Worker and Maintenance CronJob](#kubernetes-worker-and-maintenance-cronjob)

Dedicated container patterns for `litestar-saq` workers and `litestar-queues` task workers or event-stream consumers. Both reuse the distroless build through `runtime-prep` and override only `CMD`.

## Web vs Worker Differences

| Property | Web container | `litestar-saq` worker | `litestar-queues` worker / consumer |
| --- | --- | --- | --- |
| `CMD` | `litestar run --host 0.0.0.0` | `litestar workers run` | `litestar queues run` or `run-consumer` |
| `EXPOSE` | `8000` | None | None |
| Health probes | HTTP `/health` | Process restart (or private port) | Process restart (or private port) |
| Scaling trigger | Request rate / CPU | Redis queue depth / CPU | DB queue depth / broker lag / CPU |
| Lifespan env | `SAQ_USE_SERVER_LIFESPAN=false` | `SAQ_USE_SERVER_LIFESPAN=false` | Managed by `QueuePlugin` CLI |

## Worker Dockerfile

Reuse stages 1–3 from [docker-distroless.md](docker-distroless.md), then replace Stage 4:

```dockerfile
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
    LITESTAR_APP="${LITESTAR_APP}" \
    SAQ_USE_SERVER_LIFESPAN=false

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
ENTRYPOINT ["/usr/local/bin/tini", "--"]

# litestar-saq:
CMD ["litestar", "workers", "run"]
# litestar-queues worker:
# CMD ["litestar", "queues", "run", "--max-concurrency", "10", "--drain-timeout", "30.0"]
# litestar-queues stream consumer:
# CMD ["litestar", "queues", "run-consumer", "--backend", "pubsub", "--drain-timeout", "30.0"]
```

## Worker CLI Commands

### `litestar-saq` (Redis / Valkey)

Set `SAQ_USE_SERVER_LIFESPAN=false` in both web and worker containers so SAQ manages its own lifecycle independently of the HTTP server (see `litestar-saq`).

### `litestar-queues` (Persistent Backends and Streams)

Standalone CLI commands reject `memory` and `ephemeral` backends (see `litestar-queues`):

| Command | Role | Key Flags |
| --- | --- | --- |
| `litestar queues run` | Poll persistent queue backends | `--queue`, `--max-concurrency`, `--drain-timeout` |
| `litestar queues run-consumer` | Event-stream consumer (`kafka`, `pubsub`, `rabbitmq`, `sqs`) | `--backend`, `--max-concurrency`, `--drain-timeout` |
| `litestar queues run-task` | One-shot serverless task execution (Cloud Run Jobs) | `--task-id`, `--config-factory`, `--task-modules` |
| `litestar queues run-maintenance` | Reconcile external tasks, recover stale tasks, prune history | `--phase <external\|stale\|terminal\|events>`, `--json` |
| `litestar queues status` | Inspect queue status counts | `--queue`, `--json` |
| `litestar queues scheduler-health` | Exit non-zero if canary task misses window | `--minutes` |

## Railway and Compose

Do **not** enable Railway serverless/sleep on worker services — Railway wakes services only on HTTP requests. Deploy the worker with `railway.worker.json`.

```yaml
worker:
  build:
    context: .
    dockerfile: tools/deploy/docker/Dockerfile.worker
  command: litestar workers run
  restart: always
  depends_on:
    db: { condition: service_healthy }
    cache: { condition: service_healthy }
  env_file: [.env.docker]
```

## Kubernetes Worker and Maintenance CronJob

Give workers a separate Deployment with `terminationGracePeriodSeconds: 120` (exceeding `--drain-timeout`), no public HTTP `EXPOSE`, and for `litestar-queues` pair with a `CronJob` running `litestar queues run-maintenance`.
