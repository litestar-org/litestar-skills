import asyncio
import dataclasses
import inspect
from importlib.metadata import version
from typing import Any, cast

import litestar_saq
import pytest
from litestar import Litestar, Router, get
from litestar.config.app import AppConfig
from litestar.di import NamedDependency, Provide
from litestar.exceptions import ImproperlyConfiguredException
from litestar.plugins import CLIPlugin, InitPlugin
from litestar_saq import (
    OPENTELEMETRY_INSTALLED,
    CronJob,
    HeartbeatManager,
    HttpQueueOptions,
    Job,
    PostgresQueueOptions,
    QueueConfig,
    RedisQueueOptions,
    SAQConfig,
    SAQPlugin,
    TaskQueues,
    Worker,
    after_process_logger,
    before_process_logger,
    monitored_job,
    shutdown_logger,
    startup_logger,
    timing_after_process,
    timing_before_process,
)
from litestar_saq import cli as saq_cli
from litestar_saq import config as saq_config_module
from litestar_saq import controllers as saq_controllers
from litestar_saq import decorators as saq_decorators
from litestar_saq import instrumentation as saq_instrumentation
from litestar_saq import typing as saq_typing
from litestar_saq.exceptions import ImproperConfigurationError
from psycopg_pool import AsyncConnectionPool
from saq.job import ACTIVE_STATUSES, TERMINAL_STATUSES, UNSUCCESSFUL_TERMINAL_STATUSES, Status
from saq.queue.postgres import PostgresQueue
from saq.types import Context, PartialTimersDict, TimersDict
from saq.web import common as saq_web_common
from saq.worker import Worker as SaqWorker


async def _top_level_saq_task(ctx: Context) -> None:
    _ = ctx


def test_litestar_saq_091_metadata_and_exports() -> None:
    """Verify litestar-saq 0.9.1 and saq 0.26.5 metadata, exports, slots, and option schemas."""
    assert version("litestar-saq") == "0.9.1"
    assert version("saq") == "0.26.5"

    expected_exports = {
        "OPENTELEMETRY_INSTALLED",
        "CronJob",
        "HeartbeatManager",
        "HttpQueueOptions",
        "Job",
        "PostgresQueueOptions",
        "QueueConfig",
        "RedisQueueOptions",
        "SAQConfig",
        "SAQPlugin",
        "TaskQueues",
        "Worker",
        "after_process_logger",
        "before_process_logger",
        "monitored_job",
        "shutdown_logger",
        "startup_logger",
        "timing_after_process",
        "timing_before_process",
    }
    assert set(litestar_saq.__all__) == expected_exports
    assert set(saq_config_module.__all__) == {
        "HookInput",
        "HttpQueueOptions",
        "PostgresQueueOptions",
        "QueueConfig",
        "RedisQueueOptions",
        "SAQConfig",
        "TaskInput",
        "TaskQueues",
        "serializer",
    }
    assert isinstance(OPENTELEMETRY_INSTALLED, bool)
    assert issubclass(SAQPlugin, InitPlugin)
    assert issubclass(SAQPlugin, CLIPlugin)
    assert hasattr(TaskQueues, "__slots__")
    assert hasattr(SAQConfig, "__slots__")
    assert hasattr(QueueConfig, "__slots__")
    assert hasattr(SAQPlugin, "__slots__")
    assert hasattr(HeartbeatManager, "__slots__")
    assert hasattr(saq_instrumentation.InstrumentedQueue, "__slots__")
    assert set(PostgresQueueOptions.__annotations__) == {
        "versions_table",
        "jobs_table",
        "stats_table",
        "min_size",
        "max_size",
        "saq_lock_keyspace",
        "priorities",
        "swept_error_message",
        "manage_pool_lifecycle",
    }
    assert set(RedisQueueOptions.__annotations__) == {
        "max_concurrent_ops",
        "swept_error_message",
    }
    assert set(HttpQueueOptions.__annotations__) == {
        "session_callback",
        "swept_error_message",
        "max_retries",
        "retry_delay",
        "retry_backoff",
        "retry_jitter",
    }
    pg_init_params = set(inspect.signature(PostgresQueue.__init__).parameters)
    assert {
        "pool",
        "url",
        "name",
        "versions_table",
        "jobs_table",
        "stats_table",
        "min_size",
        "max_size",
        "saq_lock_keyspace",
        "priorities",
        "swept_error_message",
        "manage_pool_lifecycle",
    } <= pg_init_params
    assert callable(vars(saq_web_common)["job_dict"])
    assert callable(saq_instrumentation.InstrumentedQueue)
    assert callable(saq_instrumentation.inject_trace_context)
    assert saq_typing.Context is not Context
    assert set(Context.__annotations__) == {"worker", "job", "queue", "exception"}
    assert set(TimersDict.__annotations__) == {"schedule", "worker_info", "sweep", "abort"}
    assert issubclass(PartialTimersDict, dict)
    assert set(saq_instrumentation.__all__) == {
        "InstrumentedQueue",
        "create_process_span",
        "end_process_span",
        "extract_trace_context",
        "get_tracer",
        "inject_trace_context",
    }
    assert all(
        callable(hook)
        for hook in (
            startup_logger,
            shutdown_logger,
            before_process_logger,
            after_process_logger,
            timing_before_process,
            timing_after_process,
        )
    )


