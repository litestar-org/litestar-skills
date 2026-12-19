import asyncio
import dataclasses
import inspect
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from importlib.metadata import version
from typing import Any, Literal, cast

import litestar_queues
import pytest
from dishka import FromDishka, Provider, Scope, make_async_container
from litestar import Litestar
from litestar.channels import ChannelsPlugin
from litestar.channels.backends.memory import MemoryChannelsBackend
from litestar.enums import RequestEncodingType
from litestar.params import BodyKwarg
from litestar.testing import AsyncTestClient
from litestar_queues import (
    CloudRunExecutionConfig,
    CloudTasksExecutionConfig,
    EventBufferConfig,
    EventDeliveryConfig,
    EventHistoryConfig,
    EventStreamConfig,
    FinalFailureHandler,
    InMemoryQueueBackend,
    JobCancelledError,
    KafkaExecutionConfig,
    NonRetryableError,
    PubSubExecutionConfig,
    QueueConfig,
    QueueConfigurationError,
    QueuedBackgroundTask,
    QueueDispatchError,
    QueuedTaskRecord,
    QueueEventActor,
    QueueEventEntityRef,
    QueueEventLogRecord,
    QueueEventsConfig,
    QueueEventStageSummary,
    QueueMaintenanceConfig,
    QueueMaintenanceService,
    QueueMaintenanceSummary,
    QueuePlugin,
    QueueService,
    RabbitMQExecutionConfig,
    RetryBackoff,
    ScheduleConfig,
    SqsExecutionConfig,
    Task,
    TaskDependencyProvider,
    TaskDependencyResolver,
    TaskExecutionContext,
    TaskExitCode,
    TaskListPage,
    TaskPayloadProtector,
    TaskReservation,
    TaskStatus,
    Worker,
    WorkerConfig,
    build_maintenance_route,
    consume_one,
    discover_tasks,
    get_current_task_context,
    job_cancelled,
    list_execution_backends,
    list_queue_backends,
    non_retryable,
    publish_task_event,
    publish_task_log,
    publish_task_progress,
    require_current_task_context,
    run_task,
    task,
)
from litestar_queues._cli import queues_group
from litestar_queues.backends.advanced_alchemy import (
    QueueEventHistoryModel,
    QueueEventHistoryModelMixin,
    QueueMaintenanceModel,
    QueueMaintenanceModelMixin,
    QueueTaskModel,
    QueueTaskModelMixin,
    QueueTaskReservationModel,
    QueueTaskReservationModelMixin,
    SQLAlchemyBackendConfig,
)
from litestar_queues.backends.advanced_alchemy.backend import SQLAlchemyBackend
from litestar_queues.backends.base import BaseQueueBackend, ThreadedHeartbeater
from litestar_queues.backends.ephemeral import EphemeralQueueBackend
from litestar_queues.backends.redis import RedisBackendConfig, RedisQueueBackend
from litestar_queues.backends.sqlspec import SQLSpecBackendConfig
from litestar_queues.backends.sqlspec._typing import ADVISORY_LOCK_ADAPTERS
from litestar_queues.backends.sqlspec.backend import SQLSpecQueueBackend
from litestar_queues.backends.sqlspec.extension import (
    DEFAULT_MAINTENANCE_COORDINATION_MODE,
    VALID_MAINTENANCE_COORDINATION_MODES,
    configure_queue_migration_extension,
    validate_maintenance_coordination,
)
from litestar_queues.backends.sqlspec.maintenance import advisory_lock_keys
from litestar_queues.backends.sqlspec.typing import MaintenanceCoordinationMode
from litestar_queues.backends.valkey import ValkeyBackendConfig, ValkeyQueueBackend
from litestar_queues.events import (
    EventHistoryExtraColumn,
    QueueEvent,
    QueueEventProducer,
    QueueEventQuery,
    QueueEventRetentionRule,
    bind_beat_sink,
    bind_task_context,
    create_event_producer,
)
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
from litestar_queues.task import clear_task_registry, get_default_service
from litestar_queues.typing import ASYNCAPI_INSTALLED, asyncapi_message


class _GreetingService:
    def format(self, name: str) -> str:
        return f"Hello, {name}"


