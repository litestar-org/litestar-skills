"""Upstream contract verification for litestar-saq."""

import asyncio
import dataclasses
import inspect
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
from saq.worker import Worker as SaqWorker


async def _top_level_saq_task(ctx: Context) -> None:
    """No-op top-level task used for alias registration checks."""
    _ = ctx


def test_exports_slots_options_and_types() -> None:
    """Verify public exports, plugin bases, slots, option schemas, and Context separation."""
    assert set(litestar_saq.__all__) == {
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
    assert set(saq_instrumentation.__all__) == {
        "InstrumentedQueue",
        "create_process_span",
        "end_process_span",
        "extract_trace_context",
        "get_tracer",
        "inject_trace_context",
    }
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
    assert set(RedisQueueOptions.__annotations__) == {"max_concurrent_ops", "swept_error_message"}
    assert set(HttpQueueOptions.__annotations__) == {
        "session_callback",
        "swept_error_message",
        "max_retries",
        "retry_delay",
        "retry_backoff",
        "retry_jitter",
    }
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
    } <= set(inspect.signature(PostgresQueue.__init__).parameters)
    assert saq_typing.Context is not Context
    assert set(Context.__annotations__) == {"worker", "job", "queue", "exception"}
    assert set(TimersDict.__annotations__) == {"schedule", "worker_info", "sweep", "abort"}
    assert issubclass(PartialTimersDict, dict)


