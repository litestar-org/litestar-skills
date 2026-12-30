# Embedded Runtime, Supervisor, and Lifecycle

Programmatic Granian APIs, parent supervisor execution, signal forwarding, static provider discovery, logging serialization, metrics, and reverse-proxy header handling.

- [Programmatic `Granian` Supervisor](#programmatic-granian-supervisor)
- [Async In-Loop Embedded Server](#async-in-loop-embedded-server)
- [Supervisor and `_runner` Dispatch](#supervisor-and-_runner-dispatch)
- [Signal Forwarding and Deadlines](#signal-forwarding-and-deadlines)
- [Native Static Provider Discovery](#native-static-provider-discovery)
- [Logging Serialization Bridge](#logging-serialization-bridge)
- [Prometheus Metrics](#prometheus-metrics)
- [Reverse Proxy Headers](#reverse-proxy-headers)

## Programmatic `Granian` Supervisor

`granian.Granian` resolves to `MPServer` on GIL builds and `MTServer` on free-threaded builds. It accepts import-string targets and exposes `on_startup`, `on_reload`, and `on_shutdown` hooks.

```python
from granian import Granian
from granian.constants import HTTPModes, Interfaces, Loops, PyRuntimes, RuntimeModes, SSLCipherSuites
from granian.http import HTTP1Settings, HTTP2Settings


def start_server() -> None:
    """Start a programmatic Granian 3.0 ASGI server pool."""
    server = Granian(
        target="app.server:app",
        address="0.0.0.0",
        port=8000,
        interface=Interfaces.ASGI,
        workers=2,
        runtime_mode=RuntimeModes.auto,
        runtime_threads=1,
        py_runtime=PyRuntimes.asyncio,
        loop=Loops.auto,
        http=HTTPModes.auto,
        websockets=True,
        backlog=1024,
        backpressure=512,
        backpressure_timeout=1000,
        backpressure_response=503,
        http1_settings=HTTP1Settings(keep_alive=True),
        http2_settings=HTTP2Settings(adaptive_window=True),
        ssl_ciphers=[SSLCipherSuites.tls13_aes_256_gcm_sha384],
        log_enabled=True,
        log_access=True,
        log_access_format='[%(time)s] "%(method)s %(path)s" %(status)d %(dt_ms).3f %(header{x-request-id})s',
        metrics_enabled=False,
    )
    server.serve()
```

Interfaces (`granian.constants.Interfaces`): `ASGI` (lifespan enabled), `ASGINL` (no lifespan), `RSGI`, and `WSGI`.

## Async In-Loop Embedded Server

In Granian 3.0, embedded servers are split by Python runtime instead of `granian.server.embed.Server`:

- `granian.server.embed.asyncio.Server` (ASGI, ASGINL, RSGI)
- `granian.server.embed.trio.Server` (ASGI, ASGINL, RSGI; requires `trio`)
- `granian.server.embed.tonio.colored.Server` (ASGI, ASGINL, RSGI; requires `tonio`)
- `granian.server.embed.tonio.Server` (RSGI only)

```python
from granian.constants import HTTPModes, Interfaces
from granian.server.embed.asyncio import Server as EmbeddedServer
from litestar import Litestar


async def serve_in_loop(app: Litestar) -> None:
    """Run an embedded Granian 3.0 server inside the active asyncio loop."""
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

- `server.stop()` triggers shutdown and `server.reload()` triggers reload inside the loop.
- `AbstractEmbedServer` defaults `backlog` to `128` (vs `1024` on `Granian`).
- Embedded mode is experimental and omits `Interfaces.WSGI`, `workers`, `reload`, `workers_max_rss`, and `metrics_enabled`.

## Supervisor and `_runner` Dispatch

When `litestar run` executes:

1. `litestar_granian.cli.run_command` validates CLI options, exports `LITESTAR_DEBUG`/`LITESTAR_PDB` (plus `LITESTAR_FORCE_DEBUG`/`LITESTAR_FORCE_PDB` when passed on the CLI) and `LITESTAR_QUIET_CONSOLE`, and avoids mutating Litestar 3.0's read-only `Litestar.debug` property.
2. `litestar_granian.command.build_granian_command` builds a `GranianCommand` targeting `python -m granian <app_path> --interface=asgi` with `--factory` or `--no-factory`, forwards `--app-dir` via `--working-dir` (or prepends it to `PYTHONPATH` when a distinct `--working-dir` is given), and masks unsupported `GRANIAN_*` envvars (plus `GRANIAN_WORKERS_KILL_TIMEOUT` on free-threaded builds).
3. It switches to `python -m litestar_granian._runner` when `--fd` or non-empty `--reload-include`/`--reload-exclude` patterns are supplied, passing them via `LITESTAR_GRANIAN_FILE_DESCRIPTOR`, `LITESTAR_GRANIAN_RELOAD_INCLUDES`, or `LITESTAR_GRANIAN_RELOAD_EXCLUDES`. `_runner` probes Granian internals (`granian.cli.entrypoint`, `granian.cli.Server._init_shared_socket`, `granian._granian.SocketHolder`) before patching `ReloadPatternFilter` and inherited FD setup.
4. `GranianSupervisor` enters Litestar's server lifespan in the parent process, injects `LITESTAR_APP`, `LITESTAR_HOST`, and `LITESTAR_PORT` for sidecars, runs the child process group, and restores parent environment variables on exit.

## Signal Forwarding and Deadlines

- **Process isolation:** POSIX uses `start_new_session=True`; Windows uses `CREATE_NEW_PROCESS_GROUP`.
- **Stage 1 (graceful):** `SignalForwarder` delegates `SIGHUP`, `SIGINT`, and `SIGTERM` to `GranianSupervisor.forward`, which sends them directly to the Granian supervisor PID via `os.kill(pid, signum)` (Windows sends `CTRL_BREAK_EVENT`) and arms a deadline of `workers_kill_timeout + 5.0` seconds.
- **Stage 2 (forced):** A second termination signal or deadline expiry triggers `os.killpg(pid, SIGKILL)` on POSIX or `taskkill /PID <pid> /T /F` on Windows.
- **Exit status:** Negative POSIX signal return codes normalize to `128 + abs(returncode)`.
- Lifespan cleanup runs in the parent `ExitStack` even after forced termination.

## Native Static Provider Discovery

`GranianPlugin(static="auto")` calls `litestar_granian.static.resolve_static_mounts`:

1. Explicit `--static-path-route` / `--static-path-mount` flags always win (equal counts required or `ValueError` / `UsageError`).
2. Otherwise, it finds plugins exposing `get_static_server_config()`. Exactly one provider must be found.
3. If `placement` is set, it must be `"native"` (`"asgi"` or truthy `fallback_reason` falls back to Litestar).
4. Each mount route must be a local absolute path starting with `/` (not `//`, no scheme/host/query/fragment), each directory must exist and be non-empty, and all mounts must share one `directory_index` filename (rejects empty strings, `.`, `..`, `/`, and `\`).
5. On validation failure or multiple/zero providers, it logs `"Using Litestar for static files"` and leaves routing to Litestar.

## Logging Serialization Bridge

`litestar_granian.logging.build_logging_config`:

1. Walks the `"litestar"` standard-library logger's handlers (including `QueueHandler` listeners), ignoring `logging.NullHandler`, `_pytest.*`, and `unittest._log` handlers.
2. Falls back to `app.logging_config` (or `standard_lib_logging_config` under `StructlogPlugin`), respecting `propagate` (default `True`) when inspecting root handlers.
3. Pickles the active formatter into a mode-600 JSON config replacing Granian's `generic` (`_granian`) and `access` (`granian.access`) formatters with `litestar_granian.logging.load_serialized_formatter`.
4. Uses a `copyreg` dispatch table that detaches `logging.config.ConvertingDict`, `ConvertingList`, and `ConvertingTuple` into plain `dict`, `list`, and `tuple` objects, and reduces `sys.stdout`/`sys.stderr`/`sys.__stdout__`/`sys.__stderr__` cleanly while raising `FormatterSetupError` for arbitrary open file streams.
5. Explicit `--log-config` bypasses the bridge completely.

## Prometheus Metrics

`--metrics` serves Granian runtime, connection, backpressure, HTTP stream, and worker metrics on `http://<metrics-address>:<metrics-port>/metrics` (default `127.0.0.1:9090`).

Without `PrometheusPlugin` or `PrometheusMiddleware` from `litestar.plugins.prometheus`, `litestar run` warns that application-level request metrics are not exported.

## Reverse Proxy Headers

```python
from functools import partial

from granian.utils.proxies import wrap_asgi_with_proxy_headers
from litestar import Litestar
from litestar_granian import GranianPlugin

app = Litestar(
    route_handlers=[],
    plugins=[GranianPlugin()],
    middleware=[partial(wrap_asgi_with_proxy_headers, trusted_hosts=["127.0.0.1", "10.0.0.0/8"])],
)
```

`trusted_hosts` (default `"127.0.0.1"`) accepts individual IPs, CIDR networks, hostnames, comma-separated strings, or `"*"` / `["*"]`. Matching peer IPs rewrite `scope["client"]` from `X-Forwarded-For` and `scope["scheme"]` from `X-Forwarded-Proto` (normalizing `http`/`https` to `ws`/`wss` on websocket scopes). `wrap_wsgi_with_proxy_headers` is also available for WSGI apps.