def test_litestar_queues_0120_contract() -> None:
    """Verify litestar-queues 0.17.0 package metadata, configs, and CLI contract."""
    assert version("litestar-queues") == "0.17.0"

    config = QueueConfig()
    assert config.worker == WorkerConfig()
    assert config.worker.placement == "server"
    assert config.worker.cancel_on_claim_loss is True
    assert config.worker.expiry_check_interval == 60.0
    assert config.worker.terminal_retention is None
    assert config.worker.terminal_check_interval == 300.0
    assert config.worker.run_app_lifespan is True
    assert config.queue_backend == "ephemeral"
    assert config.execution_backend == "local"
    assert config.stale_requeue_priority == "preserve"
    assert {
        "task_dependency_resolver",
        "task_dependency_provider",
        "error_sanitizer",
        "observability",
        "stale_requeue_priority",
    } <= {field.name for field in dataclasses.fields(QueueConfig)}

    assert SQLAlchemyBackendConfig().worker_wakeups is False
    assert QueueTaskModel is not None
    assert QueueTaskModelMixin is not None
    assert QueueEventHistoryModel is not None
    assert QueueEventHistoryModelMixin is not None
    assert QueueMaintenanceModel is not None
    assert QueueMaintenanceModelMixin is not None
    assert QueueTaskReservationModel is not None
    assert QueueTaskReservationModelMixin is not None
    try:
        from litestar_queues.backends.sqlspec import (
            SQLSpecBackendConfig,
            SQLSpecWorkerWakeupConfig,
        )
        from litestar_queues.backends.sqlspec.extension import (
            configure_queue_migration_extension,
            queue_migration_directory,
        )
        from litestar_queues.backends.sqlspec.schema import validate_queue_sqlspec_config

        sqlspec_backend = SQLSpecBackendConfig()
        assert sqlspec_backend.manage_schema is True
        assert sqlspec_backend.migration_mode == "reconcile"
        assert sqlspec_backend.queue_table_name is None
        assert sqlspec_backend.event_history_table_name is None
        assert sqlspec_backend.maintenance_table_name is None
        assert sqlspec_backend.task_reservation_table_name is None
        assert sqlspec_backend.terminal_ttl is None
        assert isinstance(sqlspec_backend.worker_wakeups, SQLSpecWorkerWakeupConfig)
        assert callable(configure_queue_migration_extension)
        assert callable(validate_queue_sqlspec_config)
        assert queue_migration_directory().is_dir()

        class _ReplicaStub:
            is_replica = True

        class _TenantStub:
            driver_features = {"tenant_strategy": "schema"}

        with pytest.raises(QueueConfigurationError, match="read-replica"):
            validate_queue_sqlspec_config(_ReplicaStub(), parameter_name="heartbeat_pool_config")
        with pytest.raises(QueueConfigurationError, match="tenant_strategy"):
            validate_queue_sqlspec_config(_TenantStub(), parameter_name="SQLSpecBackendConfig.sqlspec")
    except ImportError:
        pass
    assert RedisBackendConfig().worker_wakeups is True
    assert ValkeyBackendConfig().worker_wakeups is True
    assert InMemoryQueueBackend is not None

    assert QueueEventsConfig is not None
    assert QueueMaintenanceConfig is not None
    maintenance_config = QueueMaintenanceConfig()
    assert maintenance_config.external_limit == 100
    assert maintenance_config.event_retention_rules == ()
    assert maintenance_config.mount_route is False
    assert maintenance_config.route_path == "/_litestar-queues/maintenance"
    assert cast("Any", maintenance_config).guards == ()
    assert maintenance_config.trust_platform_auth is False
    assert maintenance_config.verify_oidc is False
    assert maintenance_config.oidc_service_account_email is None
    assert maintenance_config.oidc_audience is None
    with pytest.raises(QueueConfigurationError, match="oidc_audience"):
        QueueMaintenanceConfig(mount_route=True, verify_oidc=True)
    guarded_maintenance = QueueMaintenanceConfig(
        mount_route=True,
        verify_oidc=True,
        oidc_audience="https://worker.example.run.app/_litestar-queues/maintenance",
        oidc_service_account_email="scheduler@example-project.iam.gserviceaccount.com",
    )
    assert callable(build_maintenance_route)
    assert build_maintenance_route(QueueConfig(maintenance=guarded_maintenance)) is not None
    assert QueueMaintenanceService is not None
    assert QueueMaintenanceSummary is not None
    assert ObservabilityConfig is not None
    assert {"enable_otel", "enable_prometheus", "enable_sqlcommenter"} <= {
        field.name for field in dataclasses.fields(ObservabilityConfig)
    }
    assert EventBufferConfig is not None
    assert EventDeliveryConfig is not None
    assert EventStreamConfig is not None
    assert EventHistoryConfig is not None
    history_config = EventHistoryConfig()
    assert history_config.strict is False
    assert history_config.max_pending == 2000
    assert history_config.extra_columns == ()
    assert EventHistoryExtraColumn is not None
    assert QueueEventActor is not None
    assert QueueEventEntityRef is not None
    assert QueueEventLogRecord is not None
    assert QueueEventProducer is not None
    assert QueueEventQuery is not None
    assert QueueEventRetentionRule is not None
    assert QueueEventStageSummary is not None
    assert callable(create_event_producer)
    assert callable(bind_task_context)
    assert callable(bind_beat_sink)
    assert callable(get_current_task_context)
    assert callable(require_current_task_context)
    assert callable(publish_task_event)
    assert callable(publish_task_log)
    assert callable(publish_task_progress)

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
    assert history_record.stage == "importing"
    assert history_record.duration_ms == 120.0

    record_fields = {field.name for field in dataclasses.fields(QueuedTaskRecord)}
    assert "dispatch_checked_at" in record_fields

    assert set(list_queue_backends()) == {
        "advanced-alchemy",
        "ephemeral",
        "memory",
        "redis",
        "sqlspec",
        "valkey",
    }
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
    assert set(queues_group.commands) == {
        "list",
        "run",
        "run-consumer",
        "status",
        "scheduler-health",
        "run-task",
        "run-maintenance",
    }

    assert KafkaExecutionConfig is not None
    assert PubSubExecutionConfig is not None
    assert RabbitMQExecutionConfig is not None
    assert SqsExecutionConfig is not None
    assert CloudRunExecutionConfig is not None
    assert CloudTasksExecutionConfig is not None
    producer_cloud_tasks = CloudTasksExecutionConfig(
        project_id="example-project",
        location="us-central1",
        queue_id="default",
        service_url="https://worker.example.run.app",
        service_account_email="queues@example-project.iam.gserviceaccount.com",
        mount_route=False,
    )
    assert producer_cloud_tasks.mount_route is False
    consumer_cloud_tasks = CloudTasksExecutionConfig(
        project_id="example-project",
        location="us-central1",
        queue_id="default",
        service_url="https://worker.example.run.app",
        service_account_email="queues@example-project.iam.gserviceaccount.com",
        verify_oidc=True,
    )
    assert consumer_cloud_tasks.verify_oidc is True
    assert callable(QueuePlugin.get_running_service)
    assert callable(QueuePlugin.open_worker_service)
    assert callable(QueuePlugin.standalone_app_lifespan)
    assert isinstance(QueueService.is_open, property)
    empty_page = TaskListPage(items=[], limit=10, offset=0, total=25)
    assert empty_page.has_more is True
    last_page = TaskListPage(items=[], limit=10, offset=25, total=25)
    assert last_page.has_more is False

    assert issubclass(NonRetryableError, Exception)
    assert issubclass(JobCancelledError, Exception)
    assert issubclass(QueueConfigurationError, Exception)
    assert issubclass(QueueDispatchError, Exception)
    assert callable(non_retryable)
    assert callable(job_cancelled)
    assert callable(task)
    assert callable(discover_tasks)
    assert callable(consume_one)
    assert callable(run_task)
    assert Task is not None
    assert TaskDependencyProvider is not None
    assert TaskDependencyResolver is not None
    assert TaskExecutionContext is not None
    assert TaskExitCode is not None
    assert TaskReservation is not None
    assert TaskStatus is not None
    assert Worker is not None
    assert QueuedBackgroundTask is not None
    assert ScheduleConfig is not None
    assert RetryBackoff is not None
    assert QueuePlugin is not None
    assert QueueService is not None

    enqueue_sig = inspect.signature(QueueService.enqueue)
    keyword_only_params = {
        name for name, param in enqueue_sig.parameters.items() if param.kind == inspect.Parameter.KEYWORD_ONLY
    }
    assert keyword_only_params == {
        "scheduled_at",
        "run_after",
        "expires_in",
        "expires_at",
        "key",
        "queue",
        "priority",
        "retries",
        "timeout",
        "execution_backend",
        "execution_profile",
        "description",
        "log_level",
        "log_success",
        "requeue_on_stale",
        "metadata",
    }


