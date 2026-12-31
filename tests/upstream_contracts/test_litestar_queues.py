"""Upstream contract verification for litestar-queues."""

import asyncio
import dataclasses
import inspect
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from typing import Any, cast, get_args
from uuid import UUID

import litestar_queues
import pytest
from click.testing import CliRunner
from dishka import FromDishka, Provider, Scope, make_async_container
from litestar import Litestar
from litestar.channels import ChannelsPlugin
from litestar.channels.backends.memory import MemoryChannelsBackend
from litestar.enums import RequestEncodingType
from litestar.params import BodyKwarg
from litestar.testing import AsyncTestClient
from litestar_queues import (
    CONFIG_FACTORY_ENV,
    TASK_ID_ENV,
    CloudRunExecutionConfig,
    CloudTasksExecutionConfig,
    EventDeliveryConfig,
    EventHistoryConfig,
    EventStreamConfig,
    InMemoryQueueBackend,
    QueueConfig,
    QueueConfigurationError,
    QueueDispatchError,
    QueuedTaskRecord,
    QueueEventsConfig,
    QueueMaintenanceConfig,
    QueueMaintenanceSummary,
    QueuePlugin,
    QueueService,
    RetryBackoff,
    ScheduleConfig,
    Task,
    TaskDependencyGroup,
    TaskExecutionContext,
    TaskListPage,
    TaskPayloadProtector,
    TaskRequest,
    TaskReservation,
    TaskResult,
    TaskStatus,
    Worker,
    WorkerConfig,
    build_maintenance_route,
    clear_task_registry,
    get_default_service,
    list_execution_backends,
    list_queue_backends,
    non_retryable,
    publish_task_event,
    publish_task_log,
    publish_task_progress,
    require_current_task_context,
    task,
)
from litestar_queues import cli as queues_cli
from litestar_queues.backends.advanced_alchemy import (
    QueueEventHistoryModel,
    QueueMaintenanceModel,
    QueueTaskModel,
    QueueTaskReservationModel,
    SQLAlchemyBackendConfig,
)
from litestar_queues.backends.advanced_alchemy.backend import SQLAlchemyBackend
from litestar_queues.backends.base import (
    EXTERNAL_DISPATCH_RESERVATION_PREFIX,
    BaseQueueBackend,
    ThreadedHeartbeater,
    is_dispatch_reservation_stale,
)
from litestar_queues.backends.ephemeral import EphemeralQueueBackend
from litestar_queues.backends.redis import RedisBackendConfig, RedisQueueBackend
from litestar_queues.backends.sqlspec import SQLSpecBackendConfig, SQLSpecWorkerWakeupConfig
from litestar_queues.backends.sqlspec._typing import ADVISORY_LOCK_ADAPTERS
from litestar_queues.backends.sqlspec.backend import SQLSpecQueueBackend
from litestar_queues.backends.sqlspec.extension import (
    DEFAULT_MAINTENANCE_COORDINATION_MODE,
    VALID_MAINTENANCE_COORDINATION_MODES,
    configure_queue_migration_extension,
    queue_migration_directory,
    validate_maintenance_coordination,
)
from litestar_queues.backends.sqlspec.maintenance import advisory_lock_keys
from litestar_queues.backends.sqlspec.schema import validate_queue_sqlspec_config
from litestar_queues.backends.sqlspec.stores._dialects import MySQLQueueStore
from litestar_queues.backends.valkey import ValkeyBackendConfig, ValkeyQueueBackend
from litestar_queues.events import QueueEvent, QueueEventProducer
from litestar_queues.events._log_records import event_log_record_from_event
from litestar_queues.execution.cloudtasks.backend import CloudTasksExecutionBackend
from litestar_queues.execution.cloudtasks.routes import CloudTasksDelivery, build_cloud_tasks_route
from litestar_queues.integrations.dishka import (
    DishkaTaskDependencyProvider,
    QueueServiceProvider,
    get_current_app_container,
    get_current_task_container,
)
from litestar_queues.observability import ObservabilityConfig

EXPECTED_TASK_STATUSES = ("pending", "scheduled", "running", "completed", "failed", "cancelled", "expired")


class _GreetingService:
    """Minimal service used for Dishka task dependency injection tests."""

    def format(self, name: str) -> str:
        return f"Hello, {name}"


