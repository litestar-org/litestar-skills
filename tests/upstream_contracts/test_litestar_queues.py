import asyncio
import dataclasses
import inspect
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from typing import Any, cast
from uuid import UUID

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
    CONFIG_FACTORY_ENV,
    TASK_ID_ENV,
    CloudRunExecutionConfig,
    CloudTasksExecutionConfig,
    EventDeliveryConfig,
    EventHistoryConfig,
    EventStreamConfig,
    FinalFailureHandler,
    InMemoryQueueBackend,
    JobCancelledError,
    KafkaExecutionConfig,
    MaintenanceCompleteHandler,
    NonRetryableError,
    PubSubExecutionConfig,
    QueueConfig,
    QueueConfigurationError,
    QueuedBackgroundTask,
    QueueDispatchError,
    QueuedTaskRecord,
    QueueEventBufferFull,
    QueueEventsConfig,
    QueueMaintenanceConfig,
    QueueMaintenanceService,
    QueueMaintenanceSummary,
    QueuePlugin,
    QueueService,
    QueueWarning,
    RabbitMQExecutionConfig,
    RetryBackoff,
    ScheduleConfig,
    SqsExecutionConfig,
    StaleFailureHandler,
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
    discover_tasks,
    get_default_service,
    job_cancelled,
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
    QueueEventHistoryModelMixin,
    QueueMaintenanceModel,
    QueueMaintenanceModelMixin,
    QueueTaskModel,
    QueueTaskModelMixin,
    QueueTaskReservationModel,
    QueueTaskReservationModelMixin,
    SQLAlchemyBackendConfig,
)
from litestar_queues.backends.base import (
    EXTERNAL_DISPATCH_RESERVATION_PREFIX,
    BaseQueueBackend,
    ThreadedHeartbeater,
    is_dispatch_reservation_stale,
)
from litestar_queues.backends.ephemeral import EphemeralQueueBackend
from litestar_queues.backends.redis import RedisBackendConfig
from litestar_queues.backends.sqlspec import SQLSpecBackendConfig, SQLSpecWorkerWakeupConfig
from litestar_queues.backends.sqlspec._typing import ADVISORY_LOCK_ADAPTERS
from litestar_queues.backends.sqlspec.backend import SQLSpecQueueBackend
from litestar_queues.backends.sqlspec.extension import (
    DEFAULT_MAINTENANCE_COORDINATION_MODE,
    VALID_MAINTENANCE_COORDINATION_MODES,
    configure_queue_migration_extension,
    validate_maintenance_coordination,
)
from litestar_queues.backends.sqlspec.maintenance import advisory_lock_keys
from litestar_queues.backends.sqlspec.schema import validate_queue_sqlspec_config
from litestar_queues.backends.sqlspec.stores._dialects import MySQLQueueStore
from litestar_queues.backends.sqlspec.typing import MaintenanceCoordinationMode
from litestar_queues.backends.valkey import ValkeyBackendConfig
from litestar_queues.events import QueueEventProducer
from litestar_queues.execution.cloudtasks.backend import CloudTasksExecutionBackend
from litestar_queues.execution.cloudtasks.routes import CloudTasksDelivery, build_cloud_tasks_route
from litestar_queues.integrations.dishka import (
    DishkaTaskDependencyProvider,
    QueueServiceProvider,
    get_current_app_container,
    get_current_task_container,
)
from litestar_queues.observability import ObservabilityConfig
from litestar_queues.typing import ASYNCAPI_INSTALLED, asyncapi_message


class _GreetingService:
    def format(self, name: str) -> str:
        return f"Hello, {name}"