@pytest.mark.anyio
async def test_litestar_queues_enqueue_options_and_immediate_execution() -> None:
    """Verify Task.__call__, Task.enqueue reserved kwargs, and execution_backend='immediate'."""
    clear_task_registry()
    try:

        @task("accounts.sync", queue="accounts", retries=2, timeout=60)
        async def sync_account(account_id: str, *, user_tag: str = "standard") -> dict[str, str]:
            return {"account_id": account_id, "user_tag": user_tag}

        direct_result = await sync_account("acc-direct", user_tag="inline")
        assert direct_result == {"account_id": "acc-direct", "user_tag": "inline"}
        assert get_default_service() is None

        fallback_handle = await sync_account.enqueue(
            "acc-fallback",
            priority=7,
            description="fallback-run",
            metadata={"origin": "unit-test"},
            user_tag="vip",
        )
        assert fallback_handle.status == "completed"
        assert fallback_handle.result == {"account_id": "acc-fallback", "user_tag": "vip"}
        assert fallback_handle.record is not None
        assert fallback_handle.record.priority == 7
        assert fallback_handle.record.kwargs == {"user_tag": "vip"}
        assert fallback_handle.record.metadata["description"] == "fallback-run"
        assert fallback_handle.record.metadata["origin"] == "unit-test"

        cli_config = QueueConfig(
            queue_backend="memory",
            execution_backend="local",
            worker=WorkerConfig(placement="external"),
        )
        async with QueueService(cli_config) as service:
            cli_handle = await service.enqueue(
                sync_account,
                "acc-cli",
                execution_backend="immediate",
                user_tag="cli",
            )
            await cli_handle.refresh()
            assert cli_handle.status == "completed"
            assert cli_handle.result == {"account_id": "acc-cli", "user_tag": "cli"}
    finally:
        clear_task_registry()


