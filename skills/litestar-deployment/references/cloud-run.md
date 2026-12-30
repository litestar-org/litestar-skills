# Google Cloud Run

- [Deploy with gcloud CLI](#deploy-with-gcloud-cli)
- [Service Manifest](#service-manifest)
- [Cloud SQL Connection](#cloud-sql-connection)
- [Key Settings](#key-settings)
- [Direct VPC Egress and Ephemeral Disk](#direct-vpc-egress-and-ephemeral-disk)
- [Background Tasks](#background-tasks)
- [Database Migrations via Jobs](#database-migrations-via-jobs)
- [Identity-Aware Proxy](#identity-aware-proxy)

Serverless container deployment for Litestar apps using Cloud Run Services, Jobs, Direct VPC Egress, and Cloud Tasks push workers.

## Deploy with gcloud CLI

```bash
docker build -f Dockerfile.distroless -t us-docker.pkg.dev/my-project/repo/app:v1.0.0 .
docker push us-docker.pkg.dev/my-project/repo/app:v1.0.0

gcloud run deploy my-app \
    --image us-docker.pkg.dev/my-project/repo/app:v1.0.0 \
    --platform managed \
    --region us-central1 \
    --port 8000 \
    --min-instances 1 \
    --max-instances 10 \
    --concurrency 80 \
    --cpu 1 \
    --memory 512Mi \
    --timeout 300 \
    --set-env-vars "LITESTAR_APP=app.server.asgi:create_app" \
    --set-secrets "DATABASE_URL=database-url:latest,SECRET_KEY=secret-key:latest" \
    --service-account app-sa@my-project.iam.gserviceaccount.com \
    --allow-unauthenticated
```

## Service Manifest

```yaml
apiVersion: serving.knative.dev/v1
kind: Service
metadata:
  name: my-app
  annotations:
    run.googleapis.com/ingress: all
spec:
  template:
    metadata:
      annotations:
        autoscaling.knative.dev/minScale: "1"
        autoscaling.knative.dev/maxScale: "10"
        run.googleapis.com/cpu-throttling: "false"
        run.googleapis.com/startup-cpu-boost: "true"
    spec:
      containerConcurrency: 80
      timeoutSeconds: 300
      serviceAccountName: app-sa@my-project.iam.gserviceaccount.com
      containers:
        - image: us-docker.pkg.dev/my-project/repo/app:v1.0.0
          ports:
            - containerPort: 8000
          resources:
            limits:
              cpu: "1"
              memory: 512Mi
          env:
            - name: LITESTAR_APP
              value: app.server.asgi:create_app
          startupProbe:
            httpGet:
              path: /health
              port: 8000
            initialDelaySeconds: 2
            periodSeconds: 3
            failureThreshold: 10
          livenessProbe:
            httpGet:
              path: /health
              port: 8000
            periodSeconds: 15
```

## Cloud SQL Connection

Connect via the built-in Cloud SQL Unix socket (`/cloudsql/<instance-connection-name>`):

```bash
gcloud run deploy my-app \
    --add-cloudsql-instances my-project:us-central1:my-instance \
    --set-env-vars "DATABASE_URL=postgresql+asyncpg://user:pass@/dbname?host=/cloudsql/my-project:us-central1:my-instance"
```

Alternatively, use `google.cloud.sql.connector.Connector().connect_async(...)` when a Unix socket is not mounted.

## Key Settings

| Setting | Recommended | Rationale |
| --- | --- | --- |
| `min-instances` | `1+` | Avoids cold starts; use `0` in dev |
| `max-instances` | `10-100` | Caps runaway scaling |
| `concurrency` | `80` | Matches concurrent Granian request handling |
| `cpu-throttling: false` | Yes | Keeps CPU allocated for background work |
| `startup-cpu-boost` | Yes | Faster startup during cold boots |
| `timeout` | `300s` | Max request duration |
| `LITESTAR_TRUSTED_PROXIES` | `"*"` | Lets `litestar-vite` `ProxyHeadersMiddleware` trust Cloud Run headers; API-only apps use `wrap_asgi_with_proxy_headers` |

## Direct VPC Egress and Ephemeral Disk

Reach private Cloud SQL or Memorystore Redis/Valkey without a Serverless VPC Access connector, and mount an ephemeral `emptyDir` at `/work/tmp` (`TMPDIR=/work/tmp`):

```yaml
apiVersion: serving.knative.dev/v1
kind: Service
metadata:
  name: my-app
  annotations:
    run.googleapis.com/ingress: all
spec:
  template:
    metadata:
      annotations:
        run.googleapis.com/network-interfaces: '[{"network":"default","subnetwork":"default"}]'
        run.googleapis.com/vpc-access-egress: private-ranges-only
    spec:
      containers:
        - image: us-docker.pkg.dev/my-project/repo/app:v1.0.0
          env:
            - name: TMPDIR
              value: /work/tmp
          volumeMounts:
            - name: work-tmp
              mountPath: /work/tmp
      volumes:
        - name: work-tmp
          emptyDir:
            sizeLimit: 2Gi
```

## Background Tasks

Do not run continuous polling daemons inside scale-to-zero HTTP services.

### Cloud Tasks Push Worker (`litestar-queues`)

`CloudTasksExecutionConfig` (`litestar-queues[cloud-tasks]`) requires no polling worker (`WorkerConfig(placement="external")`). Deploy an internal-ingress private Service with OIDC `roles/run.invoker` only to handle `POST /_litestar-queues/cloud-tasks`, plus a Cloud Scheduler-triggered maintenance Job:

```bash
gcloud run deploy my-app-worker \
    --image us-docker.pkg.dev/my-project/repo/app:v1.0.0 \
    --region us-central1 \
    --ingress internal \
    --no-allow-unauthenticated \
    --service-account worker-sa@my-project.iam.gserviceaccount.com

gcloud run jobs create my-app-maintenance \
    --image us-docker.pkg.dev/my-project/repo/app:v1.0.0 \
    --region us-central1 \
    --command "litestar" \
    --args "queues,run-maintenance" \
    --service-account worker-sa@my-project.iam.gserviceaccount.com
```

### Cloud Run Jobs (`litestar-queues`)

`CloudRunExecutionConfig` (`litestar-queues[cloudrun]`) runs each task in an isolated Cloud Run Job execution via `litestar queues run-task`:

```python
from litestar_queues import (
    CloudRunExecutionConfig,
    QueueConfig,
    QueueMaintenanceConfig,
    WorkerConfig,
)


def create_queue_config() -> QueueConfig:
    """Create QueueConfig targeting isolated Cloud Run Job executions."""
    return QueueConfig(
        queue_backend="sqlspec",
        execution_backend=CloudRunExecutionConfig(
            project_id="my-project",
            region="us-central1",
            job_name="my-app-tasks",
            profiles={"default": "my-app-tasks", "heavy": "my-app-tasks-heavy"},
            timeout=900,
        ),
        worker=WorkerConfig(placement="server"),
        maintenance=QueueMaintenanceConfig(
            time_budget=300,
            coordination_timeout=360,
            external_limit=100,
            stale_after=900,
        ),
        task_modules=("app.domain.tasks",),
    )
```

```bash
gcloud run jobs create my-app-tasks \
    --image us-docker.pkg.dev/my-project/repo/app:v1.0.0 \
    --region us-central1 \
    --command "litestar" \
    --args "queues,run-task" \
    --set-env-vars "LITESTAR_APP=app.server.asgi:create_app,QUEUES_CONFIG_FACTORY=app.config:create_queue_config,LITESTAR_QUEUES_TASK_MODULES=app.domain.tasks" \
    --set-secrets "DATABASE_URL=database-url:latest,SECRET_KEY=secret-key:latest" \
    --service-account app-sa@my-project.iam.gserviceaccount.com
```

The dispatcher passes `QUEUES_TASK_ID`; the Job claims it, runs with heartbeats, and exits. Pair with a `run-maintenance` Job for stale recovery and retention pruning (see `litestar-queues`).

### Long-Running Workers (`litestar-saq` or `litestar-queues`)

Run `litestar workers run` or continuous `litestar queues run` / `run-consumer` on GKE, Compute Engine, or a dedicated Worker Pool / Service with `min-instances: 1` and `cpu-throttling: false`.

## Database Migrations via Jobs

Run migrations before rolling traffic:

```bash
# advanced-alchemy: --args "database,upgrade,--no-prompt"
# sqlspec:          --args "db,upgrade,--no-prompt"
gcloud run jobs create my-app-migrate \
    --image us-docker.pkg.dev/my-project/repo/app:v1.0.0 \
    --region us-central1 \
    --command "litestar" \
    --args "database,upgrade,--no-prompt" \
    --set-env-vars "LITESTAR_APP=app.server.asgi:create_app" \
    --set-secrets "DATABASE_URL=database-url:latest,SECRET_KEY=secret-key:latest" \
    --service-account app-sa@my-project.iam.gserviceaccount.com

gcloud run jobs execute my-app-migrate --region us-central1 --wait
```

## Identity-Aware Proxy

Match `IAP_AUDIENCE` to the ingress path (see [litestar-app.md](litestar-app.md) for `GoogleIAPConfig` and middleware):

- **External HTTPS Load Balancer + IAP**: `/projects/<PROJECT_NUMBER>/global/backendServices/<BACKEND_SERVICE_ID>`
- **Cloud Run direct IAP**: `/projects/<PROJECT_NUMBER>/locations/<REGION>/services/<SERVICE_NAME>`

```bash
gcloud run services update my-app \
    --region us-central1 \
    --set-env-vars "AUTH_IAP_ENABLED=true,IAP_AUDIENCE=/projects/PROJECT_NUMBER/global/backendServices/BACKEND_SERVICE_ID"
```