def test_litestar_queues_config_backends_and_cli_contract() -> None:
    """Verify QueueConfig defaults, smart placement, backends, CLI facade, and 0.18-0.21 config contracts."""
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
        opt={"custom_flag": True},
        overflow_execution_backend="cloudrun",
        overflow_profiles=("heavy",),
    )
    cr_overflow = CloudRunExecutionConfig(project_id="example-project", region="us-central1", job_name="worker-job")
    ct_queue_cfg = QueueConfig(queue_backend="sqlspec", execution_backend=ct_cfg, execution_backends=(cr_overflow,))
    assert ct_queue_cfg.worker.placement == "external"

    backoff_cfg = QueueConfig(retry_backoff=2.5)
    assert backoff_cfg.retry_backoff == RetryBackoff(initial_delay=2.5)
    assert RetryBackoff(initial_delay=1.0, multiplier=2.0, max_delay=30.0, jitter=0.2).jitter == 0.2
    with pytest.raises(QueueConfigurationError, match="retry_backoff"):
        QueueConfig(retry_backoff=-1.0)

    assert CONFIG_FACTORY_ENV
    assert TASK_ID_ENV
    assert issubclass(QueueWarning, Warning)
    assert issubclass(QueueEventBufferFull, Exception)
    assert issubclass(NonRetryableError, Exception)
    assert issubclass(JobCancelledError, Exception)
    assert issubclass(QueueDispatchError, Exception)
    assert callable(non_retryable)
    assert callable(job_cancelled)
    assert callable(discover_tasks)
    assert FinalFailureHandler is not None
    assert StaleFailureHandler is not None
    assert MaintenanceCompleteHandler is not None
    assert QueuedBackgroundTask is not None
    assert TaskStatus is not None
    assert isinstance(ASYNCAPI_INSTALLED, bool)
    assert callable(asyncapi_message)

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

    assert SQLAlchemyBackendConfig().worker_wakeups is False
    assert SQLAlchemyBackendConfig().model_class is QueueTaskModel
    assert SQLAlchemyBackendConfig().event_history_model_class is QueueEventHistoryModel
    assert SQLAlchemyBackendConfig().maintenance_model_class is QueueMaintenanceModel
    assert SQLAlchemyBackendConfig().task_reservation_model_class is QueueTaskReservationModel
    assert QueueTaskModelMixin is not None
    assert QueueEventHistoryModelMixin is not None
    assert QueueMaintenanceModelMixin is not None
    assert QueueTaskReservationModelMixin is not None
    assert RedisBackendConfig().worker_wakeups is True
    assert ValkeyBackendConfig().worker_wakeups is True

    sqlspec_backend = SQLSpecBackendConfig()
    assert sqlspec_backend.manage_schema is True
    assert sqlspec_backend.migration_mode == "reconcile"
    assert sqlspec_backend.maintenance_coordination == "table"
    assert sqlspec_backend.native_uuid_id is False
    assert sqlspec_backend.queue_store_class is None
    assert isinstance(sqlspec_backend.worker_wakeups, SQLSpecWorkerWakeupConfig)
    assert MaintenanceCoordinationMode is not None
    assert DEFAULT_MAINTENANCE_COORDINATION_MODE == "table"
    assert frozenset({"table", "advisory_lock"}) == VALID_MAINTENANCE_COORDINATION_MODES
    assert frozenset({"asyncpg", "psycopg", "psqlpy"}) == ADVISORY_LOCK_ADAPTERS
    assert validate_maintenance_coordination("advisory_lock") == "advisory_lock"
    assert "maintenance_coordination" in inspect.signature(configure_queue_migration_extension).parameters
    assert len(advisory_lock_keys("litestar_queues", "maintenance")) == 2
    assert MySQLQueueStore.supports_native_uuid_id is False

    class _ReplicaStub:
        is_replica = True

    class _TenantStub:
        driver_features = {"tenant_strategy": "schema"}

    with pytest.raises(QueueConfigurationError, match="read-replica"):
        validate_queue_sqlspec_config(_ReplicaStub(), parameter_name="heartbeat_pool_config")
    with pytest.raises(QueueConfigurationError, match="tenant_strategy"):
        validate_queue_sqlspec_config(_TenantStub(), parameter_name="SQLSpecBackendConfig.sqlspec")

    assert InMemoryQueueBackend.open_threaded_heartbeater is not BaseQueueBackend.open_threaded_heartbeater
    assert EphemeralQueueBackend.open_threaded_heartbeater is not BaseQueueBackend.open_threaded_heartbeater
    assert SQLSpecQueueBackend.open_threaded_heartbeater is not BaseQueueBackend.open_threaded_heartbeater
    heartbeater = InMemoryQueueBackend().open_threaded_heartbeater()
    assert isinstance(heartbeater, ThreadedHeartbeater)
    heartbeater.close()

    assert is_dispatch_reservation_stale(None) is False
    assert is_dispatch_reservation_stale("exec-ref-1") is False
    assert is_dispatch_reservation_stale(f"{EXTERNAL_DISPATCH_RESERVATION_PREFIX}0:abc") is True

    for method_name, expected_kw in (
        ("fail_task", "expected_execution_ref"),
        ("fail_task", "expected_status"),
        ("fail_task", "clear_execution_ref"),
        ("complete_task", "expected_execution_ref"),
        ("cancel_task", "expected_execution_ref"),
    ):
        assert expected_kw in inspect.signature(getattr(BaseQueueBackend, method_name)).parameters

    events_no_channels = QueueEventsConfig(channels=False, delivery=EventDeliveryConfig())
    assert events_no_channels.channels is False
    with pytest.raises(QueueConfigurationError, match="channels cannot be False"):
        QueueEventsConfig(channels=False, stream=EventStreamConfig())
    assert EventStreamConfig().replay_limit == 0
    assert {"max_stream_duration", "retry_ms"} <= {f.name for f in dataclasses.fields(EventStreamConfig)}
    assert {"extra_columns", "strict", "max_pending"} <= {f.name for f in dataclasses.fields(EventHistoryConfig)}
    assert {"enable_otel", "enable_prometheus", "enable_sqlcommenter", "metric_prefix"} <= {
        f.name for f in dataclasses.fields(ObservabilityConfig)
    }
    for helper in (publish_task_event, publish_task_log, publish_task_progress):
        assert "strict" in inspect.signature(helper).parameters

    assert KafkaExecutionConfig is not None
    assert PubSubExecutionConfig is not None
    assert RabbitMQExecutionConfig is not None
    assert SqsExecutionConfig is not None
    assert callable(CloudTasksExecutionBackend.schedule_deferred_wakeup)
    cr_cfg = CloudRunExecutionConfig(
        project_id="demo",
        region="us-central1",
        job_name="worker",
        deferred_scheduler="cloudtasks",
    )
    assert cr_cfg.deferred_scheduler == "cloudtasks"
    with pytest.raises(QueueConfigurationError):
        CloudRunExecutionConfig(project_id=" ", region="us-central1", job_name="worker")
    with pytest.raises(QueueConfigurationError):
        CloudRunExecutionConfig(
            project_id="demo",
            region="us-central1",
            job_name="worker",
            extra_env={"QUEUES_TASK_ID": "bad"},
        )

    route = build_cloud_tasks_route(
        QueueConfig(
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
    )
    data_annotation = route.fn.__annotations__["data"]
    assert data_annotation.__origin__ is CloudTasksDelivery
    body_meta = data_annotation.__metadata__[0]
    assert isinstance(body_meta, BodyKwarg)
    assert body_meta.media_type == RequestEncodingType.JSON

    def _on_complete(summary: QueueMaintenanceSummary, request: Any) -> None:
        _ = (summary, request)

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
    assert QueueMaintenanceService is not None
    assert "include_resident_only" in inspect.signature(QueueService.reconcile_external_result).parameters
    assert ScheduleConfig(task_name="cleanup", interval=60, resident_only=True).resident_only is True
    with pytest.raises(QueueConfigurationError, match="oidc_audience"):
        QueueMaintenanceConfig(mount_route=True, verify_oidc=True)
    guarded_maint = QueueMaintenanceConfig(
        mount_route=True,
        verify_oidc=True,
        oidc_audience="https://worker.example.run.app/_litestar-queues/maintenance",
    )
    assert build_maintenance_route(QueueConfig(maintenance=guarded_maint)) is not None

    enqueue_kw_only = {
        name
        for name, param in inspect.signature(QueueService.enqueue).parameters.items()
        if param.kind == inspect.Parameter.KEYWORD_ONLY
    }
    assert {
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
    } == enqueue_kw_only
    assert "dispatch_checked_at" in {f.name for f in dataclasses.fields(QueuedTaskRecord)}
    assert TaskListPage(items=[], limit=10, offset=0, total=25).has_more is True
    assert TaskListPage(items=[], limit=10, offset=25, total=25).has_more is False
    assert callable(QueuePlugin.open_worker_service)
    assert callable(QueuePlugin.standalone_app_lifespan)
    assert isinstance(QueueService.is_open, property)


@pytest.mark.anyio
async def test_litestar_queues_tasks_results_retry_decode_and_uniqueness() -> None:
    """Verify provide_service, decode_arguments, TaskResult helpers, enqueue_many, and uniqueness rules."""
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
        config = QueueConfig(
            queue_backend="memory",
            execution_backend="immediate",
            retry_backoff=RetryBackoff(initial_delay=1.5, jitter=0.1),
        )
        assert get_default_service() is None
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

        invocations: list[str] = []

        @task("bootstrap.seed", key="bootstrap:seed:v1", unique_until="forever")
        async def seed(region: str) -> str:
            invocations.append(region)
            return f"seeded:{region}"

        async with QueueService(config) as service:
            first = await service.enqueue(seed, "us-central1")
            reservation = await service.get_task_identity("bootstrap:seed:v1")
            assert isinstance(reservation, TaskReservation)
            assert reservation.task_id == first.id
            second = await service.enqueue(seed, "europe-west1")
            assert second.id == first.id
            assert invocations == ["us-central1"]
            assert await service.reset_task_identity("bootstrap:seed:v1") is True
            third = await service.enqueue(seed, "europe-west1")
            assert third.id != first.id
            assert invocations == ["us-central1", "europe-west1"]
    finally:
        clear_task_registry()


@pytest.mark.anyio
async def test_litestar_queues_di_dishka_channels_protector_and_cancellation() -> None:
    """Verify TaskDependencyGroup, Dishka integration, Channels ownership, payload sealing, and cancellation."""
    clear_task_registry()
    try:
        events: list[str] = []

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
                yield {"shared": "second"}
            finally:
                events.append("exit:second")

        group = TaskDependencyGroup(cast("Any", [_first, _second]))

        @task("group.check")
        async def check_group(
            value: str, _task_context: TaskExecutionContext, *, shared: str = "", only_first: str = ""
        ) -> tuple[str, str, str, str]:
            return (value, shared, only_first, _task_context.task_name)

        group_cfg = QueueConfig(
            queue_backend="memory",
            execution_backend="immediate",
            task_dependency_provider=group,
        )
        async with QueueService(group_cfg) as service:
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
            QueueConfig(
                queue_backend="memory",
                task_dependency_resolver=_resolver,
                task_dependency_provider=group,
            )

        observed_context: list[tuple[bool, bool, bool]] = []

        @task("dishka.greet", unique_by="arguments", unique_until="terminal")
        async def greet(name: str, *, service: FromDishka["_GreetingService"]) -> str:
            observed_context.append(
                (
                    get_current_task_container() is not None,
                    get_current_app_container() is not None,
                    callable(getattr(service, "format", None)),
                )
            )
            return service.format(name)

        dishka_deps = DishkaTaskDependencyProvider(scope=Scope.REQUEST)
        assert dishka_deps.dependency_parameter_names(greet) == frozenset({"service"})
        plugin = QueuePlugin(QueueConfig(queue_backend="memory", task_dependency_provider=dishka_deps))
        services = Provider()
        services.provide(_GreetingService, scope=Scope.APP)
        app_container = make_async_container(services, QueueServiceProvider(plugin))
        app = Litestar(plugins=[plugin])
        app.state["dishka_container"] = app_container
        try:
            async with AsyncTestClient(app=app):
                running = plugin.get_running_service()
                with pytest.raises(TypeError, match="service"):
                    await running.enqueue(greet, "Ada", service=_GreetingService())
                async with app_container(scope=Scope.REQUEST) as req_container:
                    assert await req_container.get(QueueService) is running
                    assert isinstance(await req_container.get(QueueEventProducer), QueueEventProducer)
                done = await running.enqueue(greet, "Ada", execution_backend="immediate")
                await done.refresh()
                assert done.status == "completed"
                assert done.result == "Hello, Ada"
                assert observed_context == [(True, True, True)]
        finally:
            await app_container.close()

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

        shared_channels = _CountingChannelsBackend()
        channels_plugin = ChannelsPlugin(backend=shared_channels, arbitrary_channels_allowed=True)
        queue_plugin = QueuePlugin(
            QueueConfig(
                queue_backend="memory",
                events=QueueEventsConfig(channels=shared_channels, delivery=EventDeliveryConfig()),
            )
        )
        async with AsyncTestClient(app=Litestar(plugins=[channels_plugin, queue_plugin])):
            assert startup_calls == 1
        assert shutdown_calls == 1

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

        class _PrefixProtector:
            def seal(self, task_name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
                _ = task_name
                return {k: f"sealed:{v}" for k, v in kwargs.items()}

            def unseal(self, task_name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
                _ = task_name
                return {k: str(v).removeprefix("sealed:") for k, v in kwargs.items()}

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
                await asyncio.wait_for(observed_cancel.wait(), timeout=2.0)
                await stream_handle.wait(timeout=2.0)
                assert stream_handle.status == "cancelled"
            finally:
                await worker.stop()
                await worker_task
    finally:
        clear_task_registry()


@pytest.mark.anyio
async def test_litestar_queues_maintenance_complete_hook() -> None:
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
    app = Litestar(plugins=[QueuePlugin(cfg)])
    async with AsyncTestClient(app=app) as client:
        response = await client.post("/_litestar-queues/maintenance")
        assert response.status_code == 200
    assert len(hook_calls) == 1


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