@pytest.mark.anyio
async def test_litestar_queues_forever_uniqueness_and_reset_identity() -> None:
    """Verify unique_until='forever' reservations, collision handling, and reset_task_identity."""
    clear_task_registry()
    try:
        with pytest.raises(ValueError, match="configures both a key and unique_by"):

            @task("invalid.both", key="fixed-key", unique_by="task")
            async def _both() -> None:
                pass

        with pytest.raises(ValueError, match="without any identity"):

            @task("invalid.forever", unique_until="forever")
            async def _forever_without_identity() -> None:
                pass

        invocations: list[str] = []

        @task("bootstrap.seed", key="bootstrap:seed:v1", unique_until="forever")
        async def seed_database(region: str) -> str:
            invocations.append(region)
            return f"seeded:{region}"

        config = QueueConfig(
            queue_backend="memory",
            execution_backend="immediate",
            worker=WorkerConfig(placement="external"),
        )
        async with QueueService(config) as service:
            first = await service.enqueue(seed_database, "us-central1")
            await first.refresh()
            assert first.status == "completed"
            assert first.result == "seeded:us-central1"
            assert invocations == ["us-central1"]

            reservation = await service.get_task_identity("bootstrap:seed:v1")
            assert isinstance(reservation, TaskReservation)
            assert reservation.task_id == first.id

            second = await service.enqueue(seed_database, "europe-west1")
            assert second.id == first.id
            assert invocations == ["us-central1"]

            assert await service.reset_task_identity("bootstrap:seed:v1") is True
            assert await service.get_task_identity("bootstrap:seed:v1") is None

            third = await service.enqueue(seed_database, "europe-west1")
            await third.refresh()
            assert third.id != first.id
            assert third.status == "completed"
            assert third.result == "seeded:europe-west1"
            assert invocations == ["us-central1", "europe-west1"]
    finally:
        clear_task_registry()


