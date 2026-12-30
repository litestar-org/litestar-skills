# Observability & Tracing

- [Logging, Sampling & Redaction](#logging-sampling--redaction)
- [Correlation (`sqlspec.utils.correlation`)](#correlation-sqlspecutilscorrelation)
- [StatementObserver Broadcasts](#statementobserver-broadcasts)
- [OpenTelemetry & Prometheus](#opentelemetry--prometheus)
- [Cloud Log Formatters](#cloud-log-formatters)
- [SQLCommenter](#sqlcommenter)

## Logging, Sampling & Redaction

Structured logs emit `timestamp`, `level`, `logger`, `message`, `db.system`, `db.operation`, `db.statement`, `duration_ms`, and `rows_affected`:

```python
from sqlspec.observability import LoggingConfig, ObservabilityConfig, RedactionConfig, SamplingConfig

observability = ObservabilityConfig(
    logging=LoggingConfig(include_sql_hash=True, sql_truncation_length=2000, include_trace_context=True),
    redaction=RedactionConfig(mask_parameters=True),
    sampling=SamplingConfig(sample_rate=0.1, force_sample_on_error=True, deterministic=True),
)
```

`SamplingConfig` gates logs and observers only — OTel `TracerProvider` sampling governs spans.

## Correlation (`sqlspec.utils.correlation`)

In `sqlspec>=0.77.0`, `CorrelationExtractor` moved from `sqlspec.core` to `sqlspec.utils.correlation` (no re-export shim remains), and `@final` `CorrelationScope` replaced `@contextmanager` on `CorrelationContext.context()` / `correlation_context()`.

Header priority: configured `primary_header` -> `traceparent` -> `x-cloud-trace-context` -> `x-request-id`.

```python
from sqlspec.utils.correlation import CorrelationExtractor, CorrelationScope

extractor = CorrelationExtractor(primary_header="x-request-id")
correlation_id = extractor.extract(lambda h: request.headers.get(h))
with CorrelationScope(correlation_id):
    rows = await db.select("SELECT 1")
```

## StatementObserver Broadcasts

`ObservabilityConfig(statement_observers=(observer,))` invokes synchronous callbacks with `StatementEvent`. Never `await`, raise, or query on the same connection inside `__call__` — hand async work to `asyncio.get_running_loop().create_task(...)`:

```python
import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING
from msgspec.json import encode as to_json

if TYPE_CHECKING:
    from litestar.channels.backends.base import ChannelsBackend
    from sqlspec.observability import StatementEvent

logger = logging.getLogger(__name__)


class ChangeBroadcaster:
    def __init__(self, backend: "ChannelsBackend", table: str, channel_resolver: Callable[..., str]) -> None:
        self.backend = backend
        self.table = table
        self.channel_resolver = channel_resolver

    def __call__(self, event: "StatementEvent") -> None:
        sql_upper = event.sql.upper()
        if self.table.upper() not in sql_upper or ("INSERT" not in sql_upper and "UPDATE" not in sql_upper):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self._publish(event))

    async def _publish(self, event: "StatementEvent") -> None:
        try:
            await self.backend.publish(
                to_json({"sql": event.sql, "parameters": event.parameters}),
                channels=[self.channel_resolver(event.parameters)],
            )
        except (OSError, RuntimeError, ValueError, TypeError):
            logger.exception("SQL change broadcast failed")
```

## OpenTelemetry & Prometheus

```python
from sqlspec import SQLSpec
from sqlspec.extensions.otel import enable_tracing
from sqlspec.extensions.prometheus import enable_metrics

obs = enable_tracing(resource_attributes={"service.name": "orders-api"})
obs = enable_metrics(obs, label_names=("db_system", "operation"))
dbm = SQLSpec(observability_config=obs)
```

- **OTel (`sqlspec.extensions.otel`)**: emits `CLIENT` span named `sqlspec.query` with `db.system`, `db.operation`, `db.statement`, `sqlspec.driver`, `sqlspec.bind_key`, `sqlspec.storage_backend`, `sqlspec.correlation_id`. Pass `tracer_provider=` or lazy `tracer_provider_factory=` (falls back to global provider silently on error).
- **Prometheus (`sqlspec.extensions.prometheus`)**: emits `sqlspec_driver_query_total`, `sqlspec_driver_query_duration_seconds`, and `sqlspec_driver_query_rows`. Keep `label_names` bounded (`db_system`, `operation`, `driver`, `adapter`, `bind_key`) — never add `sql_hash` or user values.

## Cloud Log Formatters

```python
from sqlspec.observability import AWSLogFormatter, AzureLogFormatter, GCPLogFormatter, ObservabilityConfig

gcp = ObservabilityConfig(cloud_formatter=GCPLogFormatter(project_id="acme-prod"))
aws = ObservabilityConfig(cloud_formatter=AWSLogFormatter())
azure = ObservabilityConfig(cloud_formatter=AzureLogFormatter())
```

- `GCPLogFormatter`: `severity`, `logging.googleapis.com/trace`, `spanId`, `labels.correlation_id` (`project_id` defaults to `GOOGLE_CLOUD_PROJECT`).
- `AWSLogFormatter`: ISO 8601 UTC `timestamp`, `level` (`WARN`/`FATAL`), `requestId`, `xray_trace_id`, `xray_segment_id`.
- `AzureLogFormatter`: numeric `severityLevel` (`0`-`4`), `operation_Id`, `operation_ParentId`, `properties`.
- Custom formatters satisfy the structural `CloudLogFormatter` protocol (`format(level, message, *, correlation_id, trace_id, span_id, duration_ms, extra)`).

## SQLCommenter

```python
from sqlspec.core import StatementConfig
from sqlspec.core.sqlcommenter import SQLCommenterContext, create_sqlcommenter_statement_transformer

transformer = create_sqlcommenter_statement_transformer(
    attributes={"framework": "litestar", "db_driver": "asyncpg"},
    enable_traceparent=True,
    enable_context=True,
)
statement_config = StatementConfig(statement_transformers=(transformer,))

with SQLCommenterContext.scope({"route": "/orders/{id}", "controller": "OrderController"}):
    pass
```

Pitfalls: dynamic `traceparent` creates distinct statement texts in `pg_stat_statements` (use `compute_query_id=on` / aggregate by `queryid`); `RedactionConfig` redacts parameters, not SQL comments; static-only attributes pre-render once at creation time.
