# Logging, Structlog, OpenTelemetry, and Prometheus

Contents:

- [Standard / Picologging (`LoggingConfig`)](#standard--picologging-loggingconfig)
- [Structured Logging (`StructlogPlugin`)](#structured-logging-structlogplugin)
- [OpenTelemetry (`OpenTelemetryPlugin`)](#opentelemetry-opentelemetryplugin)
- [Prometheus (`PrometheusConfig` and `PrometheusController`)](#prometheus-prometheusconfig-and-prometheuscontroller)

## Standard / Picologging (`LoggingConfig`)

`LoggingConfig` (`litestar.logging`) uses non-blocking `queue_listener` handlers and selects `picologging` automatically when installed:

```python
from litestar import Litestar, Request, get
from litestar.datastructures import State
from litestar.exceptions import NotFoundException
from litestar.logging import LoggingConfig
from litestar.params import FromPath

logging_config = LoggingConfig(
    root={"level": "INFO", "handlers": ["queue_listener"]},
    formatters={"standard": {"format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s"}},
    log_exceptions="always",
    disable_stack_trace={404, NotFoundException, ValueError},
)


@get("/items/{item_id:int}")
async def get_item(item_id: FromPath[int], request: Request[object, object, State]) -> dict[str, str]:
    request.logger.info("Fetching item %d", item_id)
    return {"status": "ok"}


app = Litestar(route_handlers=[get_item], logging_config=logging_config)
```

Key options: `logging_module`, `configure_root_logger=True`, `log_exceptions="debug"|"always"|"never"`, `disable_stack_trace` (set of HTTP status `int`s or exception classes), `exception_logging_handler`. Avoid deprecated `traceback_line_limit` and `propagate`.

## Structured Logging (`StructlogPlugin`)

```python
from litestar import Litestar
from litestar.logging import LoggingConfig, StructLoggingConfig
from litestar.middleware.logging import LoggingMiddlewareConfig
from litestar.plugins.structlog import StructlogConfig, StructlogPlugin

plugin = StructlogPlugin(
    config=StructlogConfig(
        structlog_logging_config=StructLoggingConfig(
            log_exceptions="always",
            disable_stack_trace={404},
            pretty_print_tty=True,
            standard_lib_logging_config=LoggingConfig(root={"level": "INFO", "handlers": ["queue_listener"]}),
        ),
        middleware_logging_config=LoggingMiddlewareConfig(
            request_log_fields=("method", "path", "query"),
            response_log_fields=("status_code",),
        ),
        enable_middleware_logging=True,
    )
)
app = Litestar(route_handlers=[], plugins=[plugin])
```

## OpenTelemetry (`OpenTelemetryPlugin`)

Requires `litestar[opentelemetry]`. Import from `litestar.plugins.opentelemetry` (not deprecated `litestar.contrib.opentelemetry`):

```python
from litestar import Litestar
from litestar.plugins.opentelemetry import OpenTelemetryConfig, OpenTelemetryPlugin

otel_config = OpenTelemetryConfig(
    exclude=["/health", "/metrics"],
    exclude_opt_key="skip_otel",
    http_capture_headers_server_request=["x-request-id", "x-tenant-id"],
    http_capture_headers_server_response=["x-request-id"],
    http_capture_headers_sanitize_fields=["authorization", "cookie", "set-cookie"],
)
app = Litestar(route_handlers=[], plugins=[OpenTelemetryPlugin(config=otel_config)])
```

Pass custom `tracer_provider` / `meter_provider` when initializing the SDK in lifespan.

## Prometheus (`PrometheusConfig` and `PrometheusController`)

Requires `litestar[prometheus]`. Import from `litestar.plugins.prometheus` (there is **no** `PrometheusPlugin` class):

```python
from litestar import Litestar
from litestar.plugins.prometheus import PrometheusConfig, PrometheusController


class MetricsController(PrometheusController):
    path = "/metrics"
    openmetrics_format = True


prom_config = PrometheusConfig(
    app_name="billing-api",
    prefix="litestar",
    group_path=True,
    exclude=["/health", "/metrics"],
    exclude_unhandled_paths=True,
)
app = Litestar(route_handlers=[MetricsController], middleware=[prom_config.middleware])
```

Set `group_path=True` (group by route template) and `exclude_unhandled_paths=True` (drop 404 scanner paths) in production to prevent label cardinality explosions. Extra options: `labels`, `buckets`.
