# Google Cloud Run

Serverless container deployment for Litestar applications. Cloud Run runs your container on demand, scaling from zero to N instances based on HTTP traffic.

## Deploy with gcloud CLI

```bash
# Build and push to Artifact Registry
docker build -f Dockerfile.distroless -t us-docker.pkg.dev/my-project/repo/app:v1.0.0 .
docker push us-docker.pkg.dev/my-project/repo/app:v1.0.0

# Deploy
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

## service.yaml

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

## Cloud SQL connection

Cloud Run connects to Cloud SQL (managed PostgreSQL) via the built-in Cloud SQL connector — no sidecar proxy needed:

```bash
gcloud run deploy my-app \
    --add-cloudsql-instances my-project:us-central1:my-instance \
    --set-env-vars "DATABASE_URL=postgresql+asyncpg://user:pass@/dbname?host=/cloudsql/my-project:us-central1:my-instance"
```

The Cloud SQL connector mounts a Unix socket at `/cloudsql/<instance-connection-name>`. Use the `?host=` query parameter to point asyncpg at the socket.

For Python-native connection (without Unix socket), use the `cloud-sql-python-connector` library:

```python
from google.cloud.sql.connector import Connector

connector = Connector()


async def get_connection() -> object:
    """Create an asyncpg connection to Cloud SQL via the Python Connector."""
    return await connector.connect_async(
        "my-project:us-central1:my-instance",
        "asyncpg",
        user="app",
        password="secret",
        db="appdb",
    )
```

## Key Cloud Run settings

| Setting | Recommended | Rationale |
| --- | --- | --- |
| `min-instances` | 1+ | Avoids cold start on first request. Set to 0 for cost savings in dev. |
| `max-instances` | 10-100 | Prevents runaway scaling. |
| `concurrency` | 80 | Granian handles concurrent requests well. Match to worker count. |
| `cpu-throttling: false` | Yes | Keeps CPU allocated even when idle. Needed for background processing. |
| `startup-cpu-boost` | Yes | Extra CPU during startup for faster cold starts. |
| `timeout` | 300s | Max request duration. Increase for long-running API calls. |
| `LITESTAR_TRUSTED_PROXIES` | `"*"` | Allows `litestar-vite` `ProxyHeadersMiddleware` to trust `X-Forwarded-Proto` / `X-Forwarded-Host` from the Cloud Run load balancer. For API-only Granian deployments without `litestar-vite`, register `partial(wrap_asgi_with_proxy_headers, trusted_hosts=["*"])` from `granian.utils.proxies` in `Litestar(middleware=[...])`. |

## Direct VPC Egress & Ephemeral Disk Volumes

Use Direct VPC Egress to reach private Cloud SQL, Memorystore Redis/Valkey, or internal services without a Serverless VPC Access connector, and mount an ephemeral `emptyDir` volume at `/work/tmp` (`TMPDIR=/work/tmp`) for scratch processing or temporary exports:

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

## Background Tasks on Cloud Run (Match-Your-Stack)

Cloud Run Services scale based on incoming HTTP traffic and scale to zero when idle, so continuous polling daemons (`litestar workers run` or `litestar queues run`) should not run inside a scale-to-zero HTTP Service.

### Option A1: `litestar-queues` Private Cloud Tasks Worker & Maintenance Sweeps

`CloudTasksExecutionConfig` (`pip install "litestar-queues[cloud-tasks]"`) keeps **no polling worker process** (`WorkerConfig(placement="external")`). When the public web service enqueues a task, `QueueService.enqueue()` persists the record (`SQLSpecBackendConfig` with `worker_wakeups=None` or `SQLAlchemyBackendConfig`) and schedules a Google Cloud Task (`schedules_on_enqueue=True`).

Deploy a **private** Cloud Run push-worker service (`run.googleapis.com/ingress: internal`, no `--allow-unauthenticated`, granting `roles/run.invoker` only to the Cloud Tasks OIDC service account) to execute `POST /_litestar-queues/cloud-tasks`, and schedule a periodic Cloud Run Job (`--args "queues,run-maintenance"`) via Cloud Scheduler for stale-task recovery, external reconciliation, and retention sweeps:

```bash
# Private Cloud Tasks push-worker Service (internal ingress + OIDC invoker only)
gcloud run deploy my-app-worker \
    --image us-docker.pkg.dev/my-project/repo/app:v1.0.0 \
    --region us-central1 \
    --ingress internal \
    --no-allow-unauthenticated \
    --service-account worker-sa@my-project.iam.gserviceaccount.com

