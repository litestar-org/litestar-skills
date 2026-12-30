# Runtime Architecture and Tuning

Guide to concurrency, Python runtimes, event loops, Granian 3.0 backpressure queues, HTTP/1 and HTTP/2 settings, TLS cipher validation, worker recycling, and platform constraints.

- [Concurrency and Python Runtimes](#concurrency-and-python-runtimes)
- [Event Loops](#event-loops)
- [Backlog and Backpressure Queue](#backlog-and-backpressure-queue)
- [HTTP/1 and HTTP/2 Tuning](#http1-and-http2-tuning)
- [TLS Protocols and Cipher Suites](#tls-protocols-and-cipher-suites)
- [Worker Lifecycle and Recycling](#worker-lifecycle-and-recycling)
- [Free-Threaded Python and Windows](#free-threaded-python-and-windows)

## Concurrency and Python Runtimes

Granian runs Rust (Tokio/Hyper/rustls) for socket accept, TLS, and HTTP parsing, dispatching requests to Python workers (`MPServer` processes on GIL builds, `MTServer` threads on free-threaded builds).

- **Workers (`--workers`):** Default `1`. Granian warns when `--workers` exceeds `multiprocessing.cpu_count()`. Start at `1 * CPU_CORES` and scale higher only after load tests show headroom.
- **Rust runtime threads (`--runtime-threads`):** Default `1` per worker. Controls Rust network I/O threads, not Python execution parallelism. Granian warns if this exceeds CPU count.
- **Rust blocking threads (`--runtime-blocking-threads`):** Unset by default (resolves to `512` in Granian) for blocking runtime operations such as filesystem I/O.
- **Runtime mode (`--runtime-mode`):** `auto` (default), `mt`, or `st`. On `Interfaces.ASGI` (`!= Interfaces.RSGI`), `auto` always resolves to `mt` (also whenever `runtime_threads > 1` or `http == "2"`). Use `st` only when native extensions require single-thread affinity.
- **Python runtime (`--py-runtime` / `--py-runtime-threads`):** `litestar run` accepts ASGI runtimes: `asyncio` (default), `trio`, `tonio`, and `tonio-colored` (`tonio` normalizes to `tonio-colored`).
  - On GIL builds (`MPServer`), ASGI supports `asyncio` and `trio`.
  - On free-threaded builds (`MTServer`), ASGI supports `asyncio`, `trio`, and `tonio-colored` (using `--py-runtime-threads`, default `1`, for `tonio.run(..., threads=...)`).
- **Task implementation:** Removed in Granian 3.0; `asyncio` is the only asyncio task scheduler.

## Event Loops

Used when `--py-runtime` is `asyncio`:

- `auto` (default): Selects the first installed loop in order `rloop` -> `zuvloop` -> `uvloop` -> `winloop` -> `asyncio`.
- `zuvloop`: Optional extra `litestar-granian[zuvloop]` (`granian[zuvloop]>=3.0.0`, CPython >= 3.12, non-Windows).
- `uvloop` / `rloop` / `winloop`: Optional extras matching the loop name (`litestar-granian[uvloop]`, `[rloop]`, `[winloop]`).
- `asyncio`: Standard library event loop (always available).

## Backlog and Backpressure Queue

Granian 3.0 treats backpressure as a per-worker request queue in front of the Python interpreter:

- `--backlog` (default `1024`, min `128`): OS TCP accept queue size. (Note: `embed.asyncio.Server` defaults to `128`.)
- `--backpressure` (default `backlog / workers`, min `1`): Maximum requests queued for the Python interpreter per worker.
- `--backpressure-timeout` (default `1000` ms, range `100`-`10000`): How long a queued request waits before timing out.
- `--backpressure-response` (default `503`, choices `429`, `503`, `524`): HTTP status returned when the backpressure timeout expires.

Lower `--backpressure` and `--backpressure-timeout` when you want fast overload shedding (`429` or `503`) instead of growing tail latency.

## HTTP/1 and HTTP/2 Tuning

- `--http auto` (default): Negotiates HTTP/1.1 and HTTP/2 via ALPN on TLS; serves HTTP/1.1 on cleartext TCP.
- `--http 1`: HTTP/1.1 only.
- `--http 2`: HTTP/2 only. Granian 3.0 forwards `--ws` under `--http 2` for WebSockets over HTTP/2 (RFC 8441); it only ignores `--ws` on `Interfaces.WSGI`.
- HTTP/3 / QUIC is not supported. Terminate HTTP/3 at an edge proxy.

### HTTP/1 Defaults (`HTTP1Settings`)

| Setting | Default | Notes |
| --- | --- | --- |
| `max_buffer_size` (`--http1-buffer-size`) | `417792` | Min `8192`. Raise for large headers or cookies. |
| `header_read_timeout` (`--http1-header-read-timeout`) | `30000` ms | Range `1`-`60000`. Bounds slow header reads. |
| `keep_alive` (`--http1-keep-alive`) | `True` | Persistent connections. |
| `pipeline_flush` (`--http1-pipeline-flush`) | `False` | Experimental pipelined flush batching. |

### HTTP/2 Defaults (`HTTP2Settings`)

| Setting | Default | Notes |
| --- | --- | --- |
| `adaptive_window` | `False` | Dynamic flow-control windows. |
| `initial_connection_window_size` | `1048576` | Min `1024`. |
| `initial_stream_window_size` | `1048576` | Min `1024` (`SETTINGS_INITIAL_WINDOW_SIZE`). |
| `keep_alive_interval` | `None` | Range `1`-`60000` ms between PING frames. |
| `keep_alive_timeout` | `20` s | Min `1` s for PING ACK. |
| `max_concurrent_streams` | `200` | Min `10` (`SETTINGS_MAX_CONCURRENT_STREAMS`). |
| `max_frame_size` | `16384` | Min `1024`. |
| `max_headers_size` | `16777216` | Min `1`. |
| `max_send_buffer_size` | `409600` | Min `1024`. |

Note that `litestar-granian` only forwards `--http1-*` when `--http` is `auto` or `1`, and `--http2-*` when `--http` is `auto` or `2`.

## TLS Protocols and Cipher Suites

- `--ssl-protocol-min` defaults to `tls1.3` (`tls1.2` also allowed).
- `--ssl-keyfile` expects PKCS#8 private keys.
- `--ssl-client-verify` requires `--ssl-ca`.
- `--ssl-ciphers` is repeatable and accepts `SSLCipherSuites` rustls names in preference order. When cert and key are supplied with `tls1.3`, at least one `TLS13_*` cipher suite must be included or startup fails with `UsageError` (CLI) / `ConfigurationError` (programmatic).

## Worker Lifecycle and Recycling

- **Memory recycling:** `--workers-max-rss` (MiB), `--rss-sample-interval` (default `30` s), and `--rss-samples` (default `1` consecutive breach before respawn).
- **Lifetime recycling:** `--workers-lifetime` (min `60` s, supports durations like `4h`).
- **Crash respawn:** `--respawn-failed-workers` with `--respawn-interval` (default `3.5` s). Stops if a worker crashes again within `5.5` s of respawn.
- **Shutdown grace:** `--workers-kill-timeout` defaults to `5` s on `litestar run`; the parent supervisor adds `5` s before group `SIGKILL`. Set Kubernetes `terminationGracePeriodSeconds` strictly greater than `workers_kill_timeout + 5`.
- **Linux TCP migration:** On Linux 5.14+ with `--workers > 1`, TCP binding (not UDS), and `--workers-lifetime` or `--workers-max-rss`, enable `sysctl net.ipv4.tcp_migrate_req=1` to avoid resetting queued connections during respawn.
- **Reload interaction:** Enabling `--reload` (or `-R`/`-I`/`-E`) disables `--workers-lifetime`, `--workers-max-rss`, and `--metrics` in Granian.

## Free-Threaded Python and Windows

### Free-Threaded Python (`Py_GIL_DISABLED=1`)

- Granian selects `MTServer` (thread workers) instead of `MPServer` (process workers).
- `--reload` and `--workers-max-rss` raise `UsageError` in `litestar run` (`ConfigurationError` in `MTServer`).
- `MTServer` also rejects `--workers-kill-timeout` with `ConfigurationError`, so `litestar-granian` omits the flag from child argv and masks `GRANIAN_WORKERS_KILL_TIMEOUT`, while the parent `GranianSupervisor` still enforces `workers_kill_timeout + 5` s.
- `tonio` / `tonio-colored` ASGI runtimes are available on `MTServer`.

### Windows

- `--fd` raises `UsageError` and `--uds` raises `ConfigurationError`.
- `--workers > 1` falls back to `1` worker with a warning.
- Supervisor termination uses `CTRL_BREAK_EVENT` and falls back to `taskkill /PID <pid> /T /F`.