@pytest.mark.parametrize(
    "hook_field,hook_path,expected_fn",
    [
        ("startup", "litestar_saq.hooks.startup_logger", startup_logger),
        ("shutdown", "litestar_saq.hooks.shutdown_logger", shutdown_logger),
        ("before_process", "litestar_saq.hooks.before_process_logger", before_process_logger),
        ("after_process", "litestar_saq.hooks.after_process_logger", after_process_logger),
    ],
)
def test_queue_config_accepts_bare_string_lifecycle_hooks(
    hook_field: str,
    hook_path: str,
    expected_fn: object,
) -> None:
    """Verify bare dotted-path strings are resolved as single hooks instead of iterated."""
    queue_config = QueueConfig(dsn="redis://localhost", **cast("dict[str, Any]", {hook_field: hook_path}))
    assert getattr(queue_config, hook_field) == [expected_fn]


@pytest.mark.parametrize("dsn", ["postgresql://localhost/db", "postgres://localhost/db"])
def test_queue_config_postgres_dsn_schemes_and_pool_defaults(dsn: str) -> None:
    """Verify postgresql:// and postgres:// DSNs work without mutating caller broker_options."""
    caller_options = PostgresQueueOptions(
        jobs_table="custom_jobs",
        stats_table="custom_stats",
        versions_table="custom_versions",
    )
    pg_config = QueueConfig(dsn=dsn, broker_options=caller_options)
    pg_broker = pg_config.get_broker()
    pg_queue = SAQConfig(queue_configs=[pg_config]).get_queues().get("default")
    assert pg_config.broker_type == "postgres"
    assert pg_config.queue_class is PostgresQueue
    assert isinstance(pg_queue, PostgresQueue)
    assert pg_broker.kwargs.get("autocommit") is True
    assert "manage_pool_lifecycle" not in caller_options
    resolved_options: dict[str, Any] = cast("Any", pg_config)._broker_options
    assert resolved_options.get("manage_pool_lifecycle") is True
    assert resolved_options.get("jobs_table") == "custom_jobs"


def test_queue_config_broker_instance_does_not_default_manage_pool_lifecycle() -> None:
    """Verify caller-supplied AsyncConnectionPool does not default manage_pool_lifecycle=True."""
    pool = AsyncConnectionPool("postgresql://localhost/db", open=False)
    pg_config = QueueConfig(broker_instance=pool)
    assert pg_config.broker_type == "postgres"
    assert pg_config.queue_class is PostgresQueue
    resolved_options: dict[str, Any] = cast("Any", pg_config)._broker_options
    assert "manage_pool_lifecycle" not in resolved_options
    pg_config.get_broker()
    pool_kwargs: Any = cast("Any", pool).kwargs
    assert isinstance(pool_kwargs, dict)
    assert pool_kwargs["autocommit"] is True