@pytest.mark.anyio
async def test_litestar_queues_cooperative_cancellation_and_dependencies() -> None:
    """Verify dependency resolver vs provider mutual exclusivity and cooperative task cancellation."""
    clear_task_registry()
    try:

        async def _resolver(
            task: Task[Any, Any],
            record: QueuedTaskRecord,
            context: TaskExecutionContext,
        ) -> Mapping[str, object]:
            if "injected" not in task.signature.parameters:
                return {}
            return {"injected": f"resolved:{record.task_name}:{context.attempt}:{task.name}"}

        closed_attempts: list[str] = []

        @asynccontextmanager
        async def _provider(
            task: Task[Any, Any],
            record: QueuedTaskRecord,
            context: TaskExecutionContext,
        ) -> AsyncGenerator[Mapping[str, object], None]:
            try:
                if "injected" in task.signature.parameters:
                    yield {"injected": f"provided:{task.name}:{context.attempt}"}
                else:
                    yield {}
            finally:
                closed_attempts.append(str(record.id))

        with pytest.raises(QueueConfigurationError, match="task_dependency_resolver and task_dependency_provider"):
            QueueConfig(
                queue_backend="memory",
                worker=WorkerConfig(placement="external"),
                task_dependency_resolver=_resolver,
                task_dependency_provider=_provider,
            )

        @task("deps.check")
        async def check_dep(value: str, *, injected: str = "") -> str:
            return f"{value}|{injected}"

        resolver_config = QueueConfig(
            queue_backend="memory",
            execution_backend="immediate",
            worker=WorkerConfig(placement="external"),
            task_dependency_resolver=_resolver,
        )
        async with QueueService(resolver_config) as resolver_service:
            res_handle = await resolver_service.enqueue(check_dep, "alpha")
            await res_handle.refresh()
            assert res_handle.result == "alpha|resolved:deps.check:1:deps.check"

        started = asyncio.Event()
        observed_cancellation = asyncio.Event()

        @task("long.stream")
        async def run_stream() -> str:
            context = require_current_task_context()
            started.set()
            try:
                await context.wait_cancelled()
            finally:
                if context.is_cancelled:
                    observed_cancellation.set()
            context.raise_if_cancelled()
            return "unreachable"

        @task("long.cooperative")
        async def run_cooperative() -> str:
            context = require_current_task_context()
            context.mark_cancelled()
            await context.wait_cancelled()
            assert context.is_cancelled is True
            context.raise_if_cancelled()
            return "unreachable"

        provider_config = QueueConfig(
            queue_backend="memory",
            execution_backend="local",
            worker=WorkerConfig(
                placement="external",
                poll_interval=0.02,
                cancellation_poll_interval=0.02,
            ),
            task_dependency_provider=_provider,
        )
        async with QueueService(provider_config) as service:
            prov_handle = await service.enqueue(check_dep, "beta", execution_backend="immediate")
            await prov_handle.refresh()
            assert prov_handle.result == "beta|provided:deps.check:1"
            assert closed_attempts == [str(prov_handle.id)]

            coop_handle = await service.enqueue(run_cooperative, execution_backend="immediate")
            await coop_handle.refresh()
            assert coop_handle.status == "cancelled"
            assert str(coop_handle.id) in closed_attempts

            stream_handle = await service.enqueue(run_stream)
            worker = Worker(service, provider_config.worker)
            worker_task = asyncio.create_task(worker.start())
            try:
                await asyncio.wait_for(started.wait(), timeout=2.0)
                assert await service.cancel_task(stream_handle.id, include_running=True) is True
                assert await service.cancel_task(stream_handle.id, include_running=True) is False
                await asyncio.wait_for(observed_cancellation.wait(), timeout=2.0)
                await stream_handle.wait(timeout=2.0)
                assert stream_handle.status == "cancelled"
            finally:
                await worker.stop()
                await worker_task
            assert str(stream_handle.id) in closed_attempts

        assert "list" in queues_group.commands
        assert hasattr(QueueService, "list_tasks")
        assert TaskListPage is not None
    finally:
        clear_task_registry()


@pytest.mark.parametrize(
    "non_existent_symbol",
    (
        "AdvancedAlchemyAsyncBackendConfig",
        "AdvancedAlchemySyncBackendConfig",
        "MemoryBackendConfig",
        "CloudRunExecutorConfig",
        "JobStatus",
        "TaskPriority",
        "BackoffStrategy",
        "ConcurrencyLock",
        "RateLimit",
        "Schedule",
    ),
)
def test_litestar_queues_removed_symbols_absent(non_existent_symbol: str) -> None:
    """Verify retired and non-existent symbols are absent from the package root."""
    assert not hasattr(litestar_queues, non_existent_symbol)