# Periodic maintenance sweep Job (invoked by Cloud Scheduler)
gcloud run jobs create my-app-maintenance \
    --image us-docker.pkg.dev/my-project/repo/app:v1.0.0 \
    --region us-central1 \
    --command "litestar" \
    --args "queues,run-maintenance" \
    --service-account worker-sa@my-project.iam.gserviceaccount.com
```

### Option A2: `litestar-queues` on Cloud Run Jobs (Isolated Per-Task Containers)

`CloudRunExecutionConfig` (`pip install "litestar-queues[cloudrun]"`) runs each task in an **isolated Cloud Run Job execution** via `litestar queues run-task`:

- **Step 1**: Configure `QueueConfig` with a persistent `queue_backend` and `execution_backend=CloudRunExecutionConfig(...)`:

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
            profiles={
                "default": "my-app-tasks",
                "heavy": "my-app-tasks-heavy",
            },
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

- **Step 2**: Deploy a **Cloud Run Job** using the same container image with `litestar queues run-task` as its entrypoint and `QUEUES_CONFIG_FACTORY` pointing to a callable that returns your `QueueConfig` or `QueueService`:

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

The dispatcher worker reserves pending records (`reserve_external_dispatch`) and triggers a Cloud Run Job execution passing `QUEUES_TASK_ID` (plus any `CloudRunExecutionConfig.extra_env`); the Cloud Run Job loads `QUEUES_CONFIG_FACTORY`, claims the live record by `QUEUES_TASK_ID`, executes the task with heartbeats, and exits immediately. For scheduled reconciliation, stale recovery, and retention pruning, configure `QueueConfig(maintenance=QueueMaintenanceConfig(...))` and trigger a second Cloud Run Job (`--args "queues,run-maintenance"`) via Cloud Scheduler. See [`../../litestar-queues/SKILL.md`](../../litestar-queues/SKILL.md).

### Option B: Long-Running Workers (`litestar-saq` or `litestar-queues` Daemon)

If you use `litestar-saq` (`litestar workers run`) or continuous `litestar queues run` / `run-consumer` workers, deploy them on **GKE**, **Compute Engine**, or a dedicated Cloud Run Worker Pool / Service with `min-instances: 1` and `cpu-throttling: false`.

## Database Migrations via Cloud Run Jobs (Match-Your-Stack)

Run schema migrations before deploying a new revision using a one-shot Cloud Run Job:

```bash
# Option A: advanced-alchemy (litestar database upgrade --no-prompt)
gcloud run jobs create my-app-migrate \
    --image us-docker.pkg.dev/my-project/repo/app:v1.0.0 \
    --region us-central1 \
    --command "litestar" \
    --args "database,upgrade,--no-prompt" \
    --set-env-vars "LITESTAR_APP=app.server.asgi:create_app" \
    --set-secrets "DATABASE_URL=database-url:latest,SECRET_KEY=secret-key:latest" \
    --service-account app-sa@my-project.iam.gserviceaccount.com

# Option B: sqlspec (litestar db upgrade --no-prompt)
gcloud run jobs create my-app-migrate \
    --image us-docker.pkg.dev/my-project/repo/app:v1.0.0 \
    --region us-central1 \
    --command "litestar" \
    --args "db,upgrade,--no-prompt" \
    --set-env-vars "LITESTAR_APP=app.server.asgi:create_app" \
    --set-secrets "DATABASE_URL=database-url:latest,SECRET_KEY=secret-key:latest" \
    --service-account app-sa@my-project.iam.gserviceaccount.com

# Execute and wait for completion before traffic rollout
gcloud run jobs execute my-app-migrate --region us-central1 --wait
```

## IAP (Identity-Aware Proxy)

Cloud Run services behind IAP receive the `X-Goog-IAP-JWT-Assertion` header. See the [litestar app deployment reference](litestar-app.md) for `GoogleIAPConfig` and IAP middleware integration.

- **External HTTPS Load Balancer + IAP**: audience format is `/projects/<PROJECT_NUMBER>/global/backendServices/<BACKEND_SERVICE_ID>`.
- **Cloud Run direct IAP**: audience format is `/projects/<PROJECT_NUMBER>/locations/<REGION>/services/<SERVICE_NAME>`.

```bash
# Enable IAP audience verification on Cloud Run (HTTPS Load Balancer backend service)
gcloud run services update my-app \
    --region us-central1 \
    --set-env-vars "AUTH_IAP_ENABLED=true,IAP_AUDIENCE=/projects/PROJECT_NUMBER/global/backendServices/BACKEND_SERVICE_ID"
```