def test_queue_config_validation_and_task_alias_preservation() -> None:
    """Verify connection validation, SQLAlchemy DSN rejection, tuple aliases, timers, and burst."""
    with pytest.raises(ImproperlyConfiguredException, match="either `dsn` or `broker_instance`"):
        QueueConfig()
    with pytest.raises(ImproperlyConfiguredException, match="both `dsn` and `broker_instance`"):
        QueueConfig(dsn="redis://localhost", broker_instance=object())

    invalid_pg_config = QueueConfig(dsn="postgresql+psycopg://localhost/db")
    with pytest.raises(ImproperlyConfiguredException, match="Invalid broker type"):
        invalid_pg_config.get_broker()

    queue_config = QueueConfig(
        dsn="redis://localhost",
        startup=["litestar_saq.hooks.startup_logger"],
        shutdown=shutdown_logger,
        before_process=["litestar_saq.hooks.before_process_logger"],
        after_process=["litestar_saq.hooks.after_process_logger"],
    )
    assert queue_config.name == "default"
    assert queue_config.concurrency == 10
    assert queue_config.separate_process is True
    assert queue_config.multiprocessing_mode == "multiprocessing"
    assert queue_config.enable_heartbeat_manager is True
    assert queue_config.heartbeat_flush_interval == 30.0
    assert queue_config.broker_options == {}
    assert queue_config.broker_instance_options == {}
    assert queue_config.startup == [startup_logger]
    assert queue_config.shutdown == [shutdown_logger]
    assert queue_config.before_process == [before_process_logger]
    assert queue_config.after_process == [after_process_logger]

    cron_job = CronJob(
        function="litestar_saq.hooks.startup_logger",
        cron="*/15 * * * *",
        timeout=120,
    )
    assert cron_job.function is startup_logger
    assert cron_job.meta == {}

    job_fields = {f.name: f.default for f in dataclasses.fields(Job)}
    assert job_fields["timeout"] == 10
    assert job_fields["heartbeat"] == 0
    assert job_fields["retries"] == 1
    assert job_fields["ttl"] == 600
    assert job_fields["retry_delay"] == 0.0
    assert job_fields["retry_backoff"] is False
    assert job_fields["scheduled"] == 0
    assert job_fields["priority"] == 0
    assert job_fields["group_key"] is None

    def _noop_guard(_connection: object, _handler: object) -> None:
        return None

    tuple_queue_config = QueueConfig(
        dsn="postgresql://localhost/db",
        tasks=[
            ("custom_name", _top_level_saq_task),
            ("dotted_alias", "litestar_saq.hooks.startup_logger"),
        ],
        timers=PartialTimersDict(schedule=1, worker_info=10, sweep=30, abort=1),
        burst=True,
        dequeue_timeout=1.0,
        max_burst_jobs=5,
        enable_heartbeat_manager=False,
        heartbeat_flush_interval=15.0,
    )
    assert tuple_queue_config.tasks == [
        ("custom_name", _top_level_saq_task),
        ("dotted_alias", startup_logger),
    ]
    assert tuple_queue_config.timers == {"schedule": 1, "worker_info": 10, "sweep": 30, "abort": 1}
    assert tuple_queue_config.burst is True
    assert tuple_queue_config.max_burst_jobs == 5
    assert tuple_queue_config.enable_heartbeat_manager is False
    assert tuple_queue_config.heartbeat_flush_interval == 15.0

    guarded_saq = SAQConfig(queue_configs=[tuple_queue_config], web_enabled=True, web_guards=[_noop_guard])
    guards_list: list[object] | None = cast("Any", guarded_saq).web_guards
    assert guards_list is not None
    assert len(guards_list) == 1
    guarded_worker = SAQPlugin(config=guarded_saq).get_workers()["default"]
    assert "custom_name" in guarded_worker.functions
    assert "dotted_alias" in guarded_worker.functions
    assert guarded_worker.timers["sweep"] == 30
    assert guarded_worker.burst is True
    assert guarded_worker.max_burst_jobs == 5
    assert vars(guarded_worker)["_enable_heartbeat_manager"] is False
    assert vars(guarded_worker)["_heartbeat_flush_interval"] == 15.0

    direct_saq_worker = SaqWorker(
        queue=guarded_saq.get_queues().get("default"),
        functions=[("custom_name", _top_level_saq_task)],
    )
    assert "custom_name" in direct_saq_worker.functions

    with pytest.raises(ValueError, match="dequeue_timeout must be a positive value"):
        SAQPlugin(
            config=SAQConfig(
                queue_configs=[QueueConfig(dsn="postgresql://localhost/db", burst=True, dequeue_timeout=0)]
            )
        ).get_workers()