def test_litestar_queues_cloud_tasks_route_uses_json_body() -> None:
    """Verify build_cloud_tasks_route annotates its payload with JSONBody."""
    config = QueueConfig(
        queue_backend="sqlspec",
        worker=WorkerConfig(placement="external"),
        execution_backend=CloudTasksExecutionConfig(
            project_id="example-project",
            location="us-central1",
            queue_id="default",
            service_url="https://worker.example.run.app",
            service_account_email="queues@example-project.iam.gserviceaccount.com",
            verify_oidc=True,
        ),
    )
    route = build_cloud_tasks_route(config)
    data_annotation = route.fn.__annotations__["data"]
    assert data_annotation.__origin__ is CloudTasksDelivery
    body_meta = data_annotation.__metadata__[0]
    assert isinstance(body_meta, BodyKwarg)
    assert body_meta.media_type == RequestEncodingType.JSON


class _TrackedContainer:
    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.close_count = 0

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self._inner(*args, **kwargs)

    async def close(self, exception: BaseException | None = None) -> None:
        self.close_count += 1
        await self._inner.close(exception)


@pytest.mark.anyio
async def test_litestar_queues_dishka_integration_contract() -> None:
    """Verify DishkaTaskDependencyProvider, QueueServiceProvider, and container helpers."""
    clear_task_registry()
    created: list[_TrackedContainer] = []

    def _make_factory_container() -> Any:
        provider = Provider()
        provider.provide(_GreetingService, scope=Scope.APP)
        wrapped = _TrackedContainer(make_async_container(provider))
        created.append(wrapped)
        return wrapped

    try:
        provider = DishkaTaskDependencyProvider(scope=Scope.REQUEST, container_factory=_make_factory_container)
        observed_containers: list[tuple[bool, bool]] = []

        @task("dishka.greet", unique_by="arguments", unique_until="terminal")
        async def greet(
            name: str,
            mode: Literal["short", "long"] = "short",
            *,
            service: FromDishka["_GreetingService"],
        ) -> str:
            observed_containers.append(
                (get_current_task_container() is not None, get_current_app_container() is not None)
            )
            return f"{mode}:{service.format(name)}"

        assert provider.dependency_parameter_names(greet) == frozenset({"service"})

        config = QueueConfig(
            queue_backend="memory",
            execution_backend="immediate",
            worker=WorkerConfig(placement="external"),
            task_dependency_provider=provider,
        )
        async with QueueService(config) as service:
            assert service.is_open is True
            with pytest.raises(TypeError, match="service"):
                await service.enqueue(greet, "Ada", service=_GreetingService())

            handle = await service.enqueue(greet, "Ada")
            await handle.refresh()
            assert handle.status == "completed", handle.error
            assert handle.result == "short:Hello, Ada"
            assert handle.record is not None
            assert "service" not in handle.record.kwargs
            assert observed_containers == [(True, True)]
            assert get_current_task_container() is None
            assert get_current_app_container() is None

        assert len(created) == 1
        assert created[0].close_count == 1

        plugin_dependencies = DishkaTaskDependencyProvider(scope=Scope.REQUEST)
        plugin = QueuePlugin(
            QueueConfig(
                queue_backend="memory",
                worker=WorkerConfig(placement="asgi"),
                task_dependency_provider=plugin_dependencies,
            )
        )
        with pytest.raises(RuntimeError, match="not running"):
            plugin.get_running_service()

        services = Provider()
        services.provide(_GreetingService, scope=Scope.APP)
        app_container = make_async_container(services, QueueServiceProvider(plugin))
        plugin_dependencies.bind(app_container)
        app = Litestar(plugins=[plugin])
        try:
            async with AsyncTestClient(app=app):
                running_service = plugin.get_running_service()
                assert running_service.is_open is True
                async with app_container(scope=Scope.REQUEST) as request_container:
                    assert await request_container.get(QueueService) is running_service
                    producer = await request_container.get(QueueEventProducer)
                    assert isinstance(producer, QueueEventProducer)
            with pytest.raises(RuntimeError, match="not running"):
                plugin.get_running_service()
        finally:
            await app_container.close()
    finally:
        clear_task_registry()


