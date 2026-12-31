# Execution Backends

- [Backend Overview](#backend-overview)
- [Local and Immediate](#local-and-immediate)
- [Google Cloud Run Jobs](#google-cloud-run-jobs)
- [Google Cloud Tasks](#google-cloud-tasks)
- [Kafka, Pub/Sub, RabbitMQ, and SQS](#kafka-pubsub-rabbitmq-and-sqs)
- [Delivery Fencing and Observability](#delivery-fencing-and-observability)

## Backend Overview

An execution backend decides **where a claimed task runs**; queue state stays in the queue backend.

| Backend | Worker process | Transport carries |
| --- | --- | --- |
| `"local"` | Yes, in-process pool | Nothing (direct call) |
| `"immediate"` | No — runs inline at enqueue | Nothing |
| `CloudRunExecutionConfig` | Per-task Cloud Run Job | Record ID via env |
| `CloudTasksExecutionConfig` | None (serverless push) | Record ID only |
| `KafkaExecutionConfig` | Consumer fleet | Record ID + fence header |
| `PubSubExecutionConfig` | Consumer fleet | Record ID + fence attr |
| `RabbitMQExecutionConfig` | Consumer fleet | Record ID only |
| `SqsExecutionConfig` | Consumer fleet | Record ID only |

Register secondary execution backends with `QueueConfig(execution_backends=(...))` (or inject instances via `QueueService(..., execution_backends={...})`) to route tasks via `@task(execution_backend=...)` or `enqueue(..., execution_backend=...)`.

## Local and Immediate

- `"local"` (default) claims records in-process, honoring `WorkerConfig.max_concurrency`, `queue_concurrency`, and the sync thread pool.
- `"immediate"` runs inline at enqueue time through the full persistence/event pipeline (default worker placement becomes `"external"`; explicit non-`"external"` raises). You can also override per call: `await queue_service.enqueue(my_task, ..., execution_backend="immediate")`.

## Google Cloud Run Jobs

Extra: `pip install "litestar-queues[cloudrun]"`.

```python
from litestar_queues import CloudRunExecutionConfig, QueueConfig

queue_config = QueueConfig(
    queue_backend="sqlspec",
    execution_backend=CloudRunExecutionConfig(
        project_id="example-project",
        region="us-central1",
        job_name="worker-job",
        profiles={"default": "worker-job", "heavy": "worker-job-heavy"},
        timeout=900,
        deferred_scheduler="cloudtasks",
    ),
)
```

- Each claimed record runs `litestar queues run-task` or Click-free `python -m litestar_queues.consumer --task-id <uuid> --config-factory app:build_queue_config`.
- Blank `project_id` / `region`, non-positive or boolean `timeout`, and `QUEUES_TASK_ID` in `extra_env` raise `QueueConfigurationError`.
- `deferred_scheduler="cloudtasks"` (requiring a `CloudTasksExecutionConfig` in `QueueConfig.execution_backends`) schedules delayed jobs up to the 30-day horizon via `CloudTasksExecutionBackend.schedule_deferred_wakeup()`, delegating cancellation and ignoring wakeup refs in `reconcile()`.
- **Pre-claim reconciliation**: `CloudRunExecutionBackend.reconcile()` reconciles `pending` and `scheduled` records when a Cloud Run execution fails, is cancelled, or succeeds without claiming the task. Outcomes route through `QueueService` lifecycle transitions so events, `on_final_failure`, `error_sanitizer`, schedule succession, `retry_backoff`, and immediate retry dispatch (`schedules_on_enqueue=True`) all run.
- `reconcile_external`, `Worker.reconcile_external`, and `ExternalReconciliationResult.reconciled` count requeued retries alongside terminal transitions. Retrying a failed Cloud Run attempt or requeuing a stale running task clears `execution_ref` so later reconciliation never probes the prior execution.
- `await queue_service.cancel_task(task_id, include_running=True)` cancels active Cloud Run Job executions and deferred wakeups before writing durable cancellation state.
- Backend-owned Google async clients close via `__aexit__`; injected clients stay open (`close()` is not part of the client protocols).

## Google Cloud Tasks

Extra: `pip install "litestar-queues[cloud-tasks]"`.

Only the task ID crosses Cloud Tasks; arguments, metadata, and results stay in the SQL queue store.

```python
from litestar_queues import (
    CloudRunExecutionConfig,
    CloudTasksExecutionConfig,
    QueueConfig,
    QueueMaintenanceConfig,
)
from litestar_queues.backends.sqlspec import SQLSpecBackendConfig


def build_cloud_tasks_config(sqlspec_config: object, *, is_worker: bool) -> QueueConfig:
    cr = CloudRunExecutionConfig(project_id="example-project", region="us-central1", job_name="worker-job")
    ct = CloudTasksExecutionConfig(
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
        overflow_execution_backend="cloudrun",
        overflow_profiles=("heavy",),
    )
    return QueueConfig(
        queue_backend=SQLSpecBackendConfig(
            sqlspec_config=sqlspec_config,
            worker_wakeups=None,
            terminal_ttl=30 * 24 * 60 * 60,
        ),
        execution_backend=ct,
        execution_backends=(cr,),
        maintenance=QueueMaintenanceConfig.from_cloud_tasks(
            ct,
            stale_after=1900,
            terminal_retention=30 * 24 * 60 * 60,
        ),
        initialize_schedules=False,
    )
```

- **Role split**: Set `mount_route=False` on public web producers. On private consumers, set `mount_route=True` with `verify_oidc=True` (`CloudTasksOIDCGuard`, matching `Bearer` case-insensitively and requiring `email_verified is True`) or `trust_platform_auth=True` behind Cloud Run IAM. `route_path` cannot include a scheme or host, and `audience` cannot be blank.
- **Status codes & early delivery handling**: `build_cloud_tasks_route()` (payload typed `JSONBody[CloudTasksDelivery]`) returns HTTP `204` on completion, terminal duplicate, or permanent failure, and `503` on transient failure, timeout, or active `running` `CLAIM_LOST`. When an early scheduled delivery hits `CLAIM_LOST` and is due within `0.5s` (capped at `response_margin / 2`), it waits once and retries `consume_one` inline; matching `pending`/`scheduled` records due within `5s` return `503` instead of being dropped with `204`.
- **Overflow routing**: `overflow_execution_backend` (a registered non-`"cloudtasks"` backend) and `overflow_profiles` route tasks automatically across `enqueue()`, `initialize_schedules()`, and `reassert_schedules()` whenever `effective_timeout + response_margin > dispatch_deadline` or `execution_profile` matches.
- **Route metadata**: `CloudTasksExecutionConfig(opt={...})` merges over `{"exclude_from_csrf": True, "exclude_from_auth": True}`.
- **Short DB scopes**: Commit SQL rows before external RPCs so pools are never held open across network calls. On `QueueDispatchError` with `exc.committed is True`, let maintenance repair delivery.

## Kafka, Pub/Sub, RabbitMQ, and SQS

Run consumers with `litestar queues run-consumer --backend <name> --max-concurrency 4 --drain-timeout 60` (secondary entries in `QueueConfig.execution_backends` are supported).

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

- **Extras**: `litestar-queues[kafka]`, `[pubsub]`, `[rabbitmq]` (`aio-pika>=10.0.1`), `[sqs]`.
- **Pub/Sub drain & protocol**: `PubSubSubscriberClient` requires `acknowledge` and `modify_ack_deadline` (Google's `SubscriberAsyncClient` provides both) so `run_consumer` flushes buffered ack/nack/deadline extensions via unary RPCs during cancellation, EOF, or stream errors.
- **RabbitMQ**: Connection setup, channel creation, quorum-queue declaration, and shutdown are serialized per backend instance so concurrent `dispatch` and `run_consumer` calls share one connection and publisher channel without triggering AMQP 541 `noproc`.

## Delivery Fencing and Observability

- **Dispatch reservation wait**: In `consume_one`, a due unclaimed task holding a non-stale `__litestar_queues_dispatching__` reservation waits up to 5 seconds with exponential backoff instead of failing immediately with `CLAIM_LOST`. Stale (`is_dispatch_reservation_stale`), future-scheduled, moved, or explicitly fenced records exit immediately.
- **Attempt fencing**: Broker deliveries pass `expected_retry_count` and `expected_execution_ref` into `consume_one`. `QueueMaintenanceConfig(external_limit=100)` repairs lost deliveries using `QueuedTaskRecord.dispatch_checked_at` for fair selection.
- **Metrics**: Managed transports emit `litestar_queues.execution.dispatch`, `.delivery`, `.repair`, `.cancel`, and `.reconcile` without leaking task IDs, delivery names, or raw API error strings.
- For Cloud Run and container deployment, see the `litestar-deployment` skill.
