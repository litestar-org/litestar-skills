# litestar-queues — Execution Backends Reference

An execution backend decides **where a claimed task runs**. It never owns queue state: arguments, task names, results, retries, schedules, and leases always stay in the queue backend.

| Backend | Worker process | Transport carries |
| --- | --- | --- |
| `"local"` | Yes, in-process pool | Nothing (direct call) |
| `"immediate"` | No — runs inline at enqueue | Nothing |
| `CloudRunExecutionConfig` | Per-task Cloud Run Job execution | Record id via env |
| `CloudTasksExecutionConfig` | None anywhere (serverless push) | Record id only |
| `KafkaExecutionConfig` | Continuous consumer fleet | Record id only |
| `PubSubExecutionConfig` | Continuous consumer fleet | Record id only |
| `RabbitMQExecutionConfig` | Continuous consumer fleet | Record id only |
| `SqsExecutionConfig` | Continuous consumer fleet | Record id only |

## Local and Immediate

`"local"` is the default: workers claim records and run them in-process, honoring `WorkerConfig.max_concurrency`, `WorkerConfig.queue_concurrency`, and the bounded sync thread pool.

`"immediate"` runs the task inline at enqueue time for tests, scripts, and foreground CLI commands. Configuring `QueueConfig(execution_backend="immediate", worker=WorkerConfig(placement="external"))` requires `placement="external"`. Passing `execution_backend="immediate"` per call (`await queue_service.enqueue(task, ..., execution_backend="immediate")`) persists, claims, executes inline, and records terminal state and events through one pipeline.

## Google Cloud Run Jobs

Installed with `pip install "litestar-queues[cloudrun]"`.

```python
from litestar_queues import CloudRunExecutionConfig, QueueConfig

queue_config = QueueConfig(
    queue_backend="sqlspec",
    execution_backend=CloudRunExecutionConfig(
        project_id="example-project",
        region="us-central1",
        job_name="worker-job",
        profiles={
            "default": "worker-job",
            "heavy": "worker-job-heavy",
            "light": "worker-job-light",
        },
        timeout=900,
    ),
)
```

Each claimed record triggers an isolated Cloud Run Job execution (`litestar queues run-task`). Use `profiles` for per-task resource shapes (`@task(..., execution_profile="heavy")`), `fallback_execution_backend` to degrade when the API is unavailable, and `deferred_scheduler="cloudtasks"` (requiring a typed `CloudTasksExecutionConfig` in `QueueConfig.execution_backends`) to schedule delayed Cloud Run Jobs up to the 30-day `CLOUD_TASKS_MAX_SCHEDULE_HORIZON` via `CloudTasksExecutionBackend.schedule_deferred_wakeup()` (with cancellation delegation and `reconcile()` ignoring wakeup refs). `await queue_service.cancel_task(task_id, include_running=True)` cancels active Cloud Run Job executions and deferred wakeups before writing durable cancellation state.

## Google Cloud Tasks & Serverless Hybrid Topologies

Installed with `pip install "litestar-queues[cloud-tasks]"`.

A queue configured for Cloud Tasks keeps **no continuous worker process anywhere**. Google holds each record's delivery and invokes a private consumer route when due, so services scale to zero between deliveries. Only the record ID crosses the network; arguments, metadata, and results are loaded from the SQL queue store inside the consumer.

### Producer-Only `web` vs Private `worker` with OIDC Delivery and Sweeper

Split public web replicas from private Cloud Tasks consumer replicas:

- **Producer-only `web`**: Set `mount_route=False` on `CloudTasksExecutionConfig` and `QueueMaintenanceConfig` so the public service never exposes delivery or maintenance endpoints.
- **Private `worker` / consumer**: Set `mount_route=True` with `verify_oidc=True` (in-process Google OIDC token verification via `CloudTasksOIDCGuard`) or `trust_platform_auth=True` behind Cloud Run IAM, and enable `QueueMaintenanceConfig(mount_route=True, verify_oidc=True, oidc_audience=..., oidc_service_account_email=...)` for Cloud Scheduler sweeps.
- **Request-billed inline delivery status codes & route `opt`**: The Cloud Tasks route (`build_cloud_tasks_route()`, annotating payloads with `JSONBody[CloudTasksDelivery]`) executes the task inline (or hands off deferred Cloud Run wakeups to the `"cloudrun"` backend) and returns HTTP `204 No Content` on completion, terminal duplicate, or permanent failure, or HTTP `503 Service Unavailable` on transient failure/timeout so Cloud Tasks backs off and redelivers. Pass `CloudTasksExecutionConfig(opt={...})` to merge custom route metadata over `{"exclude_from_csrf": True, "exclude_from_auth": True}`.
- **Automatic overflow routing**: Set `overflow_execution_backend` (must name a registered non-`"cloudtasks"` backend in `QueueConfig.execution_backends`, such as `"cloudrun"`) and optional `overflow_profiles=(...)`. `QueueService` automatically routes tasks to the overflow backend across `enqueue()`, `initialize_schedules()`, and `reassert_schedules()` whenever `effective_timeout + response_margin > dispatch_deadline` or `execution_profile` matches `overflow_profiles` or the target backend's `profiles`.

```python
from typing import Any, Literal

from litestar_queues import (
    CloudTasksExecutionConfig,
    QueueConfig,
    QueueMaintenanceConfig,
    WorkerConfig,
)
from litestar_queues.backends.sqlspec import SQLSpecBackendConfig


def build_cloud_tasks_queue_config(
    sqlspec_config: Any,
    *,
    role: Literal["web", "worker", "cli"] = "web",
) -> QueueConfig:
    is_worker = role == "worker"
    return QueueConfig(
        queue_backend=SQLSpecBackendConfig(
            sqlspec_config=sqlspec_config,
            worker_wakeups=None,
            terminal_ttl=30 * 24 * 60 * 60,
        ),
        execution_backend=CloudTasksExecutionConfig(
            project_id="example-project",
            location="us-central1",
            queue_id="default",
            service_url="https://worker.example.run.app",
            service_account_email="queues@example-project.iam.gserviceaccount.com",
            audience="https://worker.example.run.app",
            dispatch_deadline=1800,
            response_margin=60.0,
            default_task_timeout=1680.0,
            mount_route=is_worker,
            verify_oidc=is_worker,
        ),
        worker=WorkerConfig(placement="external"),
        maintenance=QueueMaintenanceConfig(
            time_budget=300,
            coordination_timeout=360,
            external_limit=100,
            stale_after=1900,
            terminal_retention=30 * 24 * 60 * 60,
            mount_route=is_worker,
            verify_oidc=is_worker,
            oidc_audience="https://worker.example.run.app/_litestar-queues/maintenance" if is_worker else None,
            oidc_service_account_email=("scheduler@example-project.iam.gserviceaccount.com" if is_worker else None),
        ),
        initialize_schedules=False,
    )
```

### Hybrid Patterns: Short DB Scopes & Deferred Cloud Run Jobs

- **Short DB lookup/commit scopes around external dispatch**: Commit the SQL task row (or complete the read transaction) before making external Cloud Tasks / Cloud Run HTTP calls so connection pools are never held open across network RPCs. On `QueueDispatchError` with `exc.committed is True`, surface pending status and let the advisory-locked maintenance sweeper repair delivery.
- **Overflow & deferred Cloud Run Jobs via Cloud Tasks**: Pair `CloudTasksExecutionConfig(overflow_execution_backend="cloudrun", overflow_profiles=("heavy",))` with `CloudRunExecutionConfig(deferred_scheduler="cloudtasks")` in `QueueConfig.execution_backends`: short tasks execute inline on Cloud Tasks, long/heavy tasks overflow to Cloud Run Jobs (`litestar queues run-task`), and delayed Cloud Run tasks (within 30 days) schedule an ID-only Cloud Tasks wakeup that dispatches Cloud Run and returns `204` (`503` on transient dispatch error).
- **Coordinated bounded sweepers**: Trigger `POST /_litestar-queues/maintenance` from Cloud Scheduler (or `litestar queues run-maintenance --json`); `QueueMaintenanceService` coordinates ownership via `coordination_timeout` (`queue_maintenance` table or PostgreSQL `maintenance_coordination="advisory_lock"`), repairs missed deliveries (`external_limit`), expires overdue queued jobs, and cleans terminal rows (`terminal_retention` / `terminal_ttl`).