@pytest.mark.anyio
async def test_litestar_queues_enqueue_precedence_and_channels_ownership() -> None:
    """Verify positional enqueue precedence, _task_context priority, and Channels ownership."""
    clear_task_registry()
    try:

        async def _resolver(
            task_obj: Task[Any, Any],
            record: QueuedTaskRecord,
            context: TaskExecutionContext,
        ) -> Mapping[str, object]:
            _ = (task_obj, record, context)
            return {"value": "from-resolver", "_task_context": "invalid"}

        @task("precedence.check")
        async def check_precedence(value: str, _task_context: TaskExecutionContext) -> tuple[str, str]:
            return (value, _task_context.task_name)

        config = QueueConfig(
            queue_backend="memory",
            execution_backend="immediate",
            worker=WorkerConfig(placement="external"),
            task_dependency_resolver=_resolver,
        )
        async with QueueService(config) as service:
            handle = await service.enqueue(check_precedence, "positional-arg")
            await handle.refresh()
            assert handle.status == "completed"
            assert handle.result == ("positional-arg", "precedence.check")

        startup_calls = 0
        shutdown_calls = 0

        class _CountingChannelsBackend(MemoryChannelsBackend):
            async def on_startup(self) -> None:
                nonlocal startup_calls
                startup_calls += 1
                await super().on_startup()

            async def on_shutdown(self) -> None:
                nonlocal shutdown_calls
                shutdown_calls += 1
                await super().on_shutdown()

        shared_backend = _CountingChannelsBackend()
        channels_plugin = ChannelsPlugin(backend=shared_backend, arbitrary_channels_allowed=True)
        shared_queue_plugin = QueuePlugin(
            QueueConfig(
                queue_backend="memory",
                worker=WorkerConfig(placement="asgi"),
                events=QueueEventsConfig(channels=shared_backend, delivery=EventDeliveryConfig()),
            )
        )
        shared_app = Litestar(plugins=[channels_plugin, shared_queue_plugin])
        async with AsyncTestClient(app=shared_app):
            assert startup_calls == 1
        assert shutdown_calls == 1

        server_plugin = QueuePlugin(
            QueueConfig(
                queue_backend="ephemeral",
                worker=WorkerConfig(placement="server"),
                events=QueueEventsConfig(channels=MemoryChannelsBackend(), delivery=EventDeliveryConfig()),
            )
        )
        server_app = Litestar(plugins=[server_plugin])
        with pytest.MonkeyPatch.context() as monkeypatch:
            monkeypatch.setenv("LITESTAR_APP", "app:app")
            with (
                pytest.raises(QueueConfigurationError, match="MemoryChannelsBackend"),
                server_plugin.server_lifespan(server_app),
            ):
                pass
    finally:
        clear_task_registry()


