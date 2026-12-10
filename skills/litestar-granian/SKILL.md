---
name: litestar-granian
description: "Use when working with litestar_granian, GranianPlugin, litestar run Granian options, runtime threads, HTTP/2, TLS, access logs, metrics, static mounts, or worker lifecycle. Not for non-Granian servers."
---

# litestar-granian

`litestar-granian` (`0.17.1`) replaces Litestar's `run` command with a supervised Granian command and serializes Litestar's active log formatter into Granian workers. Requires `granian>=2.8.5` (audited against `2.8.10`).

## Code Style Rules

- Keep I/O handlers `async`.
- Configure the server via `litestar run` flags or programmatically via `granian.Granian`.
- `GranianPlugin` accepts only `static: Literal["off", "auto"] = "off"`.
- Use current `0.17.1` / Granian `2.8+` options (`--blocking-threads`, `--runtime-threads`, `--runtime-mode`, `--granian-access-log` / `--access-log`, `--granian-access-log-fmt` / `--access-log-fmt`); see [CLI Reference](references/cli-reference.md) for retired Granian 1.x and Uvicorn flags.

## Quick Reference

### Register the plugin & defaults (`0.17.1` / Granian `2.8.10`)

```python
from litestar import Litestar, get
from litestar_granian import GranianPlugin


@get("/health")
async def health() -> dict[str, str]:
    """Return health check response."""
    return {"status": "ok"}


app = Litestar(route_handlers=[health], plugins=[GranianPlugin(static="auto")])
```

`GranianPlugin` inspects `"litestar"` standard-library logging (or `app.logging_config`, including `StructlogPlugin`) and writes a temporary `0o600` JSON `--log-config` bridging `generic` (`_granian`) and `access` (`granian.access`) formatters into child workers.

| Concern | Default / Notes |
| --- | --- |
| Bind & protocol | `127.0.0.1:8000`; `--http auto` (HTTP/1 + HTTP/2; no HTTP/3); `--ws` on (off when `--http 2`) |
| Workers & threads | `1` worker (`MPServer` on GIL builds, `MTServer` threads on `3.14t`/`3.15t`), `1` `--runtime-threads`, `512` `--runtime-blocking-threads`, `1` `--blocking-threads` (fixed on ASGI) |
| Runtime & loop | `--runtime-mode auto` (`mt` on ASGI), `--loop auto`, `--task-impl asyncio` (`rust` experimental `<3.12`) |
| Flow control | `--backlog 1024` (min `128`), `--backpressure` `backlog / workers` (min `1`) |
| Logging | `--granian-log` (`info`), access logs off (`--granian-access-log` / `--access-log`, `--granian-access-log-fmt` / `--access-log-fmt` with `%(header{Name})s`) |
| Supervision & TLS | Supervised process group (`--workers-kill-timeout 5` + 5s parent grace); min TLS 1.3; `--metrics` off (`127.0.0.1:9090`); `--reload` off |

### Option Families & `_runner` Dispatch

| Concern | Key Options (see [CLI Reference](references/cli-reference.md) for all envvars & defaults) |
| --- | --- |
| Processes & runtime | `--workers` (`-W`, `--wc`, `--web-concurrency`), `--runtime-mode`, `--runtime-threads`, `--runtime-blocking-threads`, `--blocking-threads`, `--loop`, `--task-impl`, `--backlog`, `--backpressure` |
| Protocols & TLS | `--http`, `--ws`/`--no-ws`, `--http1-*`, `--http2-*`, `--ssl-certificate` (`--ssl-certfile`), `--ssl-keyfile`, `--ssl-protocol-min`, `--ssl-ca`, `--ssl-crl`, `--ssl-client-verify`, `--create-self-signed-cert` |
| Logging & access format | `--granian-log`/`--granian-no-log`, `--granian-log-level`, `--granian-access-log`/`--access-log` (`--granian-no-access-log`/`--no-access-log`), `--granian-access-log-fmt`/`--access-log-fmt`, `--log-config` |
| Worker lifecycle | `--respawn-failed-workers`, `--respawn-interval`, `--workers-lifetime`, `--workers-kill-timeout`, `--workers-max-rss`, `--rss-sample-interval`, `--rss-samples` |
| Reload, static, ops | `--reload` (`-r`), `--reload-paths` (`-R`), `--reload-include` (`-I`), `--reload-exclude` (`-E`), `--fd` (`-F`), `--uds` (`-U`), `--static-path-route`/`--static-path-mount`/`--static-path-dir-to-file`/`--static-path-expires`, `--metrics*` |

