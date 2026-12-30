# CLI Reference

Options for `litestar run` (`GranianPlugin`) and differences from standalone `granian`.

- [Sockets and Binding](#sockets-and-binding)
- [Concurrency, Runtimes, and Backpressure](#concurrency-runtimes-and-backpressure)
- [HTTP Protocols and Tuning](#http-protocols-and-tuning)
- [TLS and SSL](#tls-and-ssl)
- [Logging](#logging)
- [Worker Lifecycle and Resilience](#worker-lifecycle-and-resilience)
- [Development and Auto-Reload](#development-and-auto-reload)
- [Metrics, Static Serving, and Operations](#metrics-static-serving-and-operations)
- [Removed Flags and Envvars](#removed-flags-and-envvars)
- [Standalone `granian` CLI Differences](#standalone-granian-cli-differences)

Litestar options appear first; remaining options derive from Granian's CLI (`GRANIAN_<NAME>`). Unsupported `GRANIAN_*` vars (and `GRANIAN_WORKERS_KILL_TIMEOUT` on free-threaded Python) are stripped from the child env.

## Sockets and Binding

| Option | Envvar | Type / Choices | Default |
| --- | --- | --- | --- |
| `-H`, `--host` | `LITESTAR_HOST`, `GRANIAN_HOST` | `TEXT` | `127.0.0.1` |
| `-p`, `--port` | `LITESTAR_PORT`, `GRANIAN_PORT` | `INTEGER` | `8000` |
| `-U`, `--uds`, `--unix-domain-socket` | `LITESTAR_UNIX_DOMAIN_SOCKET`, `GRANIAN_UDS` | `PATH` | unset |
| `--uds-permissions` | `GRANIAN_UDS_PERMISSIONS` | `OCTAL` | `None` |
| `-F`, `--fd`, `--file-descriptor` | `LITESTAR_FILE_DESCRIPTOR` | `INTEGER` | unset |
| `--url-path-prefix` | `GRANIAN_URL_PATH_PREFIX` | `TEXT` | unset |

## Concurrency, Runtimes, and Backpressure

| Option | Envvar | Type / Choices | Default |
| --- | --- | --- | --- |
| `-W`, `--wc`, `--web-concurrency`, `--workers` | `LITESTAR_WEB_CONCURRENCY`, `WEB_CONCURRENCY`, `GRANIAN_WORKERS` | `INT >= 1` | `1` |
| `--runtime-mode` | `GRANIAN_RUNTIME_MODE` | `auto`, `mt`, `st` | `auto` (`mt` on ASGI) |
| `--runtime-threads` | `GRANIAN_RUNTIME_THREADS` | `INT >= 1` | `1` |
| `--runtime-blocking-threads` | `GRANIAN_RUNTIME_BLOCKING_THREADS` | `INT >= 1` | unset (`512` in Granian) |
| `--py-runtime` | `GRANIAN_PY_RUNTIME` | `asyncio`, `trio`, `tonio`, `tonio-colored` | unset (`asyncio` on ASGI) |
| `--py-runtime-threads` | `GRANIAN_PY_RUNTIME_THREADS` | `INT >= 1` | `1` |
| `--loop` | `GRANIAN_LOOP` | `auto`, `asyncio`, `rloop`, `uvloop`, `winloop`, `zuvloop` | `auto` |
| `--backlog` | `GRANIAN_BACKLOG` | `INT >= 128` | `1024` |
| `--backpressure` | `GRANIAN_BACKPRESSURE` | `INT >= 1` | unset (`backlog / workers`) |
| `--backpressure-timeout` | `GRANIAN_BACKPRESSURE_TIMEOUT` | `INT` (100-10000 ms) | `1000` |
| `--backpressure-response` | `GRANIAN_BACKPRESSURE_RESPONSE` | `429`, `503`, `524` | `503` |

## HTTP Protocols and Tuning

| Option | Envvar | Type / Choices | Default |
| --- | --- | --- | --- |
| `--http` | `GRANIAN_HTTP` | `auto`, `1`, `2` | `auto` |
| `--ws` / `--no-ws` | `GRANIAN_WEBSOCKETS` | `BOOL` | `True` |
| `--http1-buffer-size` | `GRANIAN_HTTP1_BUFFER_SIZE` | `INT >= 8192` | `417792` |
| `--http1-header-read-timeout` | `GRANIAN_HTTP1_HEADER_READ_TIMEOUT` | `INT` (1-60000 ms) | `30000` |
| `--http1-keep-alive` / `--no-http1-keep-alive` | `GRANIAN_HTTP1_KEEP_ALIVE` | `BOOL` | `True` |
| `--http1-pipeline-flush` / `--no-http1-pipeline-flush` | `GRANIAN_HTTP1_PIPELINE_FLUSH` | `BOOL` | `False` |
| `--http2-adaptive-window` / `--no-http2-adaptive-window` | `GRANIAN_HTTP2_ADAPTIVE_WINDOW` | `BOOL` | `False` |
| `--http2-initial-connection-window-size` | `GRANIAN_HTTP2_INITIAL_CONNECTION_WINDOW_SIZE` | `INT >= 1024` | `1048576` |
| `--http2-initial-stream-window-size` | `GRANIAN_HTTP2_INITIAL_STREAM_WINDOW_SIZE` | `INT >= 1024` | `1048576` |
| `--http2-keep-alive-interval` | `GRANIAN_HTTP2_KEEP_ALIVE_INTERVAL` | `INT` (1-60000 ms) | `None` |
| `--http2-keep-alive-timeout` | `GRANIAN_HTTP2_KEEP_ALIVE_TIMEOUT` | `DURATION >= 1s` | `20` |
| `--http2-max-concurrent-streams` | `GRANIAN_HTTP2_MAX_CONCURRENT_STREAMS` | `INT >= 10` | `200` |
| `--http2-max-frame-size` | `GRANIAN_HTTP2_MAX_FRAME_SIZE` | `INT >= 1024` | `16384` |
| `--http2-max-headers-size` | `GRANIAN_HTTP2_MAX_HEADERS_SIZE` | `INT >= 1` | `16777216` |
| `--http2-max-send-buffer-size` | `GRANIAN_HTTP2_MAX_SEND_BUFFER_SIZE` | `INT >= 1024` | `409600` |

## TLS and SSL

| Option | Envvar | Type / Choices | Default |
| --- | --- | --- | --- |
| `--ssl-certfile`, `--ssl-certificate` | `LITESTAR_SSL_CERT_PATH`, `GRANIAN_SSL_CERTIFICATE` | `FILE` | unset |
| `--ssl-keyfile` | `LITESTAR_SSL_KEY_PATH`, `GRANIAN_SSL_KEYFILE` | `FILE` (PKCS#8) | unset |
| `--ssl-keyfile-password` | `GRANIAN_SSL_KEYFILE_PASSWORD` | `TEXT` | unset |
| `--ssl-protocol-min` | `GRANIAN_SSL_PROTOCOL_MIN` | `tls1.2`, `tls1.3` | `tls1.3` |
| `--ssl-ciphers` | `GRANIAN_SSL_CIPHERS` | repeatable `SSLCipherSuites` | unset |
| `--ssl-ca` | `GRANIAN_SSL_CA` | `FILE` | unset |
| `--ssl-crl` | `GRANIAN_SSL_CRL` | repeatable `FILE` | unset |
| `--ssl-client-verify` / `--no-ssl-client-verify` | `LITESTAR_SSL_CLIENT_VERIFY`, `GRANIAN_SSL_CLIENT_VERIFY` | `BOOL` | `False` |
| `--create-self-signed-cert` | `LITESTAR_CREATE_SELF_SIGNED_CERT` | `BOOL` | unset |

`--ssl-ciphers` takes rustls names in preference order (`TLS13_AES_256_GCM_SHA384`, `TLS13_AES_128_GCM_SHA256`, `TLS13_CHACHA20_POLY1305_SHA256`, `TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384`, `TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256`, `TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256`, `TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384`, `TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256`, `TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256`). With `--ssl-protocol-min tls1.3` and cert/key, include at least one `TLS13_*` suite.

## Logging

| Option | Envvar | Type / Choices | Default |
| --- | --- | --- | --- |
| `--granian-log` / `--granian-no-log` | `GRANIAN_LOG_ENABLED` | `BOOL` | `True` |
| `--granian-log-level` | `GRANIAN_LOG_LEVEL` | `critical`, `error`, `warning`, `warn`, `info`, `debug`, `notset` | `info` |
| `--granian-access-log`, `--access-log` / `--granian-no-access-log`, `--no-access-log` | `GRANIAN_LOG_ACCESS_ENABLED` | `BOOL` | `False` |
| `--granian-access-log-fmt`, `--access-log-fmt` | `GRANIAN_LOG_ACCESS_FMT` | `TEXT` | unset |
| `--log-config` | `GRANIAN_LOG_CONFIG` | `FILE` | unset |

Format tokens: `%(addr)s`, `%(time)s`, `%(dt_ms).3f`, `%(status)d`, `%(path)s`, `%(query_string)s`, `%(method)s`, `%(scheme)s`, `%(protocol)s`, `%(header{Name})s`. Default: `[%(time)s] %(addr)s - "%(method)s %(path)s %(protocol)s" %(status)d %(dt_ms).3f`.

## Worker Lifecycle and Resilience

| Option | Envvar | Type / Choices | Default |
| --- | --- | --- | --- |
| `--respawn-failed-workers` / `--no-respawn-failed-workers` | `GRANIAN_RESPAWN_FAILED_WORKERS` | `BOOL` | `False` |
| `--respawn-interval` | `GRANIAN_RESPAWN_INTERVAL` | `FLOAT` | `3.5` |
| `--workers-lifetime` | `GRANIAN_WORKERS_LIFETIME` | `DURATION >= 60s` | unset |
| `--workers-kill-timeout` | `GRANIAN_WORKERS_KILL_TIMEOUT` | `DURATION` (1-1800s) | `5` (+5s parent grace) |
| `--workers-max-rss` | `GRANIAN_WORKERS_MAX_RSS` | `INT >= 1` (MiB) | unset |
| `--rss-sample-interval` | `GRANIAN_RSS_SAMPLE_INTERVAL` | `DURATION` (1-300s) | `30` |
| `--rss-samples` | `GRANIAN_RSS_SAMPLES` | `INT >= 1` | `1` |

## Development and Auto-Reload

| Option | Envvar | Type / Choices | Default |
| --- | --- | --- | --- |
| `-r`, `--reload` / `--no-reload` | `LITESTAR_RELOAD`, `GRANIAN_RELOAD` | `BOOL` | `False` |
| `-R`, `--reload-dir`, `--reload-paths` | `LITESTAR_RELOAD_DIRS`, `GRANIAN_RELOAD_PATHS` | repeatable `PATH` | working dir |
| `-I`, `--reload-include` | `LITESTAR_RELOAD_INCLUDES` | repeatable `TEXT` | unset |
| `-E`, `--reload-exclude` | `LITESTAR_RELOAD_EXCLUDES` | repeatable `TEXT` | unset |
| `--reload-ignore-dirs` | `GRANIAN_RELOAD_IGNORE_DIRS` | repeatable `TEXT` | unset |
| `--reload-ignore-patterns` | `GRANIAN_RELOAD_IGNORE_PATTERNS` | repeatable `TEXT` | unset |
| `--reload-ignore-paths` | `GRANIAN_RELOAD_IGNORE_PATHS` | repeatable `PATH` | unset |
| `--reload-tick` | `GRANIAN_RELOAD_TICK` | `INT` (50-5000 ms) | `50` |
| `--reload-ignore-worker-failure` / `--no-reload-ignore-worker-failure` | `GRANIAN_RELOAD_IGNORE_WORKER_FAILURE` | `BOOL` | `False` |
| `-d`, `--debug` | `LITESTAR_DEBUG` | `BOOL` | unset |
| `-P`, `--pdb`, `--use-pdb` | `LITESTAR_PDB` | `BOOL` | unset |
| `-q`, `--quiet-console` | `LITESTAR_QUIET_CONSOLE` | `BOOL` | `False` |

`-R`, `-I`, or `-E` enables reload implicitly. On Litestar 3.0, `--debug`/`--pdb` export `LITESTAR_FORCE_DEBUG`/`LITESTAR_FORCE_PDB` on CLI use and warn if the app already exists.

## Metrics, Static Serving, and Operations

| Option | Envvar | Type / Choices | Default |
| --- | --- | --- | --- |
| `--metrics` / `--no-metrics` | `GRANIAN_METRICS_ENABLED` | `BOOL` | `False` |
| `--metrics-scrape-interval` | `GRANIAN_METRICS_SCRAPE_INTERVAL` | `DURATION` (1-60s) | `15` |
| `--metrics-address` | `GRANIAN_METRICS_ADDRESS` | `TEXT` | `127.0.0.1` |
| `--metrics-port` | `GRANIAN_METRICS_PORT` | `INT` (1-65535) | `9090` |
| `--static-path-route` | `GRANIAN_STATIC_PATH_ROUTE` | repeatable `TEXT` | unset |
| `--static-path-mount` | `GRANIAN_STATIC_PATH_MOUNT` | repeatable `DIR` | unset |
| `--static-path-dir-to-file` | `GRANIAN_STATIC_PATH_DIR_TO_FILE` | `TEXT` | `None` |
| `--static-path-expires` | `GRANIAN_STATIC_PATH_EXPIRES` | `DURATION >= 0` | `86400` |
| `--process-name` | `GRANIAN_PROCESS_NAME` | `TEXT` | unset (`granian[pname]`) |
| `--pid-file` | `GRANIAN_PID_FILE` | `FILE` | unset |
| `--working-dir` | `GRANIAN_WORKING_DIR` | `DIR` | cwd or `--app-dir` |
| `--env-files` | `GRANIAN_ENV_FILES` | repeatable `FILE` | unset (`granian[dotenv]`) |

## Removed Flags and Envvars

- Rejected on `litestar run` (0.19 / Granian 3.0): `--task-impl`, `--blocking-threads`, `--blocking-threads-idle-timeout`, `--in-subprocess`, `--no-subprocess`, `--use-litestar-logger`, `--no-litestar-logger`.
- Stripped from child env: `GRANIAN_TASK_IMPL`, `GRANIAN_BLOCKING_THREADS`, `GRANIAN_BLOCKING_THREADS_IDLE_TIMEOUT`, and `GRANIAN_WORKERS_KILL_TIMEOUT` on free-threaded Python.
- Uvicorn flags (`--proxy-headers`, `--forwarded-allow-ips`) do not exist; use `wrap_asgi_with_proxy_headers`.
- Extras: `[cli]` installs `click` only (UI deps `rich`/`rich-click` are optional via `_cli_compat`); loop extras: `rloop`, `uvloop`, `winloop`, `zuvloop`.

## Standalone `granian` CLI Differences

| Concern | `litestar run` | Standalone `granian` |
| --- | --- | --- |
| Target & interface | Forces `--interface=asgi`; auto `--factory` | Default `--interface rsgi`; explicit `--interface asgi`, `--factory` |
| Python runtimes | `asyncio`, `trio`, `tonio`, `tonio-colored` | All `PyRuntimes` (`+ gevent`, `tonio-gen`, `threading`) |
| WSGI thread pool | Omitted | `--blocking-threads`, `--blocking-threads-idle-timeout` |
| Server logging | `--granian-log`/`--granian-no-log`, `--granian-log-level` | `--log`/`--no-log`, `--log-level` |
| Access logging | `--granian-access-log`/`--access-log`, `*-fmt` | `--access-log`/`--no-access-log`, `--access-log-fmt` |
| Kill timeout | Default `5`s (+5s grace; omitted on free-threaded child) | Unset; `ConfigurationError` on free-threaded `MTServer` |
| Static mounts | Route/mount counts must match | Single mount without route defaults to `/static` |
| Envvars | `LITESTAR_*`, `GRANIAN_*` wired | No Click `envvar=` bindings |
| Litestar-only flags | `-d`, `-P`, `-q`, `--create-self-signed-cert`, `--ssl-certfile`, `-F`, `-I`, `-E`, `-R`, `-W`/`--wc`/`--web-concurrency` | Not present (`--ssl-certificate`, `--reload-paths`, `--workers` only) |