@pytest.mark.anyio
async def test_litestar_queues_0170_features_contract() -> None:
    """Verify 0.17.0 advisory locks, overflow, opt, failure hooks, heartbeats, payload sealing, and AsyncAPI."""
    assert isinstance(ASYNCAPI_INSTALLED, bool)
    assert callable(asyncapi_message)
    assert FinalFailureHandler is not None
    assert MaintenanceCoordinationMode is not None
    assert DEFAULT_MAINTENANCE_COORDINATION_MODE == "table"
    assert frozenset({"table", "advisory_lock"}) == VALID_MAINTENANCE_COORDINATION_MODES
    assert frozenset({"asyncpg", "psycopg", "psqlpy"}) == ADVISORY_LOCK_ADAPTERS
    assert validate_maintenance_coordination("advisory_lock") == "advisory_lock"
    assert SQLSpecBackendConfig().maintenance_coordination == "table"
    assert "maintenance_coordination" in inspect.signature(configure_queue_migration_extension).parameters
    lock_pair = advisory_lock_keys("litestar_queues", "maintenance")
    assert len(lock_pair) == 2
    assert all(isinstance(part, int) for part in lock_pair)

    ct_cfg = CloudTasksExecutionConfig(
        project_id="demo",
        location="us-central1",
        queue_id="default",
        service_url="https://worker.example.run.app",
        service_account_email="worker@demo.iam.gserviceaccount.com",
        trust_platform_auth=True,
        opt={"custom_flag": True},
        overflow_execution_backend="cloudrun",
        overflow_profiles=("heavy",),
    )
    assert ct_cfg.opt == {"custom_flag": True}
    assert ct_cfg.overflow_execution_backend == "cloudrun"
    assert ct_cfg.overflow_profiles == ("heavy",)
    assert callable(CloudTasksExecutionBackend.schedule_deferred_wakeup)
    cr_cfg = CloudRunExecutionConfig(
        project_id="demo",
        region="us-central1",
        job_name="worker",
        deferred_scheduler="cloudtasks",
    )
    assert cr_cfg.deferred_scheduler == "cloudtasks"
    maint_cfg = QueueMaintenanceConfig(opt={"audit": "maint"})
    assert maint_cfg.opt == {"audit": "maint"}

    assert WorkerConfig().threaded_heartbeat is False
    with pytest.raises(QueueConfigurationError):
        WorkerConfig(threaded_heartbeat=cast("Any", "yes"))
    assert InMemoryQueueBackend.open_threaded_heartbeater is not BaseQueueBackend.open_threaded_heartbeater
    assert EphemeralQueueBackend.open_threaded_heartbeater is not BaseQueueBackend.open_threaded_heartbeater
    assert SQLSpecQueueBackend.open_threaded_heartbeater is not BaseQueueBackend.open_threaded_heartbeater
    assert RedisQueueBackend.open_threaded_heartbeater is BaseQueueBackend.open_threaded_heartbeater
    assert ValkeyQueueBackend.open_threaded_heartbeater is BaseQueueBackend.open_threaded_heartbeater
    assert SQLAlchemyBackend.open_threaded_heartbeater is BaseQueueBackend.open_threaded_heartbeater
    heartbeater = InMemoryQueueBackend().open_threaded_heartbeater()
    assert isinstance(heartbeater, ThreadedHeartbeater)
    heartbeater.close()

    schedule = ScheduleConfig(task_name="cleanup", interval=60, resident_only=True)
    assert schedule.resident_only is True
    assert schedule.as_metadata()["resident_only"] is True
    assert "resident_only" not in ScheduleConfig(task_name="cleanup", interval=60).as_metadata()
    for method_name in ("execute_record", "initialize_schedules", "has_registered_schedules", "reassert_schedules"):
        assert "include_resident_only" in inspect.signature(getattr(QueueService, method_name)).parameters

    assert callable(DishkaTaskDependencyProvider.bind_app_state)
    assert callable(DishkaTaskDependencyProvider.unbind_app_state)

    class _XorProtector:
        def seal(self, task_name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
            _ = task_name
            return {key: f"sealed:{value}" for key, value in kwargs.items()}

        def unseal(self, task_name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
            _ = task_name
            return {key: str(value).removeprefix("sealed:") for key, value in kwargs.items()}

    protector = _XorProtector()
    assert isinstance(protector, TaskPayloadProtector)
    with pytest.raises(QueueConfigurationError):
        QueueConfig(payload_protector=cast("Any", object()))

    clear_task_registry()
    final_failures: list[tuple[str, str]] = []

    def _on_final_failure(record: QueuedTaskRecord, exc: BaseException) -> None:
        final_failures.append((record.task_name, str(exc)))

    try:

        @task("protected.echo")
        async def protected_echo(payload: str) -> str:
            return payload

        @task("permanent.fail", retries=0, on_final_failure=_on_final_failure)
        async def permanent_fail() -> None:
            non_retryable("permanent failure")

        assert permanent_fail.on_final_failure is _on_final_failure
        cfg = QueueConfig(
            queue_backend="memory",
            execution_backend="immediate",
            worker=WorkerConfig(placement="external"),
            payload_protector=protector,
        )
        async with QueueService(cfg) as service:
            echo_handle = await service.enqueue(protected_echo, payload="sealed-val")
            await echo_handle.refresh()
            assert echo_handle.status == "completed"
            assert echo_handle.result == "sealed-val"

            fail_handle = await service.enqueue(permanent_fail)
            await fail_handle.refresh()
            assert fail_handle.status == "failed"
            assert final_failures == [("permanent.fail", "permanent failure")]
    finally:
        clear_task_registry()