- **Default vs `_runner` dispatch**: `litestar run` spawns `python -m granian <app_path> --interface=asgi` by default (forwarding `--app-dir` via `--working-dir`, or `PYTHONPATH` when a distinct `--working-dir` is supplied), and switches to `python -m litestar_granian._runner` when `--fd` or non-empty `--reload-include`/`--reload-exclude` patterns are passed (`LITESTAR_GRANIAN_FILE_DESCRIPTOR`, `LITESTAR_GRANIAN_RELOAD_INCLUDES`, `LITESTAR_GRANIAN_RELOAD_EXCLUDES`).
- **Native static (`GranianPlugin(static="auto")`)**: Discovers a single plugin exposing `get_static_server_config()` with `placement="native"` (such as `litestar-vite`) and promotes its mounts to Granian's Rust static server; explicit `--static-path-*` flags always take precedence.
- **Supervision, containers & Kubernetes**: The parent supervisor runs `app.lifespan()` (injecting `LITESTAR_APP`, `LITESTAR_HOST`, `LITESTAR_PORT` for sidecars and restoring `LITESTAR_DEBUG`/`LITESTAR_PDB` on exit), forwards POSIX `SIGINT`/`SIGTERM`/`SIGHUP` directly to the Granian supervisor PID (`os.kill`), and enforces `workers_kill_timeout + 5`s before `SIGKILL` across the child process group (`start_new_session=True`, `os.killpg`). In containers with `STOPSIGNAL SIGTERM`, set Kubernetes `terminationGracePeriodSeconds` strictly greater than `--workers-kill-timeout + 5`s (e.g. `--workers-kill-timeout 20` with `terminationGracePeriodSeconds: 30`).
- **Free-threaded Python (`3.14t` / `3.15t`)**: Supported on `MTServer` with CLI parity except `--reload` and `--workers-max-rss` (rejected with `UsageError`).
- **Metrics & proxy headers**: `--metrics` exports Granian server/worker metrics only — pair with Litestar `PrometheusPlugin` for request metrics. Behind reverse proxies, register `partial(wrap_asgi_with_proxy_headers, trusted_hosts=[...])` from `granian.utils.proxies`.
- **Programmatic runtime**: Use `granian.Granian(target="app:app", interface=Interfaces.ASGI, ...)` for an external worker pool or `granian.server.embed.Server(target=app, interface=Interfaces.ASGI)` inside an active `asyncio` loop. See [Embedded Runtime & Lifecycle](references/embedded-and-lifecycle.md).

```python
from granian import Granian
from granian.constants import HTTPModes, Interfaces, RuntimeModes

server = Granian(
    target="app.server:app",
    address="0.0.0.0",
    port=8000,
    interface=Interfaces.ASGI,
    workers=2,
    runtime_mode=RuntimeModes.auto,
    http=HTTPModes.auto,
)
```

<workflow>

## Workflow

1. **Match stack**: Use `GranianPlugin(static="auto")` when `litestar run` serves the app; keep existing ASGI servers when platform runbooks require them, and consult standalone `granian` options when invoking `granian` directly.
2. **Install & register**: `pip install "litestar-granian>=0.17.1"` and register `GranianPlugin(static="auto")` (or `"off"`) in `Litestar(plugins=[...])`.
3. **Configure logging & access logs**: Rely on automatic formatter bridging (omit deprecated `--in-subprocess` / `--use-litestar-logger`) or pass `--log-config`; add `--granian-access-log` (or `--access-log`) with `%(header{x-request-id})s` in `--granian-access-log-fmt` / `--access-log-fmt` when tracing requests.
4. **Tune capacity & shutdown**: Keep `auto` runtime defaults until load tests justify tuning; pair container `STOPSIGNAL SIGTERM`, `--workers-kill-timeout`, and Kubernetes `terminationGracePeriodSeconds`.
5. **Verify**: Run `litestar --app <module>:<app> run --help`, start the server, and check `/health` and `/metrics`.

</workflow>

<guardrails>

## Guardrails

