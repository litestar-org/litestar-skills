---
name: litestar-deployment
description: "Use when working with Dockerfile, compose, Railway, Cloud Run, GKE, systemd, Kubernetes, Terraform, deploy scripts, or granian/litestar run at runtime. Not for packaging artifacts."
---

# Litestar Deployment

Production deployment patterns for Litestar ASGI applications across Docker, Railway, Kubernetes/GKE, Cloud Run, and systemd. Covers multi-stage Dockerfiles, distroless images, worker containers, proxy headers, and health checks.

All deployment paths run **Granian** (`litestar-granian`) as the ASGI server, **uv** for Python dependencies, and **Bun** for frontend asset builds. For **producing** wheels, PyApp binaries, and release pipelines, see [litestar-build](../litestar-build/SKILL.md).

## Code Style Rules

- Run Granian via `litestar run` in every web `CMD`/entrypoint (never uvicorn unless Granian HTTP/2 is incompatible with the target).
- Configure runtime behavior via env-driven `@dataclass` settings — never hardcode secrets or DSNs.
- Follow Google Shell Style Guide (`set -euo pipefail`, quoted variables) in deploy scripts.

## Quick Reference

| Target | Reference | Key File |
| --- | --- | --- |
| Litestar App & Cloud IAP | [references/litestar-app.md](references/litestar-app.md) | `asgi.py`, `GoogleIAPConfig` |
| Docker (standard multi-stage) | [references/docker-standard.md](references/docker-standard.md) | `Dockerfile` |
| Docker (distroless & PyApp-in-distroless) | [references/docker-distroless.md](references/docker-distroless.md) | `Dockerfile.distroless` |
| Background worker container | [references/docker-workers.md](references/docker-workers.md) | `Dockerfile.worker` |
| Docker Compose (app + infra) | [references/docker-compose.md](references/docker-compose.md) | `docker-compose.yml` |
| Railway | [references/railway.md](references/railway.md) | `railway.app.json` |
| Kubernetes / GKE (Autopilot `Scale-Out`, ephemeral PVCs) | [references/kubernetes.md](references/kubernetes.md) | `deploy.py`, templates/ |
| Cloud Run (Services, Jobs, Direct VPC, Cloud Tasks) | [references/cloud-run.md](references/cloud-run.md) | `service.yaml` |
| systemd native | [references/systemd.md](references/systemd.md) | `litestar.service` |

### Container Entrypoints (Web, Workers, Migrators)

```dockerfile
# Web server (Granian via litestar-granian)
ENTRYPOINT ["tini", "--"]
CMD ["litestar", "run", "--host", "0.0.0.0", "--port", "8000", "--workers-kill-timeout", "20"]

# Worker - Option A (litestar-saq):    CMD ["litestar", "workers", "run"]
# Worker - Option B (litestar-queues): CMD ["litestar", "queues", "run", "--max-concurrency", "10", "--drain-timeout", "30.0"]
# Stream - (litestar-queues):          CMD ["litestar", "queues", "run-consumer", "--backend", "pubsub", "--drain-timeout", "30.0"]
# Migrator - advanced-alchemy:         CMD ["litestar", "database", "upgrade", "--no-prompt"]
# Migrator - sqlspec:                  CMD ["litestar", "db", "upgrade", "--no-prompt"]
```

### Cloud Platform & GKE Production Defaults

- **Cloud Run**: Use Direct VPC Egress (`vpc-access-egress: private-ranges-only`) for private DB/Redis access, mount an ephemeral `emptyDir` volume at `/work/tmp` (`TMPDIR=/work/tmp`), deploy Cloud Tasks push workers as internal-ingress services with OIDC invoker permissions plus Cloud Scheduler maintenance jobs (`queues run-maintenance`), and match IAP audience (`/projects/<NUM>/global/backendServices/<ID>` or `/projects/<NUM>/locations/<REG>/services/<SVC>`).
- **GKE Autopilot**: Select `cloud.google.com/compute-class: Scale-Out` for batch/DB-heavy pods, attach `ephemeral.volumeClaimTemplate` PVCs for isolated `/work/tmp` scratch storage, and expose a private worker health port (`8081/healthz`) when probes are needed.

