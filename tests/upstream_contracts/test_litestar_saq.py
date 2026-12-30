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
    timing_after_process,
    timing_before_process,
)
from litestar_saq import cli as saq_cli
from litestar_saq import controllers as saq_controllers
from litestar_saq import decorators as saq_decorators
from litestar_saq import instrumentation as saq_instrumentation
from litestar_saq import typing as saq_typing
from litestar_saq.exceptions import ImproperConfigurationError
from psycopg_pool import AsyncConnectionPool
from saq.job import ACTIVE_STATUSES, TERMINAL_STATUSES, UNSUCCESSFUL_TERMINAL_STATUSES, Status
from saq.queue.postgres import PostgresQueue
from saq.types import Context, PartialTimersDict


async def _top_level_saq_task(ctx: Context) -> None:
    """No-op top-level task used for alias registration checks."""
    _ = ctx


def test_exports_options_and_types() -> None:
    """Verify public exports, plugin inheritance, option schemas, and Context separation."""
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
    assert issubclass(SAQPlugin, InitPlugin)
    assert issubclass(SAQPlugin, CLIPlugin)
    assert set(PostgresQueueOptions.__annotations__) >= {
        "jobs_table",
        "stats_table",
        "versions_table",
        "manage_pool_lifecycle",
    }
    assert set(RedisQueueOptions.__annotations__) == {"max_concurrent_ops", "swept_error_message"}
    assert set(HttpQueueOptions.__annotations__) >= {"session_callback", "max_retries", "retry_delay", "retry_backoff"}
    assert saq_typing.Context is not Context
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
    assert isinstance(SAQConfig(queue_configs=[pg_config]).get_queues().get("default"), PostgresQueue)
    assert pg_broker.kwargs.get("autocommit") is True
    assert "manage_pool_lifecycle" not in caller_options
    resolved: dict[str, Any] = cast("Any", pg_config)._broker_options
    assert resolved.get("manage_pool_lifecycle") is True
    assert resolved.get("jobs_table") == "custom_jobs"

    pool = AsyncConnectionPool("postgresql://localhost/db", open=False)
    pool_cfg = QueueConfig(broker_instance=pool)
    assert "manage_pool_lifecycle" not in cast("Any", pool_cfg)._broker_options
    pool_cfg.get_broker()
    assert cast("Any", pool).kwargs["autocommit"] is True


def test_validation_aliases_timers_and_burst() -> None:
    """Verify connection validation, SQLAlchemy URL rejection, task aliases, timers, and burst."""
    with pytest.raises(ImproperlyConfiguredException, match="either `dsn` or `broker_instance`"):
        QueueConfig()
    with pytest.raises(ImproperlyConfiguredException, match="both `dsn` and `broker_instance`"):
        QueueConfig(dsn="redis://localhost", broker_instance=object())
    with pytest.raises(ImproperlyConfiguredException, match="Invalid broker type"):
        QueueConfig(dsn="postgresql+psycopg://localhost/db").get_broker()

    job_fields = {f.name: f.default for f in dataclasses.fields(Job)}
    assert (job_fields["timeout"], job_fields["retries"], job_fields["ttl"], job_fields["heartbeat"]) == (
        10,
        1,
        600,
        0,
    )

    queue_config = QueueConfig(
        dsn="postgresql://localhost/db",
        tasks=[("custom_name", _top_level_saq_task), ("dotted_alias", "litestar_saq.hooks.startup_logger")],
        scheduled_tasks=[CronJob(function="litestar_saq.hooks.startup_logger", cron="*/15 * * * *", timeout=120)],
        timers=PartialTimersDict(schedule=1, worker_info=10, sweep=30, abort=1),
        burst=True,
        dequeue_timeout=1.0,
        max_burst_jobs=5,
        enable_heartbeat_manager=False,
        heartbeat_flush_interval=15.0,
    )
    worker = SAQPlugin(config=SAQConfig(queue_configs=[queue_config], web_enabled=True)).get_workers()["default"]
    assert {"custom_name", "dotted_alias"} <= set(worker.functions)
    assert (worker.timers["sweep"], worker.burst, worker.max_burst_jobs) == (30, True, 5)

    with pytest.raises(ValueError, match="dequeue_timeout must be a positive value"):
        SAQPlugin(
            config=SAQConfig(
                queue_configs=[QueueConfig(dsn="postgresql://localhost/db", burst=True, dequeue_timeout=0)]
            )
        ).get_workers()