def test_saq_config_plugin_otel_and_custom_web_dependency_key() -> None:
    """Verify SAQConfig defaults, signature namespace, OTEL plugins param, and scoped web DI."""
    queue_config = QueueConfig(dsn="postgresql://localhost/db", metadata={"region": "us-east-1"})
    saq_config = SAQConfig(queue_configs=[queue_config])
    assert saq_config.queues_dependency_key == "task_queues"
    assert saq_config.worker_processes == 1
    assert saq_config.web_enabled is False
    assert cast("Any", saq_config).web_guards is None
    assert saq_config.web_path == "/saq"
    assert saq_config.web_include_in_schema is False
    assert saq_config.use_server_lifespan is False
    assert saq_config.enable_otel is None
    assert saq_config.otel_tracer_name == "litestar_saq"
    assert saq_config.should_enable_otel() is False

    otel_params = inspect.signature(SAQConfig.should_enable_otel).parameters
    assert "plugins" in otel_params
    assert otel_params["plugins"].kind is inspect.Parameter.KEYWORD_ONLY
    assert otel_params["plugins"].default is None

    namespace = saq_config.signature_namespace
    assert set(namespace) == {
        "Queue",
        "Worker",
        "QueueInfo",
        "WorkerInfo",
        "Job",
        "TaskQueues",
        "NamedDependency",
    }
    assert namespace["TaskQueues"] is TaskQueues
    assert namespace["Job"] is Job
    assert namespace["Worker"] is Worker
    assert namespace["NamedDependency"] is NamedDependency

    custom_key_plugin = SAQPlugin(
        config=SAQConfig(
            queue_configs=[QueueConfig(dsn="postgresql://localhost/db")],
            queues_dependency_key="custom_queues",
            web_enabled=True,
        )
    )

    app_config = AppConfig()
    custom_key_plugin.on_app_init(app_config)
    assert "custom_queues" in app_config.dependencies
    assert "task_queues" not in app_config.dependencies
    assert any(
        isinstance(handler, Router) and "task_queues" in handler.dependencies for handler in app_config.route_handlers
    )

    @get("/app-check")
    async def app_check(task_queues: NamedDependency[str]) -> dict[str, str]:
        return {"value": task_queues}

    app_provider = Provide(lambda: "app-value", sync_to_thread=False)
    app = Litestar(
        route_handlers=[app_check],
        dependencies={"task_queues": app_provider},
        plugins=[custom_key_plugin],
    )
    assert "custom_queues" in app.dependencies
    assert app.dependencies["task_queues"] is app_provider

    default_worker = SAQPlugin(config=saq_config).get_workers()["default"]
    assert vars(default_worker)["_enable_otel"] is False
    assert default_worker.get_structlog_context() == {
        "worker_id": default_worker.id,
        "queue_name": "default",
        "concurrency": 10,
        "separate_process": True,
        "worker_meta_region": "us-east-1",
    }

    if OPENTELEMETRY_INSTALLED:
        enabled_otel_plugin = SAQPlugin(
            config=SAQConfig(
                queue_configs=[QueueConfig(dsn="postgresql://localhost/db")],
                enable_otel=True,
                otel_tracer_name="custom_tracer",
            )
        )
        assert vars(enabled_otel_plugin.get_workers()["default"])["_enable_otel"] is True
    else:
        with pytest.raises(ImproperlyConfiguredException, match="enable_otel=True"):
            SAQConfig(enable_otel=True).should_enable_otel()