### Core Runtime Environment Variables

```bash
LITESTAR_APP="app.server.asgi:create_app"
DATABASE_URL="postgresql+asyncpg://..."
SAQ_REDIS_URL="redis://cache:6379/0"         # when using litestar-saq
LITESTAR_TRUSTED_PROXIES="*"                 # proxy trust for litestar-vite behind Cloud Run / ingress
SECRET_KEY="..."
```

<workflow>

## Workflow

1. **Choose the deployment target**: Compose for local/staging; Railway for PaaS; GKE (`Scale-Out` + generic ephemeral PVCs) for sustained cluster workloads; Cloud Run Services + Jobs (Direct VPC Egress + `/work/tmp` ephemeral volumes) for serverless HTTP and isolated task execution; systemd for bare metal.
2. **Build the container image**: Start from `Dockerfile.distroless` (`gcr.io/distroless/cc-debian13:nonroot`, writable `/tmp` owned `65532:65532` + `TMPDIR=/tmp`), pinning `ARG PYTHON_VERSION=3.13` and building JS assets before `uv build --wheel --clear` (or pre-extracting PyApp under `HOME=/app`).
3. **Wire workers & migrations**: Run `litestar workers run` (`litestar-saq` with `SAQ_USE_SERVER_LIFESPAN=false`) or `litestar queues run` / `run-consumer` (`litestar-queues`) in dedicated worker containers (`terminationGracePeriodSeconds: 120`), or deploy private Cloud Tasks push workers + Cloud Run Jobs (`run-task` / `run-maintenance`). Run `litestar database upgrade --no-prompt` (`advanced-alchemy`) or `litestar db upgrade --no-prompt` (`sqlspec`) as a pre-rollout job.
4. **Configure probes, proxy headers & IAP**: Expose unauthenticated `/health`, trust proxy headers (`LITESTAR_TRUSTED_PROXIES` with `litestar-vite` or `granian.utils.proxies.wrap_asgi_with_proxy_headers` for API-only Granian apps), and match Cloud Run IAP audience format (`/projects/<NUM>/global/backendServices/<ID>` for HTTPS LB or `/projects/<NUM>/locations/<REG>/services/<SVC>` for direct IAP).
5. **Deploy with immutable tags**: Tag images by git SHA (never `latest` in prod) and roll out via `gcloud run deploy`, `kubectl apply`, or `railway up`.

</workflow>

<guardrails>

## Guardrails

- **Prefer distroless (`nonroot` UID `65532`) with writable `/tmp` (`TMPDIR=/tmp`)** — copy `/tmp` owned `65532:65532` (`chmod 1777`) into distroless so Granian temporary `--log-config` files and runtime temp writes succeed; use `slim` only when a shell is required.
- **Use `uv` with `UV_COMPILE_BYTECODE=1` and `UV_LINK_MODE=copy`** — build assets and wheels inside Docker (never mount host `node_modules`), and pass `DATABASE_POOL_DISABLED=true`, `SAQ_USE_SERVER_LIFESPAN=false`, `SAQ_WEB_ENABLED=false` during build steps.
- **Run `tini` as PID 1 and pair shutdown timeouts** — set `ENTRYPOINT ["tini", "--"]`, use `STOPSIGNAL SIGINT` (or `SIGTERM` with `litestar-granian` `0.16+` supervision), and ensure Kubernetes `terminationGracePeriodSeconds` exceeds Granian's `--workers-kill-timeout + 5`s (and worker `--drain-timeout`).
- **Keep workers and migrators separate from web containers** — dedicate worker CMDs with no public HTTP `EXPOSE` (except optional private health ports on K8s), match `litestar database` (`advanced-alchemy`) vs `litestar db` (`sqlspec`), and keep Railway workers off serverless sleep.
- **Wire proxy headers explicitly** — use `LITESTAR_TRUSTED_PROXIES` with `litestar-vite`, or `partial(wrap_asgi_with_proxy_headers, trusted_hosts=[...])` from `granian.utils.proxies` on API-only Granian apps.
- **Pin Python (`ARG PYTHON_VERSION=3.13`), multi-arch (`TARGETARCH`), and never run as root** — enforce `runAsNonRoot: true` and `readOnlyRootFilesystem: true` with mounted `/tmp` / `/work/tmp`.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] Multi-stage Dockerfile pins `PYTHON_VERSION`, builds assets inside Docker, sets `UV_COMPILE_BYTECODE=1` + `UV_LINK_MODE=copy`, and installs the built wheel
- [ ] Distroless runner uses UID `65532`, writable `/tmp` (`65532:65532`) + `TMPDIR=/tmp`, `ENTRYPOINT ["tini", "--"]`, and `LITESTAR_APP`
- [ ] Granian shutdown grace (`terminationGracePeriodSeconds`) exceeds `--workers-kill-timeout + 5`s; workers have separate CMDs and `120s` grace
- [ ] Migration jobs match the data stack (`litestar database` vs `litestar db`)
- [ ] `/health` returns `200` unauthenticated; reverse-proxy headers (`LITESTAR_TRUSTED_PROXIES` or `wrap_asgi_with_proxy_headers`) and IAP audience match the target