def test_saq_config_otel_and_scoped_web_dependency_key() -> None:
    """Verify enable_otel=None auto-detection signature and scoped custom queues_dependency_key."""
    saq_config = SAQConfig(
        queue_configs=[QueueConfig(dsn="postgresql://localhost/db", metadata={"region": "us-east-1"})]
    )
    assert saq_config.queues_dependency_key == "task_queues"
    assert saq_config.web_path == "/saq"
    assert saq_config.enable_otel is None
    assert saq_config.should_enable_otel() is False
    otel_param = inspect.signature(SAQConfig.should_enable_otel).parameters["plugins"]
    assert otel_param.kind is inspect.Parameter.KEYWORD_ONLY
    assert otel_param.default is None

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
    assert app.dependencies["task_queues"] is app_provider
    assert SAQPlugin(config=saq_config).get_workers()["default"].get_structlog_context()["worker_meta_region"] == (
        "us-east-1"
    )
    if not OPENTELEMETRY_INSTALLED:
        with pytest.raises(ImproperlyConfiguredException, match="enable_otel=True"):
            SAQConfig(enable_otel=True).should_enable_otel()


def test_spawn_heartbeat_cli_controller_and_instrumentation() -> None:
    """Verify spawn checks, heartbeat async API, CLI options, controller, and meta copy."""
    with pytest.raises(ImproperlyConfiguredException, match="Could not find the specified queue"):
        TaskQueues(queues={}).get("nonexistent")

    with pytest.raises(ImproperConfigurationError, match="Multi-process worker spawning requires a `dsn`"):
        saq_cli.prepare_config_for_spawn(
            SAQConfig(queue_configs=[QueueConfig(name="custom", broker_instance=object())])
        )

    assert inspect.iscoroutinefunction(HeartbeatManager.astop)
    assert inspect.iscoroutinefunction(Worker.astop_heartbeat_manager)
    assert saq_decorators.MIN_HEARTBEAT_INTERVAL == 1.0
    assert saq_decorators.DEFAULT_HEARTBEAT_INTERVAL == 5.0
    with pytest.raises(ValueError, match="Heartbeat interval must be positive"):
        monitored_job(interval=0)

    cli_app = saq_cli.build_cli_app()
    assert set(cli_app.commands.keys()) == {"run", "status"}
    run_opts = {opt for param in cli_app.commands["run"].params for opt in param.opts}
    assert {"--workers", "--queues"} <= run_opts
    assert "--process" not in run_opts

    controller_cls: Any = vars(saq_controllers)["build_controller"](url_base="/saq", include_in_schema_=False)
    for handler_name in ("queue_list", "queue_detail", "job_detail", "job_retry", "job_abort", "health", "index"):
        assert hasattr(controller_cls, handler_name)

    assert {Status.NEW, Status.QUEUED, Status.ACTIVE} == set(ACTIVE_STATUSES)
    assert {Status.COMPLETE, Status.FAILED, Status.ABORTED} == set(TERMINAL_STATUSES)
    assert {Status.FAILED, Status.ABORTED} == set(UNSUCCESSFUL_TERMINAL_STATUSES)

    captured: dict[str, Any] = {}

    class _QueueStub:
        name = "default"

        async def enqueue(self, job_or_func: str, **kwargs: Any) -> None:
            captured["kwargs"] = kwargs

    caller_meta: dict[str, Any] = {"tenant": "acme"}
    instrumented = saq_instrumentation.InstrumentedQueue(
        cast("Any", _QueueStub()),
        saq_instrumentation.get_tracer("test_saq"),
    )
    asyncio.run(instrumented.enqueue("send_email", meta=caller_meta))
    assert caller_meta == {"tenant": "acme"}
    assert captured["kwargs"]["meta"]["tenant"] == "acme"
