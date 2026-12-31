---
name: litestar-granian
description: "Configures litestar-granian and Granian 3.0 ASGI servers, CLI flags, logging bridge, static offload, and worker lifecycle. Use when running Litestar with GranianPlugin or Granian. Don't use for non-Granian or WSGI-only servers."
license: MIT
user-invocable: false
disable-slash-command: true
---

# litestar-granian

Run Litestar applications on Granian 3.0 via `GranianPlugin` (supervised `litestar run` with automatic log-formatter bridging) or directly via `granian.Granian` / `granian.server.embed.asyncio.Server`.

## Rules

- Default to `GranianPlugin(static="auto")` on `Litestar(plugins=[...])`; use `static="off"` when you want Litestar to serve all static files through ASGI.
- Leave `--runtime-mode auto`, `--runtime-threads 1`, and `--loop auto` until load tests justify tuning. On ASGI, `auto` always resolves to `mt` and picks `rloop`, `zuvloop`, `uvloop`, `winloop`, then `asyncio`.
- Treat `litestar run` and standalone `granian` as distinct CLI surfaces. `litestar run` forces `--interface=asgi`, auto-detects `--factory`, derives remaining flags from Granian's CLI, and rejects non-ASGI flags; standalone `granian` defaults to `--interface rsgi` and requires explicit `--interface asgi` and `--factory`.
- Rely on automatic formatter bridging (`build_logging_config` writes a mode-600 JSON `--log-config` for `_granian` and `granian.access`). Pass `--log-config` only when you need to replace Granian's logging config completely.
- Configure reverse-proxy trust in Python with `partial(wrap_asgi_with_proxy_headers, trusted_hosts=[...])` from `granian.utils.proxies`. Granian has no proxy-header CLI flags.
- Pair `--static-path-route` and `--static-path-mount` with equal counts in order. Explicit CLI mounts override `static="auto"` discovery.
- Treat `--workers-kill-timeout` as a two-stage deadline: the Litestar parent supervisor adds `5` seconds before `SIGKILL` across the child process group. Set container `STOPSIGNAL SIGTERM` and Kubernetes `terminationGracePeriodSeconds` strictly greater than `workers_kill_timeout + 5`.
- On free-threaded Python (`Py_GIL_DISABLED=1`), omit `--reload` and `--workers-max-rss` (both raise `UsageError`). `litestar-granian` omits `--workers-kill-timeout` from the Granian child while keeping the parent supervisor deadline.
- Pair `--metrics` with Litestar's `PrometheusPlugin` or `PrometheusMiddleware` (from `litestar.plugins.prometheus`) when you need route-level request metrics; `--metrics` exports Granian server and worker metrics only.
- On `--ssl-protocol-min tls1.3` with `--ssl-ciphers`, include at least one TLS 1.3 suite (`TLS13_*`).
- Never pass removed flags on `litestar run`: `--task-impl`, `--blocking-threads`, `--blocking-threads-idle-timeout`, `--in-subprocess`, `--no-subprocess`, `--use-litestar-logger`, or `--no-litestar-logger`. Also omit Uvicorn proxy flags and retired Granian 1.x access-log or threading flags.
- Do not expect HTTP/3 from Granian; terminate HTTP/3 at an edge proxy.
- On GIL builds, keep `--py-runtime` on `asyncio` or `trio`; `tonio` and `tonio-colored` only run on free-threaded `MTServer`.
- Use `granian.server.embed.asyncio.Server` (not the removed `granian.server.embed.Server`) for in-loop async embedding.
- On Litestar 3.0, `Litestar.debug` is read-only; pass `--debug`/`--pdb` via `LITESTAR_DEBUG`/`LITESTAR_PDB` or factory construction if the app is already instantiated.
- For app wiring see the `litestar` skill; for container and Kubernetes rollout wiring see the `litestar-deployment` skill.

## Minimal Example

```python
from functools import partial

from granian.utils.proxies import wrap_asgi_with_proxy_headers
from litestar import Litestar, get
from litestar_granian import GranianPlugin


@get("/health")
async def health() -> dict[str, str]:
    """Return health check status."""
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
    --access-log \
    --access-log-fmt '[%(time)s] %(addr)s "%(method)s %(path)s" %(status)d %(dt_ms).3f %(header{x-request-id})s' \
    --backpressure-timeout 1000 \
    --backpressure-response 503 \
    --respawn-failed-workers \
    --workers-lifetime 4h \
    --workers-kill-timeout 20 \
    --workers-max-rss 512 \
    --metrics
```

Verify active options with `litestar --app app:app run --help`, then check `/health` and `http://127.0.0.1:9090/metrics`.

## References

| File | Read when |
| --- | --- |
| [cli-reference.md](references/cli-reference.md) | Looking up `litestar run` flags, envvars, defaults, removed options, or standalone `granian` CLI differences. |
| [runtime-and-tuning.md](references/runtime-and-tuning.md) | Tuning workers, `--py-runtime`, event loops, backpressure overload responses, HTTP/1, HTTP/2 (incl. WebSockets), TLS ciphers, recycling, or free-threaded/Windows behavior. |
| [embedded-and-lifecycle.md](references/embedded-and-lifecycle.md) | Embedding `Granian` or `embed.asyncio.Server`, debugging `_runner` dispatch, signal forwarding, static provider discovery, logging serialization, metrics, or proxy headers. |