class _PrefixProtector:
    """Minimal TaskPayloadProtector sealing string values with a prefix."""

    def seal(self, task_name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
        _ = task_name
        return {key: f"sealed:{value}" for key, value in kwargs.items()}

    def unseal(self, task_name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
        _ = task_name
        return {key: str(value).removeprefix("sealed:") for key, value in kwargs.items()}


class _CountingChannelsBackend(MemoryChannelsBackend):
    """Memory channels backend counting startup and shutdown calls."""

    def __init__(self) -> None:
        super().__init__()
        self.startup_calls = 0
        self.shutdown_calls = 0

    async def on_startup(self) -> None:
        self.startup_calls += 1
        await super().on_startup()

    async def on_shutdown(self) -> None:
        self.shutdown_calls += 1
        await super().on_shutdown()


class _TrackedContainer:
    """Async container wrapper recording close invocations."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.close_count = 0

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self._inner(*args, **kwargs)

    async def close(self, exception: BaseException | None = None) -> None:
        self.close_count += 1
        await self._inner.close(exception)


def test_queue_config_defaults_placement_and_validation() -> None:
    """Verify QueueConfig defaults, smart worker placement, RetryBackoff, and fail-closed checks."""
    default_cfg = QueueConfig()
    assert default_cfg.queue_backend == "ephemeral"
    assert default_cfg.execution_backend == "local"
    assert default_cfg.worker == WorkerConfig()
    assert default_cfg.worker.placement == "server"
    assert default_cfg.worker.cancel_on_claim_loss is True
    assert default_cfg.worker.heartbeat_miss_threshold == 2
    assert default_cfg.worker.threaded_heartbeat is False
    assert default_cfg.worker.expiry_check_interval == 60.0
    assert default_cfg.worker.terminal_retention is None
    assert default_cfg.worker.terminal_check_interval == 300.0
    assert default_cfg.worker.run_app_lifespan is True
    assert default_cfg.retry_backoff is None
    assert default_cfg.decode_arguments is False
    assert default_cfg.stale_requeue_priority == "preserve"
    assert CONFIG_FACTORY_ENV == "QUEUES_CONFIG_FACTORY"
    assert TASK_ID_ENV == "QUEUES_TASK_ID"
    assert "committed" in inspect.signature(QueueDispatchError.__init__).parameters

    assert QueueConfig(queue_backend="memory").worker.placement == "asgi"
    assert QueueConfig(execution_backend="immediate").worker.placement == "external"
    ct_cfg = CloudTasksExecutionConfig(
        project_id="example-project",
        location="us-central1",
        queue_id="default",
        service_url="https://worker.example.run.app",
        service_account_email="queues@example-project.iam.gserviceaccount.com",
        audience="https://worker.example.run.app",
        mount_route=False,
        verify_oidc=True,
    )
    cr_overflow = CloudRunExecutionConfig(project_id="example-project", region="us-central1", job_name="worker-job")
    ct_queue_cfg = QueueConfig(queue_backend="sqlspec", execution_backend=ct_cfg, execution_backends=(cr_overflow,))
    assert ct_queue_cfg.worker.placement == "external"

    assert QueueConfig(retry_backoff=2.5).retry_backoff == RetryBackoff(initial_delay=2.5)
    assert RetryBackoff(initial_delay=1.0, multiplier=2.0, max_delay=30.0, jitter=0.2).jitter == 0.2
    with pytest.raises(QueueConfigurationError, match="retry_backoff"):
        QueueConfig(retry_backoff=-1.0)
    with pytest.raises(QueueConfigurationError, match="must be a bool"):
        WorkerConfig(threaded_heartbeat=cast("Any", "yes"))
    with pytest.raises(QueueConfigurationError, match="TaskPayloadProtector"):
        QueueConfig(payload_protector=cast("Any", object()))
    with pytest.raises(RuntimeError, match="not running"):
        QueuePlugin(QueueConfig(queue_backend="memory")).get_running_service()


def test_task_status_and_cli_contract() -> None:
    """Verify TaskStatus literal values, CLI list --status choices, backends, and command names."""
    statuses = get_args(TaskStatus)
    assert statuses == EXPECTED_TASK_STATUSES
    assert "pending" in statuses
    assert "queued" not in statuses

    result = CliRunner().invoke(queues_cli.list_command, ["--status", "queued"])
    assert result.exit_code == 2
    assert "Invalid value for '--status': 'queued'" in result.output

    status_param = next(param for param in queues_cli.list_command.params if param.name == "statuses")
    assert tuple(cast("Any", status_param.type).choices) == EXPECTED_TASK_STATUSES

    assert set(list_queue_backends()) == {"advanced-alchemy", "ephemeral", "memory", "redis", "sqlspec", "valkey"}
    assert set(list_execution_backends()) == {
        "cloudrun",
        "cloudtasks",
        "immediate",
        "kafka",
        "local",
        "pubsub",
        "rabbitmq",
        "sqs",
    }
    assert {
        "queues_group",
        "list_command",
        "run_command",
        "run_consumer_command",
        "run_task_command",
        "run_maintenance_command",
        "status_command",
        "scheduler_health_command",
    } <= set(queues_cli.__all__)
    assert set(queues_cli.queues_group.commands) == {
        "list",
        "run",
        "run-consumer",
        "status",
        "scheduler-health",
        "run-task",
        "run-maintenance",
    }


def test_backend_configs_sqlspec_guards_and_heartbeaters() -> None:
    """Verify backend defaults, SQLSpec coordination and safety guards, and threaded heartbeater contract."""
    aa_cfg = SQLAlchemyBackendConfig()
    assert aa_cfg.worker_wakeups is False
    assert aa_cfg.model_class is QueueTaskModel
    assert aa_cfg.event_history_model_class is QueueEventHistoryModel
    assert aa_cfg.maintenance_model_class is QueueMaintenanceModel
    assert aa_cfg.task_reservation_model_class is QueueTaskReservationModel
    assert RedisBackendConfig().worker_wakeups is True
    assert ValkeyBackendConfig().worker_wakeups is True

    sqlspec_cfg = SQLSpecBackendConfig()
    assert sqlspec_cfg.manage_schema is True
    assert sqlspec_cfg.migration_mode == "reconcile"
    assert sqlspec_cfg.maintenance_coordination == "table"
    assert sqlspec_cfg.native_uuid_id is False
    assert sqlspec_cfg.queue_store_class is None
    assert sqlspec_cfg.queue_table_name is None
    assert sqlspec_cfg.event_history_table_name is None
    assert sqlspec_cfg.maintenance_table_name is None
    assert sqlspec_cfg.task_reservation_table_name is None
    assert sqlspec_cfg.terminal_ttl is None
    assert isinstance(sqlspec_cfg.worker_wakeups, SQLSpecWorkerWakeupConfig)
    assert DEFAULT_MAINTENANCE_COORDINATION_MODE == "table"
    assert frozenset({"table", "advisory_lock"}) == VALID_MAINTENANCE_COORDINATION_MODES
    assert frozenset({"asyncpg", "psycopg", "psqlpy"}) == ADVISORY_LOCK_ADAPTERS
    assert validate_maintenance_coordination("advisory_lock") == "advisory_lock"
    assert "maintenance_coordination" in inspect.signature(configure_queue_migration_extension).parameters
    assert queue_migration_directory().is_dir()
    lock_pair = advisory_lock_keys("litestar_queues", "maintenance")
    assert len(lock_pair) == 2
    assert all(isinstance(part, int) for part in lock_pair)
    assert MySQLQueueStore.supports_native_uuid_id is False

    class _ReplicaStub:
        is_replica = True

    class _TenantStub:
        driver_features = {"tenant_strategy": "schema"}

    with pytest.raises(QueueConfigurationError, match="read-replica"):
        validate_queue_sqlspec_config(_ReplicaStub(), parameter_name="heartbeat_pool_config")
    with pytest.raises(QueueConfigurationError, match="tenant_strategy"):
        validate_queue_sqlspec_config(_TenantStub(), parameter_name="SQLSpecBackendConfig.sqlspec")

    heartbeater = InMemoryQueueBackend().open_threaded_heartbeater()
    assert isinstance(heartbeater, ThreadedHeartbeater)
    heartbeater.close()
    assert is_dispatch_reservation_stale(None) is False
    assert is_dispatch_reservation_stale("exec-ref-1") is False
    assert is_dispatch_reservation_stale(f"{EXTERNAL_DISPATCH_RESERVATION_PREFIX}0:abc") is True


@pytest.mark.parametrize(
    ("backend_cls", "overrides_heartbeater"),
    [
        (InMemoryQueueBackend, True),
        (EphemeralQueueBackend, True),
        (SQLSpecQueueBackend, True),
        (RedisQueueBackend, False),
        (ValkeyQueueBackend, False),
        (SQLAlchemyBackend, False),
    ],
)
def test_backend_threaded_heartbeater_override_contract(
    backend_cls: type[BaseQueueBackend],
    overrides_heartbeater: bool,
) -> None:
    """Verify which queue backends override open_threaded_heartbeater in litestar-queues 0.21."""
    assert (backend_cls.open_threaded_heartbeater is not BaseQueueBackend.open_threaded_heartbeater) is (
        overrides_heartbeater
    )


@pytest.mark.parametrize(
    ("method_name", "expected_kw"),
    [
        ("fail_task", "expected_execution_ref"),
        ("fail_task", "expected_status"),
        ("fail_task", "clear_execution_ref"),
        ("complete_task", "expected_execution_ref"),
        ("cancel_task", "expected_execution_ref"),
    ],
)
def test_base_backend_fencing_parameters(method_name: str, expected_kw: str) -> None:
    """Verify BaseQueueBackend exposes expected optimistic fencing parameters."""
    assert expected_kw in inspect.signature(getattr(BaseQueueBackend, method_name)).parameters


@pytest.mark.parametrize("publisher", [publish_task_event, publish_task_log, publish_task_progress])
def test_event_publishers_expose_strict_parameter(publisher: Any) -> None:
    """Verify task event publishing helpers expose strict persistence control."""
    assert "strict" in inspect.signature(publisher).parameters


@pytest.mark.parametrize(
    "service_method",
    [
        "execute_record",
        "initialize_schedules",
        "has_registered_schedules",
        "reassert_schedules",
        "reconcile_external_result",
    ],
)
def test_queue_service_resident_only_schedule_parameters(service_method: str) -> None:
    """Verify QueueService schedule and reconciliation methods expose include_resident_only."""
    assert "include_resident_only" in inspect.signature(getattr(QueueService, service_method)).parameters


def test_events_observability_and_execution_contracts() -> None:
    """Verify event configs, observability fields, Cloud Run guards, and Cloud Tasks route schema."""
    assert QueueEventsConfig(channels=False, delivery=EventDeliveryConfig()).channels is False
    with pytest.raises(QueueConfigurationError, match="channels cannot be False"):
        QueueEventsConfig(channels=False, stream=EventStreamConfig())
    assert EventStreamConfig().replay_limit == 0
    assert {"max_stream_duration", "retry_ms"} <= {f.name for f in dataclasses.fields(EventStreamConfig)}
    history_cfg = EventHistoryConfig()
    assert (history_cfg.strict, history_cfg.max_pending, history_cfg.extra_columns) == (False, 2000, ())
    assert {"enable_otel", "enable_prometheus", "enable_sqlcommenter", "metric_prefix"} <= {
        f.name for f in dataclasses.fields(ObservabilityConfig)
    }

    sample_event = QueueEvent(
        type="task.progress",
        scope="task",
        task_id="task-1",
        task_name="imports.process",
        progress_current=50,
        progress_total=100,
        progress_percent=50.0,
        payload={"stage": "importing", "duration_ms": 120.0},
    )
    history_record = event_log_record_from_event(sample_event)
    assert (history_record.stage, history_record.duration_ms) == ("importing", 120.0)

    assert callable(CloudTasksExecutionBackend.schedule_deferred_wakeup)
    cr_cfg = CloudRunExecutionConfig(
        project_id="demo",
        region="us-central1",
        job_name="worker",
        deferred_scheduler="cloudtasks",
    )
    assert cr_cfg.deferred_scheduler == "cloudtasks"
    with pytest.raises(QueueConfigurationError, match="non-empty"):
        CloudRunExecutionConfig(project_id=" ", region="us-central1", job_name="worker")
    with pytest.raises(QueueConfigurationError, match="reserved variable"):
        CloudRunExecutionConfig(
            project_id="demo",
            region="us-central1",
            job_name="worker",
            extra_env={"QUEUES_TASK_ID": "bad"},
        )

    ct_cfg = CloudTasksExecutionConfig(
        project_id="example-project",
        location="us-central1",
        queue_id="default",
        service_url="https://worker.example.run.app",
        service_account_email="queues@example-project.iam.gserviceaccount.com",
        audience="https://worker.example.run.app",
        mount_route=False,
        verify_oidc=True,
        opt={"custom_flag": True},
        overflow_execution_backend="cloudrun",
        overflow_profiles=("heavy",),
    )
    assert ct_cfg.overflow_execution_backend == "cloudrun"
    assert ct_cfg.overflow_profiles == ("heavy",)
    with pytest.raises(QueueConfigurationError, match="must reference a backend registered"):
        QueueConfig(queue_backend="sqlspec", worker=WorkerConfig(placement="external"), execution_backend=ct_cfg)
    route = build_cloud_tasks_route(
        QueueConfig(
            queue_backend="sqlspec",
            worker=WorkerConfig(placement="external"),
            execution_backend=ct_cfg,
            execution_backends=(cr_cfg,),
        )
    )
    data_annotation = route.fn.__annotations__["data"]
    assert data_annotation.__origin__ is CloudTasksDelivery
    body_meta = data_annotation.__metadata__[0]
    assert isinstance(body_meta, BodyKwarg)
    assert body_meta.media_type == RequestEncodingType.JSON


def test_maintenance_schedule_and_enqueue_signature_contracts() -> None:
    """Verify maintenance config derivation, ScheduleConfig metadata, enqueue kwargs, and TaskListPage."""
    ct_cfg = CloudTasksExecutionConfig(
        project_id="example-project",
        location="us-central1",
        queue_id="default",
        service_url="https://worker.example.run.app",
        service_account_email="queues@example-project.iam.gserviceaccount.com",
        audience="https://worker.example.run.app",
        mount_route=False,
        verify_oidc=True,
        opt={"custom_flag": True},
    )

    def _on_complete(summary: QueueMaintenanceSummary, request: Any) -> None:
        _ = (summary, request)

    default_maint = QueueMaintenanceConfig()
    assert default_maint.external_limit == 100
    assert default_maint.event_retention_rules == ()
    assert default_maint.mount_route is False
    assert default_maint.route_path == "/_litestar-queues/maintenance"
    assert default_maint.trust_platform_auth is False
    assert default_maint.verify_oidc is False

    derived_maint = cast("Any", QueueMaintenanceConfig).from_cloud_tasks(
        ct_cfg,
        stale_after=900,
        on_maintenance_complete=_on_complete,
    )
    assert derived_maint.mount_route is False
    assert derived_maint.verify_oidc is True
    assert derived_maint.oidc_audience == "https://worker.example.run.app"
    assert derived_maint.oidc_service_account_email == "queues@example-project.iam.gserviceaccount.com"
    assert derived_maint.opt == {"custom_flag": True}
    assert derived_maint.on_maintenance_complete is _on_complete

    assert ScheduleConfig(task_name="cleanup", interval=60, resident_only=True).as_metadata()["resident_only"] is True
    assert "resident_only" not in ScheduleConfig(task_name="cleanup", interval=60).as_metadata()
    with pytest.raises(QueueConfigurationError, match="oidc_audience"):
        QueueMaintenanceConfig(mount_route=True, verify_oidc=True)
    guarded_maint = QueueMaintenanceConfig(
        mount_route=True,
        verify_oidc=True,
        oidc_audience="https://worker.example.run.app/_litestar-queues/maintenance",
    )
    assert "/_litestar-queues/maintenance" in build_maintenance_route(QueueConfig(maintenance=guarded_maint)).paths

    enqueue_kw_only = {
        name
        for name, param in inspect.signature(QueueService.enqueue).parameters.items()
        if param.kind == inspect.Parameter.KEYWORD_ONLY
    }
    assert enqueue_kw_only == {
        "scheduled_at",
        "run_after",
        "expires_in",
        "expires_at",
        "key",
        "queue",
        "priority",
        "retries",
        "retry_backoff",
        "timeout",
        "execution_backend",
        "execution_profile",
        "description",
        "log_level",
        "log_success",
        "requeue_on_stale",
        "metadata",
    }
    assert "dispatch_checked_at" in {f.name for f in dataclasses.fields(QueuedTaskRecord)}
    assert TaskListPage(items=[], limit=10, offset=0, total=25).has_more is True
    assert TaskListPage(items=[], limit=10, offset=25, total=25).has_more is False
    assert isinstance(QueueService.is_open, property)


@pytest.mark.anyio
async def test_provide_service_decode_arguments_and_enqueue_many() -> None:
    """Verify direct invocation isolation, provide_service binding, decode_arguments, and enqueue_many."""
    clear_task_registry()
    try:
        with pytest.raises(ValueError, match="configures both a key and unique_by"):

            @task("invalid.both", key="fixed", unique_by="task")
            async def _both() -> None:
                pass

        with pytest.raises(ValueError, match="without any identity"):

            @task("invalid.forever", unique_until="forever")
            async def _forever() -> None:
                pass

        @task(name="ids.echo", decode_arguments=True, non_retryable=(ValueError,))
        async def echo_id(item_id: UUID, *, label: str = "ok") -> dict[str, str]:
            return {"item_id": str(item_id), "label": label}

        sample_id = UUID("12345678-1234-5678-1234-567812345678")
        assert await echo_id(sample_id, label="direct") == {"item_id": str(sample_id), "label": "direct"}
        assert get_default_service() is None

        config = QueueConfig(
            queue_backend="memory",
            execution_backend="immediate",
            retry_backoff=RetryBackoff(initial_delay=1.5, jitter=0.1),
        )
        async with config.provide_service() as service:
            assert get_default_service() is service
            assert service.is_open is True

            handle: TaskResult[dict[str, str]] = await echo_id.enqueue(
                str(sample_id),
                label="typed",
                priority=5,
                retry_backoff=0,
            )
            await handle.refresh()
            assert handle.is_terminal is True
            assert handle.result_as(dict) == {"item_id": str(sample_id), "label": "typed"}
            assert handle.record is not None
            assert handle.record.priority == 5
            assert handle.record.kwargs == {"label": "typed"}

            bad_handle = await service.enqueue(echo_id, "not-a-uuid")
            await bad_handle.refresh()
            assert bad_handle.status == "failed"

            many_records = await service.enqueue_many(
                [TaskRequest(task_name="ids.echo", args=(str(sample_id),), key="batch:1")]
            )
            assert len(many_records) == 1
            found = await service.get_task_by_key("batch:1")
            assert found is not None
            assert found.id == many_records[0].id
        assert get_default_service() is None
    finally:
        clear_task_registry()


@pytest.mark.anyio
async def test_forever_uniqueness_and_reset_task_identity() -> None:
    """Verify unique_until='forever' reservations, deduplication, and reset_task_identity."""
    clear_task_registry()
    invocations: list[str] = []
    try:

        @task("bootstrap.seed", key="bootstrap:seed:v1", unique_until="forever")
        async def seed(region: str) -> str:
            invocations.append(region)
            return f"seeded:{region}"

        config = QueueConfig(queue_backend="memory", execution_backend="immediate")
        async with QueueService(config) as service:
            first = await service.enqueue(seed, "us-central1")
            reservation = await service.get_task_identity("bootstrap:seed:v1")
            assert isinstance(reservation, TaskReservation)
            assert reservation.task_id == first.id
            second = await service.enqueue(seed, "europe-west1")
            assert second.id == first.id
            assert invocations == ["us-central1"]
            assert await service.reset_task_identity("bootstrap:seed:v1") is True
            assert await service.get_task_identity("bootstrap:seed:v1") is None
            third = await service.enqueue(seed, "europe-west1")
            assert third.id != first.id
            assert invocations == ["us-central1", "europe-west1"]
    finally:
        clear_task_registry()


@pytest.mark.anyio
async def test_dependency_group_precedence_and_exclusivity() -> None:
    """Verify TaskDependencyGroup LIFO cleanup, _task_context precedence, and resolver exclusivity."""
    clear_task_registry()
    events: list[str] = []
    try:

        @asynccontextmanager
        async def _first(
            task_obj: Task[Any, Any], record: QueuedTaskRecord, context: TaskExecutionContext
        ) -> AsyncGenerator[Mapping[str, object], None]:
            _ = (task_obj, record, context)
            events.append("enter:first")
            try:
                yield {"shared": "first", "only_first": "a"}
            finally:
                events.append("exit:first")

        @asynccontextmanager
        async def _second(
            task_obj: Task[Any, Any], record: QueuedTaskRecord, context: TaskExecutionContext
        ) -> AsyncGenerator[Mapping[str, object], None]:
            _ = (task_obj, record, context)
            events.append("enter:second")
            try:
                yield {"shared": "second", "_task_context": "override-attempt"}
            finally:
                events.append("exit:second")

        group = TaskDependencyGroup(cast("Any", [_first, _second]))

        @task("group.check")
        async def check_group(
            value: str, _task_context: TaskExecutionContext, *, shared: str = "", only_first: str = ""
        ) -> tuple[str, str, str, str]:
            return (value, shared, only_first, _task_context.task_name)

        async with QueueService(
            QueueConfig(queue_backend="memory", execution_backend="immediate", task_dependency_provider=group)
        ) as service:
            res = await service.enqueue(check_group, "x")
            await res.refresh()
            assert res.result == ("x", "second", "a", "group.check")
        assert events == ["enter:first", "enter:second", "exit:second", "exit:first"]

        async def _resolver(
            task_obj: Task[Any, Any], record: QueuedTaskRecord, context: TaskExecutionContext
        ) -> Mapping[str, object]:
            _ = (task_obj, record, context)
            return {}

        with pytest.raises(QueueConfigurationError, match="task_dependency_resolver and task_dependency_provider"):
            QueueConfig(queue_backend="memory", task_dependency_resolver=_resolver, task_dependency_provider=group)
    finally:
        clear_task_registry()


@pytest.mark.anyio
async def test_dishka_integration_and_container_lifecycle() -> None:
    """Verify DishkaTaskDependencyProvider, QueueServiceProvider, TypeError guard, and cleanup."""
    clear_task_registry()
    created: list[_TrackedContainer] = []

    def _make_factory_container() -> Any:
        provider = Provider()
        provider.provide(_GreetingService, scope=Scope.APP)
        wrapped = _TrackedContainer(make_async_container(provider))
        created.append(wrapped)
        return wrapped

    try:
        observed_context: list[tuple[bool, bool]] = []

        @task("dishka.greet", unique_by="arguments", unique_until="terminal")
        async def greet(name: str, *, service: FromDishka["_GreetingService"]) -> str:
            observed_context.append((get_current_task_container() is not None, get_current_app_container() is not None))
            return service.format(name)

        factory_provider = DishkaTaskDependencyProvider(scope=Scope.REQUEST, container_factory=_make_factory_container)
        assert factory_provider.dependency_parameter_names(greet) == frozenset({"service"})
        async with QueueService(
            QueueConfig(
                queue_backend="memory",
                execution_backend="immediate",
                task_dependency_provider=factory_provider,
            )
        ) as service:
            with pytest.raises(TypeError, match="service"):
                await service.enqueue(greet, "Ada", service=_GreetingService())
            done = await service.enqueue(greet, "Ada")
            await done.refresh()
            assert (done.status, done.result) == ("completed", "Hello, Ada")
            assert observed_context == [(True, True)]
            assert get_current_task_container() is None
            assert get_current_app_container() is None
        assert len(created) == 1
        assert created[0].close_count == 1

        dishka_deps = DishkaTaskDependencyProvider(scope=Scope.REQUEST)
        plugin = QueuePlugin(QueueConfig(queue_backend="memory", task_dependency_provider=dishka_deps))
        services = Provider()
        services.provide(_GreetingService, scope=Scope.APP)
        app_container = make_async_container(services, QueueServiceProvider(plugin))
        app = Litestar(plugins=[plugin])
        app.state["dishka_container"] = app_container
        try:
            async with AsyncTestClient(app=app):
                running = plugin.get_running_service()
                async with app_container(scope=Scope.REQUEST) as req_container:
                    assert await req_container.get(QueueService) is running
                    assert isinstance(await req_container.get(QueueEventProducer), QueueEventProducer)
        finally:
            await app_container.close()
    finally:
        clear_task_registry()


@pytest.mark.anyio
async def test_channels_ownership_protector_final_failure_and_cancellation() -> None:
    """Verify Channels ownership, payload sealing, on_final_failure, and cooperative cancellation."""
    clear_task_registry()
    try:
        shared_channels = _CountingChannelsBackend()
        channels_plugin = ChannelsPlugin(backend=shared_channels, arbitrary_channels_allowed=True)
        queue_plugin = QueuePlugin(
            QueueConfig(
                queue_backend="memory",
                events=QueueEventsConfig(channels=shared_channels, delivery=EventDeliveryConfig()),
            )
        )
        async with AsyncTestClient(app=Litestar(plugins=[channels_plugin, queue_plugin])):
            assert shared_channels.startup_calls == 1
        assert shared_channels.shutdown_calls == 1

        server_plugin = QueuePlugin(
            QueueConfig(
                queue_backend="ephemeral",
                worker=WorkerConfig(placement="server"),
                events=QueueEventsConfig(channels=MemoryChannelsBackend(), delivery=EventDeliveryConfig()),
            )
        )
        with pytest.MonkeyPatch.context() as monkeypatch:
            monkeypatch.setenv("LITESTAR_APP", "app:app")
            with (
                pytest.raises(QueueConfigurationError, match="MemoryChannelsBackend"),
                server_plugin.server_lifespan(Litestar(plugins=[server_plugin])),
            ):
                pass

        protector = _PrefixProtector()
        assert isinstance(protector, TaskPayloadProtector)
        final_failures: list[tuple[str, str]] = []

        @task("protected.echo")
        async def protected_echo(payload: str) -> str:
            return payload

        @task(
            "permanent.fail",
            retries=0,
            on_final_failure=lambda record, exc: final_failures.append((record.task_name, str(exc))),
        )
        async def permanent_fail() -> None:
            non_retryable("permanent failure")

        started = asyncio.Event()
        observed_cancel = asyncio.Event()

        @task("long.stream")
        async def long_stream() -> str:
            ctx = require_current_task_context()
            started.set()
            try:
                await ctx.wait_cancelled()
            finally:
                if ctx.is_cancelled:
                    observed_cancel.set()
            ctx.raise_if_cancelled()
            return "unreachable"

        runtime_cfg = QueueConfig(
            queue_backend="memory",
            execution_backend="local",
            worker=WorkerConfig(placement="external", poll_interval=0.02, cancellation_poll_interval=0.02),
            payload_protector=protector,
        )
        async with QueueService(runtime_cfg) as service:
            echo_handle = await service.enqueue(protected_echo, payload="secret", execution_backend="immediate")
            await echo_handle.refresh()
            assert echo_handle.result == "secret"

            fail_handle = await service.enqueue(permanent_fail, execution_backend="immediate")
            await fail_handle.refresh()
            assert fail_handle.status == "failed"
            assert final_failures == [("permanent.fail", "permanent failure")]

            stream_handle = await service.enqueue(long_stream)
            worker = Worker(service, runtime_cfg.worker)
            worker_task = asyncio.create_task(worker.start())
            try:
                await asyncio.wait_for(started.wait(), timeout=2.0)
                assert await stream_handle.cancel(include_running=True) is True
                assert await stream_handle.cancel(include_running=True) is False
                await asyncio.wait_for(observed_cancel.wait(), timeout=2.0)
                await stream_handle.wait(timeout=2.0)
                assert stream_handle.status == "cancelled"
            finally:
                await worker.stop()
                await worker_task
    finally:
        clear_task_registry()


@pytest.mark.anyio
async def test_maintenance_complete_hook_runs_on_http_sweep() -> None:
    """Verify on_maintenance_complete fires on HTTP maintenance sweeps."""
    hook_calls: list[str] = []

    async def _on_complete(summary: QueueMaintenanceSummary, request: Any) -> None:
        assert request.method == "POST"
        hook_calls.append(summary.outcome)

    cfg = QueueConfig(
        queue_backend="memory",
        worker=WorkerConfig(placement="external"),
        maintenance=QueueMaintenanceConfig(
            mount_route=True,
            trust_platform_auth=True,
            on_maintenance_complete=_on_complete,
        ),
    )
    async with AsyncTestClient(app=Litestar(plugins=[QueuePlugin(cfg)])) as client:
        response = await client.post("/_litestar-queues/maintenance")
        assert response.status_code == 200
    assert len(hook_calls) == 1


@pytest.mark.parametrize(
    "retired_symbol",
    (
        "AdvancedAlchemyBackendConfig",
        "QueueEventConfig",
        "run_in_app",
        "EnqueueSpec",
        "EventConfig",
        "EventLogConfig",
        "in_app_worker",
        "allow_unauthenticated",
        "MemoryBackendConfig",
        "AdvancedAlchemyAsyncBackendConfig",
        "AdvancedAlchemySyncBackendConfig",
        "CloudRunExecutorConfig",
        "JobStatus",
        "TaskPriority",
        "BackoffStrategy",
        "ConcurrencyLock",
        "RateLimit",
        "Schedule",
    ),
)
def test_litestar_queues_retired_and_absent_symbols(retired_symbol: str) -> None:
    """Verify retired pack symbols and non-existent names are absent from the package root."""
    assert not hasattr(litestar_queues, retired_symbol)