## Apache Kafka, Google Cloud Pub/Sub, RabbitMQ, and Amazon SQS

Run dispatchers alongside continuous consumers (`litestar queues run-consumer --backend <name> --max-concurrency 4 --drain-timeout 60`) against one persistent queue backend:

```python
from litestar_queues import (
    KafkaExecutionConfig,
    PubSubExecutionConfig,
    QueueConfig,
    RabbitMQExecutionConfig,
    SqsExecutionConfig,
)

kafka_cfg = QueueConfig(
    queue_backend="sqlspec",
    execution_backend=KafkaExecutionConfig(
        bootstrap_servers="localhost:9092",
        topic="litestar-queues",
        consumer_group="litestar-queues",
        dispatch_stale_after=60,
    ),
)

pubsub_cfg = QueueConfig(
    queue_backend="sqlspec",
    execution_backend=PubSubExecutionConfig(
        project_id="example-project",
        topic_id="litestar-queues-tasks",
        subscription_id="litestar-queues-sub",
        ack_deadline=60,
        ack_extension_interval=30,
    ),
)

rabbitmq_cfg = QueueConfig(
    queue_backend="sqlspec",
    execution_backend=RabbitMQExecutionConfig(
        amqp_url="amqp://guest:guest@localhost:5672/",
        queue_name="litestar-queues-tasks",
        declare_queue=True,
        delayed_retry_type="returned",
    ),
)

sqs_cfg = QueueConfig(
    queue_backend="sqlspec",
    execution_backend=SqsExecutionConfig(
        queue_url="https://sqs.us-east-1.amazonaws.com/123456789012/tasks",
        region_name="us-east-1",
        wait_time_seconds=20,
        receive_batch_size=10,
        visibility_timeout=60,
        visibility_extension_interval=30,
    ),
)
```

Extras: `litestar-queues[kafka]`, `litestar-queues[pubsub]`, `litestar-queues[rabbitmq]` (`aio-pika>=10.0.1`, Python 3.11+), `litestar-queues[sqs]`.

### Delivery Fencing & Lost-Delivery Repair

Every broker delivery (SQS, Kafka, Pub/Sub, RabbitMQ) is fenced to the exact persisted `retry_count` and `execution_ref` (`consume_one` accepts `expected_retry_count` and `expected_execution_ref`). `QueueMaintenanceConfig(external_limit=100)` repairs lost managed deliveries using `QueuedTaskRecord.dispatch_checked_at` for fair bounded selection.

## Observability & Custom Backends

Managed transports emit `litestar_queues.execution.dispatch`, `litestar_queues.execution.delivery`, `litestar_queues.execution.repair`, `litestar_queues.execution.cancel`, and `litestar_queues.execution.reconcile` metrics without leaking task IDs, delivery names, or raw API error text. Custom queue backends supporting external transports must implement `clear_execution_ref`, `replace_execution_ref`, and fenced `claim_task(expected_retry_count=..., expected_execution_ref=...)`.

## Cross-References

- **[Namespacing](namespacing.md)** — running two queue runtimes in one process.
- **[litestar-deployment](../../litestar-deployment/SKILL.md)** — Cloud Run and container deployment.

## Official References

- <https://github.com/cofin/litestar-queues>
- <https://pypi.org/project/litestar-queues/>