@pytest.mark.parametrize(
    ("hook_field", "hook_path", "expected_fn"),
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
    """Verify bare dotted-path strings resolve as single hooks instead of being iterated."""
    queue_config = QueueConfig(dsn="redis://localhost", **cast("dict[str, Any]", {hook_field: hook_path}))
    assert getattr(queue_config, hook_field) == [expected_fn]


@pytest.mark.parametrize("dsn", ["postgresql://localhost/db", "postgres://localhost/db"])
def test_postgres_dsn_schemes_and_pool_defaults(dsn: str) -> None:
    """Verify postgresql:// and postgres:// DSNs without mutating caller broker_options."""
    caller_options = PostgresQueueOptions(
        jobs_table="custom_jobs",
        stats_table="custom_stats",
        versions_table="custom_versions",
    )
    pg_config = QueueConfig(dsn=dsn, broker_options=caller_options)
    pg_broker = pg_config.get_broker()
    assert pg_config.broker_type == "postgres"
    assert pg_config.queue_class is PostgresQueue
    assert isinstance(SAQConfig(queue_configs=[pg_config]).get_queues().get("default"), PostgresQueue)
    assert pg_broker.kwargs.get("autocommit") is True
    assert "manage_pool_lifecycle" not in caller_options
    resolved: dict[str, Any] = cast("Any", pg_config)._broker_options
    assert resolved.get("manage_pool_lifecycle") is True
    assert resolved.get("jobs_table") == "custom_jobs"


def test_broker_instance_does_not_default_manage_pool_lifecycle() -> None:
    """Verify caller-supplied AsyncConnectionPool keeps manage_pool_lifecycle unset and enables autocommit."""
    pool = AsyncConnectionPool("postgresql://localhost/db", open=False)
    pool_cfg = QueueConfig(broker_instance=pool)
    assert pool_cfg.broker_type == "postgres"
    assert pool_cfg.queue_class is PostgresQueue
    assert "manage_pool_lifecycle" not in cast("Any", pool_cfg)._broker_options
    pool_cfg.get_broker()
    pool_kwargs: Any = cast("Any", pool).kwargs
    assert pool_kwargs["autocommit"] is True


def test_queue_config_validation_defaults_and_job_fields() -> None:
    """Verify fail-closed connection validation, invalid broker errors, QueueConfig defaults, and Job defaults."""
    with pytest.raises(ImproperlyConfiguredException, match="either `dsn` or `broker_instance`"):
        QueueConfig()
    with pytest.raises(ImproperlyConfiguredException, match="both `dsn` and `broker_instance`"):
        QueueConfig(dsn="redis://localhost", broker_instance=object())
    with pytest.raises(ImproperlyConfiguredException, match="Invalid broker type"):
        QueueConfig(dsn="postgresql+psycopg://localhost/db").get_broker()
    with pytest.raises(ImproperlyConfiguredException, match="Invalid broker type"):
        _ = QueueConfig(name="custom", broker_instance=object()).broker_type

    queue_config = QueueConfig(
        dsn="redis://localhost",
        startup=["litestar_saq.hooks.startup_logger"],
        shutdown=shutdown_logger,
        before_process=["litestar_saq.hooks.before_process_logger"],
        after_process=["litestar_saq.hooks.after_process_logger"],
    )
    assert (queue_config.name, queue_config.concurrency, queue_config.separate_process) == ("default", 10, True)
    assert queue_config.multiprocessing_mode == "multiprocessing"
    assert (queue_config.enable_heartbeat_manager, queue_config.heartbeat_flush_interval) == (True, 30.0)
    assert (queue_config.broker_options, queue_config.broker_instance_options) == ({}, {})
    assert (
        queue_config.startup,
        queue_config.shutdown,
        queue_config.before_process,
        queue_config.after_process,
    ) == ([startup_logger], [shutdown_logger], [before_process_logger], [after_process_logger])

    cron_job = CronJob(function="litestar_saq.hooks.startup_logger", cron="*/15 * * * *", timeout=120)
    assert cron_job.function is startup_logger
    assert cron_job.meta == {}

    job_fields = {f.name: f.default for f in dataclasses.fields(Job)}
    assert (
        job_fields["timeout"],
        job_fields["heartbeat"],
        job_fields["retries"],
        job_fields["ttl"],
        job_fields["retry_delay"],
        job_fields["retry_backoff"],
        job_fields["scheduled"],
        job_fields["priority"],
        job_fields["group_key"],
    ) == (10, 0, 1, 600, 0.0, False, 0, 0, None)


def test_task_aliases_timers_burst_and_guards() -> None:
    """Verify tuple task aliases, timers, burst configuration, guards, and dequeue_timeout validation."""

    def _noop_guard(_connection: object, _handler: object) -> None:
        return None

    queue_config = QueueConfig(
        dsn="postgresql://localhost/db",
        tasks=[("custom_name", _top_level_saq_task), ("dotted_alias", "litestar_saq.hooks.startup_logger")],
        timers=PartialTimersDict(schedule=1, worker_info=10, sweep=30, abort=1),
        burst=True,
        dequeue_timeout=1.0,
        max_burst_jobs=5,
        enable_heartbeat_manager=False,
        heartbeat_flush_interval=15.0,
    )
    assert queue_config.tasks == [("custom_name", _top_level_saq_task), ("dotted_alias", startup_logger)]
    assert queue_config.timers == {"schedule": 1, "worker_info": 10, "sweep": 30, "abort": 1}

    guarded_saq = SAQConfig(queue_configs=[queue_config], web_enabled=True, web_guards=[_noop_guard])
    guards_list: list[object] | None = cast("Any", guarded_saq).web_guards
    assert guards_list is not None
    assert len(guards_list) == 1

    worker = SAQPlugin(config=guarded_saq).get_workers()["default"]
    assert {"custom_name", "dotted_alias"} <= set(worker.functions)
    assert (worker.timers["sweep"], worker.burst, worker.max_burst_jobs) == (30, True, 5)
    assert vars(worker)["_enable_heartbeat_manager"] is False
    assert vars(worker)["_heartbeat_flush_interval"] == 15.0

    direct_worker = SaqWorker(
        queue=guarded_saq.get_queues().get("default"),
        functions=[("custom_name", _top_level_saq_task)],
    )
    assert "custom_name" in direct_worker.functions

    with pytest.raises(ValueError, match="dequeue_timeout must be a positive value"):
        SAQPlugin(
            config=SAQConfig(
                queue_configs=[QueueConfig(dsn="postgresql://localhost/db", burst=True, dequeue_timeout=0)]
            )
        ).get_workers()


def test_saq_config_otel_namespace_and_scoped_web_di() -> None:
    """Verify SAQConfig defaults, signature namespace, OTEL auto-detection, and scoped web DI."""
    saq_config = SAQConfig(
        queue_configs=[QueueConfig(dsn="postgresql://localhost/db", metadata={"region": "us-east-1"})]
    )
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

    otel_param = inspect.signature(SAQConfig.should_enable_otel).parameters["plugins"]
    assert otel_param.kind is inspect.Parameter.KEYWORD_ONLY
    assert otel_param.default is None

    namespace = saq_config.signature_namespace
    assert set(namespace) == {"Queue", "Worker", "QueueInfo", "WorkerInfo", "Job", "TaskQueues", "NamedDependency"}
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
        enabled_otel = SAQPlugin(
            config=SAQConfig(
                queue_configs=[QueueConfig(dsn="postgresql://localhost/db")],
                enable_otel=True,
                otel_tracer_name="custom_tracer",
            )
        )
        assert vars(enabled_otel.get_workers()["default"])["_enable_otel"] is True
    else:
        with pytest.raises(ImproperlyConfiguredException, match="enable_otel=True"):
            SAQConfig(enable_otel=True).should_enable_otel()


def test_spawn_heartbeat_cli_and_statuses() -> None:
    """Verify spawn checks, HeartbeatManager/Worker defaults, CLI flags, inline guard, and statuses."""
    queue_config = QueueConfig(dsn="redis://localhost")
    saq_config = SAQConfig(queue_configs=[queue_config])
    queue_config.broker_instance = object()
    spawn_copy = saq_cli.prepare_config_for_spawn(saq_config)
    assert next(iter(spawn_copy.queue_configs)).broker_instance is None
    assert queue_config.broker_instance is not None

    with pytest.raises(ImproperlyConfiguredException, match="Could not find the specified queue"):
        TaskQueues(queues={}).get("nonexistent")
    with pytest.raises(ImproperConfigurationError, match="Multi-process worker spawning requires a `dsn`"):
        saq_cli.prepare_config_for_spawn(
            SAQConfig(queue_configs=[QueueConfig(name="custom", broker_instance=object())])
        )

    hb_params = inspect.signature(HeartbeatManager.__init__).parameters
    assert (hb_params["flush_interval"].default, hb_params["loop"].default) == (30.0, None)
    assert inspect.iscoroutinefunction(HeartbeatManager.astop)
    assert inspect.iscoroutinefunction(Worker.astop_heartbeat_manager)

    worker_params = inspect.signature(vars(Worker)["__init__"]).parameters
    assert (
        worker_params["enable_heartbeat_manager"].default,
        worker_params["heartbeat_flush_interval"].default,
        worker_params["enable_otel"].default,
        worker_params["shutdown_grace_period_s"].default,
        worker_params["cancellation_hard_deadline_s"].default,
        worker_params["poll_interval"].default,
    ) == (True, 30.0, False, None, None, None)

    cli_app = saq_cli.build_cli_app()
    assert cli_app.name == "workers"
    assert set(cli_app.commands.keys()) == {"run", "status"}
    run_opts = {opt for param in cli_app.commands["run"].params for opt in param.opts}
    assert {"--workers", "--queues", "-v", "--verbose", "-d", "--debug"} <= run_opts
    assert "--process" not in run_opts

    class _InlineWorkerStub:
        separate_process = False

    saq_cli.run_saq_worker(cast("Worker", _InlineWorkerStub()), logging_config=None)

    assert saq_decorators.MIN_HEARTBEAT_INTERVAL == 1.0
    assert saq_decorators.DEFAULT_HEARTBEAT_INTERVAL == 5.0
    assert {Status.NEW, Status.QUEUED, Status.ACTIVE} == set(ACTIVE_STATUSES)
    assert {Status.COMPLETE, Status.FAILED, Status.ABORTED} == set(TERMINAL_STATUSES)
    assert {Status.FAILED, Status.ABORTED} == set(UNSUCCESSFUL_TERMINAL_STATUSES)


@pytest.mark.parametrize(
    ("heartbeat", "override", "expected"),
    [
        (120, None, 60.0),
        (0, None, 5.0),
        (1, None, 1.0),
        (120, 15.0, 15.0),
    ],
)
def test_monitored_job_interval_calculation(heartbeat: int, override: float | None, expected: float) -> None:
    """Verify monitored_job interval calculation and positive validation."""
    calculate_interval = vars(saq_decorators)["_calculate_interval"]
    assert calculate_interval(Job(function="task", heartbeat=heartbeat), override) == expected


@pytest.mark.parametrize("bad_interval", [0, -1.0])
def test_monitored_job_rejects_non_positive_interval(bad_interval: float) -> None:
    """Verify monitored_job rejects zero and negative intervals."""
    with pytest.raises(ValueError, match="Heartbeat interval must be positive"):
        monitored_job(interval=bad_interval)


@pytest.mark.parametrize(
    "handler_name",
    ["queue_list", "queue_detail", "job_detail", "job_retry", "job_abort", "health", "index"],
)
def test_saq_controller_metadata_and_handlers(handler_name: str) -> None:
    """Verify build_controller metadata, pagination defaults, and exposed handlers."""
    controller_cls: Any = vars(saq_controllers)["build_controller"](url_base="/saq", include_in_schema_=False)
    assert controller_cls.tags == ["SAQ"]
    assert controller_cls.include_in_schema is False
    queue_detail_fn = getattr(controller_cls.queue_detail, "fn", controller_cls.queue_detail)
    params = inspect.signature(queue_detail_fn).parameters
    assert (params["offset"].default, params["limit"].default) == (0, 10)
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
    instrumented = saq_instrumentation.InstrumentedQueue(
        cast("Any", _QueueStub()),
        saq_instrumentation.get_tracer("test_saq"),
    )
    asyncio.run(instrumented.enqueue("send_email", meta=caller_meta))
    assert caller_meta == {"tenant": "acme"}
    assert captured["job_or_func"] == "send_email"
    assert captured["kwargs"]["meta"]["tenant"] == "acme"
    if OPENTELEMETRY_INSTALLED:
        assert "_otel_context" in captured["kwargs"]["meta"]
