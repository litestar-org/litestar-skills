# Granian Embedded Runtime, Supervisor, and Lifecycle

Detailed guide covering programmatic embedded Granian execution, parent supervisor lifecycle management, signal forwarding, native static provider discovery, and logging serialization.

## Embedded Programmatic Runtime

In addition to the `litestar run` CLI, Granian provides two programmatic entry points:

### 1. Multi-Process / Multi-Thread Supervisor (`granian.Granian`)

`granian.Granian` (alias for `granian.server.Server`, resolving to `MPServer` on GIL builds and `MTServer` on free-threaded builds) manages a full worker pool from a target import string and exposes lifecycle hooks (`on_startup`, `on_reload`, `on_shutdown`):

```python
from pathlib import Path
from granian import Granian
from granian.constants import HTTPModes, Interfaces, Loops, RuntimeModes
from granian.http import HTTP1Settings, HTTP2Settings


def start_server() -> None:
    """Run a programmatic Granian server pool."""
    server = Granian(
        target="app.server:app",
        address="0.0.0.0",
        port=8000,
        interface=Interfaces.ASGI,
        workers=2,
        runtime_mode=RuntimeModes.auto,
        runtime_threads=1,
        loop=Loops.auto,
        http=HTTPModes.auto,
        websockets=True,
        backlog=1024,
        backpressure=512,
        http1_settings=HTTP1Settings(keep_alive=True),
        http2_settings=HTTP2Settings(adaptive_window=True),
        log_enabled=True,
        log_access=True,
        log_access_format='[%(time)s] "%(method)s %(path)s" %(status)d %(dt_ms).3f %(header{x-request-id})s',
        ssl_cert=Path("/etc/ssl/certs/app.crt"),
        ssl_key=Path("/etc/ssl/private/app.key"),
        metrics_enabled=False,
    )
    server.serve()


if __name__ == "__main__":
    start_server()
```

### 2. Async In-Loop Embedded Server (`granian.server.embed.Server`)

For running a live `Litestar` instance inside an existing `asyncio` event loop (such as custom async orchestrators or integration harnesses), use `granian.server.embed.Server`:

```python
from granian.constants import HTTPModes, Interfaces
from granian.server.embed import Server as EmbeddedServer
from litestar import Litestar


async def serve_in_loop(app: Litestar) -> None:
    """Run an embedded Granian server inside the active asyncio loop."""
    server = EmbeddedServer(
        target=app,
        address="127.0.0.1",
        port=8000,
        interface=Interfaces.ASGI,
        runtime_threads=1,
        http=HTTPModes.auto,
        websockets=True,
    )
    await server.serve()
```

- `server.stop()` triggers a graceful shutdown of the embedded server.
- `server.reload()` triggers a worker reload inside the loop.
- Embedded mode is experimental and does not support `Interfaces.WSGI`, `reload=True`, `workers_max_rss`, or `metrics_enabled=True`.

### Interface Types (`granian.constants.Interfaces`)

- `Interfaces.ASGI` (`"asgi"`): Standard Asynchronous Server Gateway Interface with lifespan support consumed by Litestar.
- `Interfaces.ASGINL` (`"asginl"`): ASGI No-Lifespan variant for environments where lifespan events are handled externally.
- `Interfaces.RSGI` (`"rsgi"`): Granian's native Rust Server Gateway Interface.
- `Interfaces.WSGI` (`"wsgi"`): Synchronous Web Server Gateway Interface.

---

## Supervisor and Process Lifecycle

When executing `litestar run` with `GranianPlugin`, the execution model consists of a supervising parent process and a supervised child process group.

```text
┌────────────────────────────────────────────────────────┐
│  Litestar CLI Parent Process                           │
│  1. Parses CLI arguments and validates TLS/options     │
│  2. Serializes active logging formatter to JSON config │
│  3. Discovers static mounts (if static="auto")         │
│  4. Enters Litestar Server Lifespans                   │
│     - Sidecar environment variables injected:          │
│       * LITESTAR_APP = "app:app"                       │
│       * LITESTAR_HOST = "127.0.0.1"                    │
│       * LITESTAR_PORT = "8000"                         │
│  5. Spawns Granian child process group / session       │
│  6. Installs signal forwarder (SIGINT, SIGTERM, etc.)  │
│  7. Monitors child and enforces shutdown deadlines     │
│  8. Exits lifespan context cleanly after child exit    │
└──────────────────────────┬─────────────────────────────┘
                           │ Supervised child group
┌──────────────────────────▼─────────────────────────────┐
│  Granian Child Process Group (granian / _runner)       │
│  - Master process manages worker pool                  │
│  - Worker 1 .. Worker N execute ASGI application       │
└────────────────────────────────────────────────────────┘
```