- **Access-log flags**: `--granian-access-log` / `--access-log`, `--granian-no-access-log` / `--no-access-log`, and `--granian-access-log-fmt` / `--access-log-fmt` are valid in `0.17.1`; avoid legacy Granian 1.x access-log flags (listed in [CLI Reference](references/cli-reference.md)).
- **Keep CLI surfaces distinct**: `litestar run` passes `--interface=asgi` and auto-detects `--factory`, whereas standalone `granian` defaults to `--interface rsgi` and lacks Litestar flags (`--debug`, `--pdb`, `--reload-include`, `--reload-exclude`, `--fd`, `--static-path-*` auto-discovery).
- **Do not use `--http 2` with WebSockets**: HTTP/2-only mode disables WebSockets automatically.
- **Pair `--static-path-route` and `--static-path-mount`**: Equal counts in order; `--blocking-threads > 1` on ASGI raises `ConfigurationError`.
- **Do not pass deprecated or Uvicorn flags**: Remove `--in-subprocess`, `--use-litestar-logger`, and Uvicorn proxy-header flags; use `granian.utils.proxies.wrap_asgi_with_proxy_headers` for proxy headers.
- **Free-threaded Python (`3.14t`/`3.15t`)**: Never pass `--reload` or `--workers-max-rss` (raises `UsageError`).
- **Do not expect HTTP/3 or request metrics from `--metrics`**: Terminate HTTP/3 at an edge proxy, and register Litestar `PrometheusPlugin` for application request metrics.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] `GranianPlugin` registered on `Litestar` (`static="off"` or `"auto"`)
- [ ] CLI options verified against `litestar run --help` with no retired Granian 1.x or deprecated (`--in-subprocess`, `--use-litestar-logger`) flags
- [ ] Reverse-proxy apps configure `wrap_asgi_with_proxy_headers` (or `VitePlugin` `trusted_proxies`)
- [ ] Container `STOPSIGNAL SIGTERM` + `--workers-kill-timeout` + Kubernetes `terminationGracePeriodSeconds` allow full drain (`workers_kill_timeout + 5`s)
- [ ] Free-threaded (`3.14t`/`3.15t`) deployments omit `--reload` and `--workers-max-rss`
- [ ] `--http 2` is not set on WebSocket endpoints; `--metrics` is paired with `PrometheusPlugin` if request metrics are needed

</validation>

<example>

## Example

**Task:** Run a Litestar app behind a reverse proxy with Granian native static offload, custom header access logs, worker recycling, proxy header trust, and Prometheus metrics.

```python
from functools import partial

from granian.utils.proxies import wrap_asgi_with_proxy_headers
from litestar import Litestar, get
from litestar_granian import GranianPlugin


@get("/health")
async def health() -> dict[str, str]:
    """Return application health check status."""
    return {"status": "ok"}


app = Litestar(
    route_handlers=[health],
    plugins=[GranianPlugin(static="auto")],
    middleware=[partial(wrap_asgi_with_proxy_headers, trusted_hosts=["127.0.0.1", "10.0.0.0/8"])],
)
```

```bash
litestar --app app:app run \
    --host 0.0.0.0 \
    --port 8000 \
    --workers 4 \
    --runtime-mode auto \
    --runtime-threads 1 \
    --backpressure 1024 \
    --access-log \
    --access-log-fmt '[%(time)s] %(addr)s "%(method)s %(path)s" %(status)d %(dt_ms).3f %(header{x-request-id})s' \
    --respawn-failed-workers \
    --workers-lifetime 4h \
    --workers-kill-timeout 20 \
    --workers-max-rss 512 \
    --metrics \
    --metrics-address 127.0.0.1 \
    --metrics-port 9090
```

</example>

## References Index

- **[CLI Reference](references/cli-reference.md)** — Full `litestar run` and standalone `granian` option/envvar matrix.
- **[Runtime & Tuning Guide](references/runtime-and-tuning.md)** — Concurrency, threads, HTTP/1 & HTTP/2, RSS/lifetime recycling, free-threaded `3.14t`/`3.15t`.
- **[Embedded Runtime & Lifecycle](references/embedded-and-lifecycle.md)** — `granian.Granian`, `granian.server.embed.Server`, `_runner` supervision, static discovery, `wrap_asgi_with_proxy_headers`.
- **[litestar](../litestar/SKILL.md)** — Application initialization and plugin registration.
- **[litestar-deployment](../litestar-deployment/SKILL.md)** — Containers, Kubernetes, Cloud Run, and shutdown wiring.

## Official References

- [litestar-granian repository](https://github.com/cofin/litestar-granian)
- [CLI implementation](https://github.com/cofin/litestar-granian/blob/main/litestar_granian/cli.py)
- [Plugin implementation](https://github.com/cofin/litestar-granian/blob/main/litestar_granian/plugin.py)
- [Changelog](https://cofin.github.io/litestar-granian/changelog/)
- [litestar-granian on PyPI](https://pypi.org/project/litestar-granian/)
- [Granian repository](https://github.com/emmett-framework/granian)
- [Granian documentation](https://granian.readthedocs.io/)

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