</validation>

<example>

## Example

See [references/docker-distroless.md](references/docker-distroless.md) for the 4-stage distroless Dockerfile (with `65532:65532` `/tmp`, `TMPDIR=/tmp`, and the pre-extracted PyApp pattern), [references/cloud-run.md](references/cloud-run.md) for Direct VPC Egress + `/work/tmp` + private Cloud Tasks workers, and [references/kubernetes.md](references/kubernetes.md) for GKE Autopilot `Scale-Out` + generic ephemeral PVCs + worker health ports.

</example>

---

## References Index

- [Litestar App Deployment & Cloud IAP](references/litestar-app.md) — Granian flags, `wrap_asgi_with_proxy_headers`, `GoogleIAPConfig`.
- [Docker Standard Multi-Stage](references/docker-standard.md) — `slim` Dockerfile with BuildKit cache mounts.
- [Docker Distroless (Production)](references/docker-distroless.md) — 4-stage distroless image, `/tmp` (`65532:65532`), pre-extracted PyApp.
- [Docker Workers (`litestar-saq` & `litestar-queues`)](references/docker-workers.md) — Worker and stream-consumer containers.
- [Docker Compose](references/docker-compose.md) — Local/staging app + worker + migrator + Postgres/Valkey stack.
- [Railway](references/railway.md) — PaaS deployment with managed Postgres/Redis.
- [Kubernetes / GKE](references/kubernetes.md) — Deployment, HPA, Ingress, GKE Workload Identity, `Scale-Out`, ephemeral PVCs.
- [Cloud Run](references/cloud-run.md) — Services, Jobs, Direct VPC Egress, `/work/tmp`, Cloud Tasks, IAP audiences.
- [systemd Native](references/systemd.md) — Bare-metal service unit.

## Official References

- <https://docs.litestar.dev/latest/usage/cli.html> — Litestar CLI and `litestar run`
- <https://docs.litestar.dev/latest/topics/deployment/index.html> — Official deployment guide
- <https://cloud.google.com/run/docs> — Cloud Run documentation
- <https://cloud.google.com/kubernetes-engine/docs> — GKE documentation
- <https://github.com/GoogleContainerTools/distroless> — Distroless container images

## Cross-References

- [litestar-build](../litestar-build/SKILL.md) — wheel bundling, Vite-in-package, PyApp onefiles, CI/release
- [litestar-granian](../litestar-granian/SKILL.md) — Granian ASGI tuning, `_runner`, `wrap_asgi_with_proxy_headers`
- [litestar-queues](../litestar-queues/SKILL.md) — task queues, stream consumers, Cloud Tasks, Cloud Run Jobs
- [litestar-saq](../litestar-saq/SKILL.md) — SAQ Redis worker configuration
- [litestar-vite](../litestar-vite/SKILL.md) — Vite asset pipeline and TypeGen
- [litestar settings](../litestar/references/settings.md) — env-driven `@dataclass` settings

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