- **Default Runner (`python -m granian`):** By default, `litestar-granian` invokes `python -m granian <app_path> --interface=asgi` (and appends `--factory` automatically when the Litestar target is an application factory). When `--app-dir` (`LitestarEnv.cwd`) differs from the current directory, it is forwarded via `--working-dir`, or prepended to `PYTHONPATH` when an explicit distinct `--working-dir` is supplied.
- **Compatibility Runner (`python -m litestar_granian._runner`):** Used automatically when `--fd` or non-empty `--reload-include`/`--reload-exclude` patterns are passed, patching `granian.cli.Server` with `LITESTAR_GRANIAN_FILE_DESCRIPTOR`, `LITESTAR_GRANIAN_RELOAD_INCLUDES`, or `LITESTAR_GRANIAN_RELOAD_EXCLUDES`. Empty reload patterns are filtered before `Path.match`, candidate paths are resolved against symlinked excluded directories, and inherited `--fd` sockets on free-threaded `MTServer` call `os.set_inheritable` without creating an un-detached `_sso` socket wrapper.

### Signal Handling and Termination Deadlines

1. **Process Isolation:**
   - **POSIX:** Spawns Granian with `start_new_session=True`. Graceful signals (`SIGHUP`, `SIGINT`, `SIGTERM`) and other non-escalation signals are forwarded directly to the Granian supervisor PID using `os.kill(process.pid, signum)` (fixing `SIGHUP` worker reloads under `spawn` and clean exit status `0` under `--reload`). Post-exit signal forwarding is guarded and supervisor exceptions reap the child process.
   - **Windows:** Spawns Granian with `CREATE_NEW_PROCESS_GROUP`. Termination is signaled via `CTRL_BREAK_EVENT`.

2. **Two-Stage Graceful Shutdown:**
   - **Stage 1 (Graceful Request Drain):** When the first `SIGINT` (Ctrl+C) or `SIGTERM` arrives, the supervisor forwards the signal to the Granian supervisor PID and arms a deadline timer calculated as `workers_kill_timeout + 5.0` seconds (10 seconds with the CLI defaults).
   - **Stage 2 (Forced Termination):** If a second termination signal arrives before the child exits, or if the deadline timer expires, the supervisor immediately kills the process group with `SIGKILL` (POSIX `os.killpg`) or `taskkill /PID <pid> /T /F` (Windows).

3. **Normalized Exit Status:**
   If the child process terminates due to a signal, the supervisor translates negative return codes into standard POSIX shell exit statuses: `128 + signum`.

4. **Lifespan & Environment Unwinding:**
   Litestar server lifespans (e.g. database connection pools, queue consumers, background task schedulers) remain active for the duration of Granian's execution and are unwound in the parent process during exit stack cleanup, even after forced termination. `LITESTAR_APP`, `LITESTAR_HOST`, `LITESTAR_PORT`, `LITESTAR_DEBUG`, and `LITESTAR_PDB` are restored in the parent process environment after `litestar run` exits.

---

## Native Static Provider Discovery (`static="auto"`)

The `GranianPlugin(static="auto")` feature enables Granian's Rust core to serve static files directly from the filesystem, bypassing Python ASGI event loop dispatch.

### Discovery Protocol

When `static="auto"` is configured:

1. `litestar-granian` inspects all plugins registered on the `Litestar` application.
2. It filters for plugins implementing the `get_static_server_config()` protocol (such as `litestar-vite`).
3. If **exactly one** valid static provider is found, its configuration is validated:
   - Placement (when present) must be `"native"` (`"asgi"` placement or a truthy `fallback_reason` triggers fallback).
   - Mount routes must be local absolute URL paths starting with `/` (e.g. `/static/web/`).
   - Directories must exist on disk and contain at least one entry.
   - All mounts must share a consistent directory index filename (e.g. `index.html` or `None`; `"."`, `".."`, and path-separated values containing `/` or `\` are rejected).
4. If validation succeeds, Granian natively configures `--static-path-route`, `--static-path-mount`, `--static-path-dir-to-file` (when a directory index is set), and `--static-path-expires`.
5. If zero or multiple static providers exist, or if validation fails, the supervisor logs an informational message (`"Using Litestar for static files"`) and falls back to Litestar's standard ASGI static routing.

### Explicit CLI Precedence

Explicit CLI options (`--static-path-route` and `--static-path-mount`) always override and supersede automatic provider discovery. When passing explicit flags, routes and mounts must be paired positional tuples with matching lengths.

---

## Logging Serialization Bridge

Granian runs in child worker processes and cannot share Python logger locks, stream handlers, or memory references with the parent process.

To provide consistent log formatting without cross-process corruption:

1. `litestar_granian.logging.build_logging_config` first inspects the active `"litestar"` standard-library logger's handlers (including `QueueHandler` listeners) and falls back to `app.logging_config` (or `standard_lib_logging_config` wrapped by `StructlogPlugin`), respecting `propagate` (defaults to `True`) when falling back to root handlers.
2. It pickles the active `Formatter` instance using a custom `pickle.Pickler` dispatch table that converts nested `logging.config.ConvertingDict`, `ConvertingList`, and `ConvertingTuple` containers into plain `dict`, `list`, and `tuple` objects (preventing `_FormatterSetupError` on `LoggingConfig` formatters using `defaults` or dict/list kwargs).
3. It generates a temporary mode-600 JSON configuration file replacing Granian's `generic` (`_granian`) and `access` (`granian.access`) formatters with `litestar_granian.logging.load_serialized_formatter`.
4. Granian workers reconstruct identical formatting instances locally in child processes without sharing handlers, queues, or locks.
5. Providing an explicit `--log-config /path/to/config.json` CLI option overrides this bridge completely.

---

## Observability and Prometheus Metrics

Granian includes a native Prometheus metrics exporter:

```bash
litestar --app app:app run \
    --metrics \
    --metrics-address 0.0.0.0 \
    --metrics-port 9090 \
    --metrics-scrape-interval 15
```

### Metrics Scope and Behavior

- **Exposed Data:** Rust runtime performance, TCP connection counts, in-flight backpressure queues, HTTP/1 & HTTP/2 stream counts, and worker memory metrics.
- **Endpoint:** Serves Prometheus metrics on `http://<metrics-address>:<metrics-port>/metrics`.
- **Application Request Metrics:** `--metrics` exports server-level metrics only. When enabled without Litestar's `PrometheusPlugin` or `PrometheusMiddleware`, `litestar run` prints a warning that application-level request metrics are not being exported. Register Litestar's `PrometheusPlugin` on the `Litestar` application to export route-level request metrics.

---

## Reverse Proxy Headers (`granian.utils.proxies`)

Granian does not expose `--proxy-headers` or `--forwarded-allow-ips` CLI options. Instead, `granian.utils.proxies` provides `wrap_asgi_with_proxy_headers` (and `wrap_wsgi_with_proxy_headers` for WSGI):

```python
from functools import partial
from granian.utils.proxies import wrap_asgi_with_proxy_headers
from litestar import Litestar
from litestar_granian import GranianPlugin

app = Litestar(
    route_handlers=[],
    plugins=[GranianPlugin()],
    middleware=[
        partial(wrap_asgi_with_proxy_headers, trusted_hosts=["127.0.0.1", "10.0.0.0/8"]),
    ],
)
```

- `trusted_hosts: list[str] | str = "127.0.0.1"` accepts individual IPs, CIDR networks (`"10.0.0.0/8"`), literal hostnames, comma-separated strings, or `"*"` / `["*"]`.
- When the immediate peer IP (`scope["client"][0]`) matches `trusted_hosts`, the wrapper extracts the client IP from `X-Forwarded-For` (`scope["client"] = (host, 0)`) and updates `scope["scheme"]` from `X-Forwarded-Proto` (`http`, `https`, `ws`, `wss`, normalizing `http`/`https` to `ws`/`wss` on `websocket` scopes).