def test_spawn_heartbeat_cli_controller_and_decorators() -> None:
    """Verify spawn checks, HeartbeatManager async API, CLI options, controller, and decorators."""
    queue_config = QueueConfig(dsn="redis://localhost")
    saq_config = SAQConfig(queue_configs=[queue_config])
    queue_config.broker_instance = object()
    spawn_copy = saq_cli.prepare_config_for_spawn(saq_config)
    spawn_queue_config = next(iter(spawn_copy.queue_configs))
    assert spawn_queue_config.broker_instance is None
    assert queue_config.broker_instance is not None

    custom_broker_qc = QueueConfig(name="custom", broker_instance=object())
    with pytest.raises(ImproperlyConfiguredException, match="Invalid broker type"):
        _ = custom_broker_qc.broker_type

    broker_only_config = SAQConfig(queue_configs=[custom_broker_qc])
    with pytest.raises(ImproperConfigurationError, match="Multi-process worker spawning requires a `dsn`"):
        saq_cli.prepare_config_for_spawn(broker_only_config)

    hb_init_params = inspect.signature(HeartbeatManager.__init__).parameters
    assert hb_init_params["flush_interval"].default == 30.0
    assert hb_init_params["loop"].default is None
    assert inspect.iscoroutinefunction(HeartbeatManager.astop)
    assert inspect.iscoroutinefunction(Worker.astop_heartbeat_manager)

    worker_init_fn = vars(Worker)["__init__"]
    worker_init_params = inspect.signature(worker_init_fn).parameters
    assert worker_init_params["enable_heartbeat_manager"].default is True
    assert worker_init_params["heartbeat_flush_interval"].default == 30.0
    assert worker_init_params["enable_otel"].default is False
    assert worker_init_params["shutdown_grace_period_s"].default is None
    assert worker_init_params["cancellation_hard_deadline_s"].default is None
    assert worker_init_params["poll_interval"].default is None

    task_queues = TaskQueues(queues={})
    with pytest.raises(ImproperlyConfiguredException, match="Could not find the specified queue"):
        task_queues.get("nonexistent")

    cli_app = saq_cli.build_cli_app()
    assert cli_app.name == "workers"
    assert set(cli_app.commands.keys()) == {"run", "status"}
    run_opts = {opt for param in cli_app.commands["run"].params for opt in param.opts}
    assert {"--workers", "--queues", "-v", "--verbose", "-d", "--debug"} <= run_opts
    assert "--process" not in run_opts

    class _InlineWorkerStub:
        separate_process = False

    saq_cli.run_saq_worker(cast("Worker", _InlineWorkerStub()), logging_config=None)

    build_controller_fn = vars(saq_controllers)["build_controller"]
    controller_cls: Any = build_controller_fn(url_base="/saq", include_in_schema_=False)
    assert controller_cls.tags == ["SAQ"]
    assert controller_cls.include_in_schema is False
    queue_detail_handler = controller_cls.queue_detail
    queue_detail_fn = getattr(queue_detail_handler, "fn", queue_detail_handler)
    queue_detail_params = inspect.signature(queue_detail_fn).parameters
    assert queue_detail_params["offset"].default == 0
    assert queue_detail_params["limit"].default == 10

    assert callable(monitored_job)
    assert saq_decorators.MIN_HEARTBEAT_INTERVAL == 1.0
    assert saq_decorators.DEFAULT_HEARTBEAT_INTERVAL == 5.0
    calculate_interval_fn = vars(saq_decorators)["_calculate_interval"]
    assert calculate_interval_fn(Job(function="task", heartbeat=120), None) == 60.0
    assert calculate_interval_fn(Job(function="task", heartbeat=0), None) == 5.0
    assert calculate_interval_fn(Job(function="task", heartbeat=1), None) == 1.0
    assert calculate_interval_fn(Job(function="task", heartbeat=120), 15.0) == 15.0
    with pytest.raises(ValueError, match="Heartbeat interval must be positive"):
        monitored_job(interval=0)
    with pytest.raises(ValueError, match="Heartbeat interval must be positive"):
        monitored_job(interval=-1.0)

    assert {Status.NEW, Status.QUEUED, Status.ACTIVE} == set(ACTIVE_STATUSES)
    assert {Status.COMPLETE, Status.FAILED, Status.ABORTED} == set(TERMINAL_STATUSES)
    assert {Status.FAILED, Status.ABORTED} == set(UNSUCCESSFUL_TERMINAL_STATUSES)


@pytest.mark.parametrize(
    "handler_name",
    ["queue_list", "queue_detail", "job_detail", "job_retry", "job_abort", "health", "index"],
)
def test_saq_controller_exposes_expected_handlers(handler_name: str) -> None:
    """Verify build_controller exposes every dashboard and API endpoint handler."""
    build_controller_fn = vars(saq_controllers)["build_controller"]
    controller_cls = build_controller_fn(url_base="/saq", include_in_schema_=False)
    assert hasattr(controller_cls, handler_name)


def test_instrumented_queue_does_not_mutate_caller_meta() -> None:
    """Verify InstrumentedQueue shallow-copies caller meta before injecting trace context."""
    captured: dict[str, Any] = {}

    class _QueueStub:
        name = "default"

        async def enqueue(self, job_or_func: str, **kwargs: Any) -> None:
            captured["job_or_func"] = job_or_func
            captured["kwargs"] = kwargs

    caller_meta: dict[str, Any] = {"tenant": "acme"}
    tracer = saq_instrumentation.get_tracer("test_saq")
    instrumented = saq_instrumentation.InstrumentedQueue(cast("Any", _QueueStub()), tracer)
    asyncio.run(instrumented.enqueue("send_email", meta=caller_meta))

    assert caller_meta == {"tenant": "acme"}
    assert captured["job_or_func"] == "send_email"
    assert captured["kwargs"]["meta"]["tenant"] == "acme"
    if OPENTELEMETRY_INSTALLED:
        assert "_otel_context" in captured["kwargs"]["meta"]
