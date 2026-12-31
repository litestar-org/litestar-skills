"""Upstream contract verification for litestar-granian and Granian 3.0."""

import logging
import logging.config
import os
import signal
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, cast, get_args

import click
import pytest
from click.testing import CliRunner
from granian import Granian
from granian import constants as granian_constants
from granian.cli import cli as granian_cli
from granian.constants import (
    HTTPModes,
    Interfaces,
    Loops,
    PyRuntimes,
    RuntimeModes,
    SSLCipherSuites,
    SSLProtocols,
)
from granian.http import HTTP1Settings, HTTP2Settings
from granian.log import DEFAULT_ACCESSLOG_FMT, LogLevels
from granian.server import embed as granian_embed
from granian.server.embed.asyncio import Server as AsyncioEmbeddedServer
from granian.utils import proxies
from litestar import Litestar, Request, get
from litestar.cli._utils import LitestarEnv
from litestar.cli.main import litestar_group
from litestar.logging import LoggingConfig
from litestar.plugins import CLIPlugin, CLIPluginProtocol, InitPlugin
from litestar.testing import TestClient
from litestar_granian import GranianPlugin
from litestar_granian import cli as granian_litestar_cli
from litestar_granian import command as granian_command
from litestar_granian import static as granian_static
from litestar_granian import supervisor as granian_supervisor
from litestar_granian._runner import main as runner_main
from litestar_granian.cli import run_command
from litestar_granian.logging import build_logging_config, load_serialized_formatter
from litestar_granian.plugin import StaticMode


@dataclass
class _DummyStaticMount:
    """Stub static mount definition for provider contract testing."""

    route: str
    directory: Path
    directory_index: str | None = None


@dataclass
class _DummyStaticConfig:
    """Stub static server configuration returned by a static provider plugin."""

    mounts: tuple[_DummyStaticMount, ...]
    placement: str | None = "native"
    reason: str | None = None
    fallback_reason: str | None = None


class _DummyStaticProvider(InitPlugin):
    """Stub Litestar plugin implementing get_static_server_config()."""

    def __init__(self, config: _DummyStaticConfig) -> None:
        self._config = config

    def get_static_server_config(self) -> _DummyStaticConfig:
        """Return configured static mount metadata."""
        return self._config


class _MetadataFormatter(logging.Formatter):
    """Stub formatter storing dict, list, and tuple kwargs configured via dictConfig."""

    def __init__(self, *, metadata: dict[Any, Any], tags: list[Any], pair: tuple[Any, ...]) -> None:
        super().__init__()
        self.metadata = metadata
        self.tags = tags
        self.pair = pair

    def format(self, record: logging.LogRecord) -> str:
        """Format a record with stored metadata containers."""
        return (
            f"{self.metadata['env']}::{','.join(self.tags)}::{':'.join(self.pair)}"
            f"::{record.levelname}: {record.getMessage()}"
        )


def _write_minimal_app(directory: Path) -> None:
    """Write a minimal Litestar application registering GranianPlugin."""
    (directory / "app.py").write_text(
        "from litestar import Litestar\n"
        "from litestar_granian import GranianPlugin\n"
        "app = Litestar(route_handlers=[], plugins=[GranianPlugin()])\n",
        encoding="utf-8",
    )


def _collect_run_envvars() -> set[str]:
    """Collect every environment variable wired to litestar run options."""
    envvars: set[str] = set()
    for parameter in run_command.params:
        envvar = parameter.envvar
        if isinstance(envvar, str):
            envvars.add(envvar)
        elif envvar:
            envvars.update(envvar)
    return envvars


def test_granian_plugin_contract() -> None:
    """Verify GranianPlugin initialization, bases, and static option validation."""
    assert set(get_args(StaticMode)) == {"off", "auto"}
    assert callable(runner_main)
    assert CLIPlugin in GranianPlugin.__bases__
    assert CLIPluginProtocol not in GranianPlugin.__bases__

    plugin_default = GranianPlugin()
    assert plugin_default.static == "off"
    assert isinstance(plugin_default, (InitPlugin, CLIPlugin, CLIPluginProtocol))
    assert GranianPlugin(static="auto").static == "auto"

    with pytest.raises(ValueError, match="static must be 'off' or 'auto'"):
        GranianPlugin(static=cast("Any", "invalid"))


EXPECTED_RUN_OPTIONS = {
    "--host",
    "-H",
    "--port",
    "-p",
    "--uds",
    "-U",
    "--unix-domain-socket",
    "--uds-permissions",
    "--fd",
    "-F",
    "--file-descriptor",
    "--url-path-prefix",
    "--http",
    "--ws",
    "--no-ws",
    "--debug",
    "-d",
    "--pdb",
    "-P",
    "--use-pdb",
    "--quiet-console",
    "-q",
    "--workers",
    "-W",
    "--wc",
    "--web-concurrency",
    "--runtime-mode",
    "--runtime-threads",
    "--runtime-blocking-threads",
    "--py-runtime",
    "--py-runtime-threads",
    "--loop",
    "--backlog",
    "--backpressure",
    "--backpressure-timeout",
    "--backpressure-response",
    "--http1-buffer-size",
    "--http1-header-read-timeout",
    "--http1-keep-alive",
    "--no-http1-keep-alive",
    "--http1-pipeline-flush",
    "--no-http1-pipeline-flush",
    "--http2-adaptive-window",
    "--no-http2-adaptive-window",
    "--http2-initial-connection-window-size",
    "--http2-initial-stream-window-size",
    "--http2-keep-alive-interval",
    "--http2-keep-alive-timeout",
    "--http2-max-concurrent-streams",
    "--http2-max-frame-size",
    "--http2-max-headers-size",
    "--http2-max-send-buffer-size",
    "--ssl-certificate",
    "--ssl-certfile",
    "--ssl-keyfile",
    "--ssl-keyfile-password",
    "--ssl-protocol-min",
    "--ssl-ciphers",
    "--ssl-ca",
    "--ssl-crl",
    "--ssl-client-verify",
    "--no-ssl-client-verify",
    "--create-self-signed-cert",
    "--granian-log",
    "--granian-no-log",
    "--granian-log-level",
    "--granian-access-log",
    "--access-log",
    "--granian-no-access-log",
    "--no-access-log",
    "--granian-access-log-fmt",
    "--access-log-fmt",
    "--log-config",
    "--respawn-failed-workers",
    "--no-respawn-failed-workers",
    "--respawn-interval",
    "--workers-lifetime",
    "--workers-kill-timeout",
    "--workers-max-rss",
    "--rss-sample-interval",
    "--rss-samples",
    "--reload",
    "--no-reload",
    "-r",
    "--reload-paths",
    "-R",
    "--reload-dir",
    "--reload-include",
    "-I",
    "--reload-exclude",
    "-E",
    "--reload-ignore-dirs",
    "--reload-ignore-patterns",
    "--reload-ignore-paths",
    "--reload-tick",
    "--reload-ignore-worker-failure",
    "--no-reload-ignore-worker-failure",
    "--static-path-route",
    "--static-path-mount",
    "--static-path-dir-to-file",
    "--static-path-expires",
    "--metrics",
    "--no-metrics",
    "--metrics-scrape-interval",
    "--metrics-address",
    "--metrics-port",
    "--process-name",
    "--pid-file",
    "--working-dir",
    "--env-files",
}
REMOVED_RUN_OPTIONS = {
    "--task-impl",
    "--blocking-threads",
    "--blocking-threads-idle-timeout",
    "--in-subprocess",
    "--no-subprocess",
    "--use-litestar-logger",
    "--no-litestar-logger",
    "--threads",
    "--threading-mode",
    "--log-access",
    "--log-access-format",
    "--log-access-fmt",
    "--proxy-headers",
    "--forwarded-allow-ips",
}


def test_litestar_run_cli_options() -> None:
    """Verify expected litestar run flags are present and retired flags are absent."""
    options = {option for parameter in run_command.params for option in (*parameter.opts, *parameter.secondary_opts)}
    assert options >= EXPECTED_RUN_OPTIONS
    assert REMOVED_RUN_OPTIONS.isdisjoint(options)


def test_litestar_run_cli_defaults_and_envvars() -> None:
    """Verify Granian 3.0 option choices, defaults, and envvar bindings on litestar run."""
    params_by_name = {parameter.name: parameter for parameter in run_command.params}
    assert list(cast("click.Choice[str]", params_by_name["py_runtime"].type).choices) == [
        "asyncio",
        "trio",
        "tonio",
        "tonio-colored",
    ]
    assert params_by_name["py_runtime"].envvar == "GRANIAN_PY_RUNTIME"
    assert params_by_name["py_runtime_threads"].envvar == "GRANIAN_PY_RUNTIME_THREADS"
    assert params_by_name["py_runtime_threads"].default == 1
    assert params_by_name["backpressure_timeout"].envvar == "GRANIAN_BACKPRESSURE_TIMEOUT"
    assert params_by_name["backpressure_timeout"].default == 1000
    assert params_by_name["backpressure_response"].envvar == "GRANIAN_BACKPRESSURE_RESPONSE"
    assert params_by_name["backpressure_response"].default == "503"
    assert list(cast("click.Choice[str]", params_by_name["backpressure_response"].type).choices) == [
        "429",
        "503",
        "524",
    ]
    assert params_by_name["ssl_ciphers"].envvar == "GRANIAN_SSL_CIPHERS"
    assert params_by_name["ssl_ciphers"].multiple is True
    assert params_by_name["quiet_console"].envvar == "LITESTAR_QUIET_CONSOLE"
    assert "zuvloop" in cast("click.Choice[str]", params_by_name["loop"].type).choices
    assert params_by_name["host"].envvar == ["LITESTAR_HOST", "GRANIAN_HOST"]
    assert params_by_name["port"].envvar == ["LITESTAR_PORT", "GRANIAN_PORT"]
    assert params_by_name["wc"].envvar == ["LITESTAR_WEB_CONCURRENCY", "WEB_CONCURRENCY", "GRANIAN_WORKERS"]
    assert params_by_name["uds"].envvar == ["LITESTAR_UNIX_DOMAIN_SOCKET", "GRANIAN_UDS"]
    assert params_by_name["fd"].envvar == "LITESTAR_FILE_DESCRIPTOR"
    assert params_by_name["reload"].envvar == ["LITESTAR_RELOAD", "GRANIAN_RELOAD"]
    assert params_by_name["reload_paths"].envvar == ["LITESTAR_RELOAD_DIRS", "GRANIAN_RELOAD_PATHS"]
    assert params_by_name["reload_include"].envvar == "LITESTAR_RELOAD_INCLUDES"
    assert params_by_name["reload_exclude"].envvar == "LITESTAR_RELOAD_EXCLUDES"
    assert params_by_name["ssl_certificate"].envvar == ["LITESTAR_SSL_CERT_PATH", "GRANIAN_SSL_CERTIFICATE"]
    assert params_by_name["ssl_keyfile"].envvar == ["LITESTAR_SSL_KEY_PATH", "GRANIAN_SSL_KEYFILE"]
    assert params_by_name["ssl_client_verify"].envvar == ["LITESTAR_SSL_CLIENT_VERIFY", "GRANIAN_SSL_CLIENT_VERIFY"]
    assert params_by_name["create_self_signed_cert"].envvar == "LITESTAR_CREATE_SELF_SIGNED_CERT"
    assert params_by_name["log_access_enabled"].envvar == "GRANIAN_LOG_ACCESS_ENABLED"
    assert params_by_name["log_access_fmt"].envvar == "GRANIAN_LOG_ACCESS_FMT"
    assert params_by_name["workers_kill_timeout"].default == 5
    assert params_by_name["workers_kill_timeout"].envvar == "GRANIAN_WORKERS_KILL_TIMEOUT"


@pytest.mark.parametrize(
    "retired_envvar",
    [
        "GRANIAN_FILE_DESCRIPTOR",
        "GRANIAN_RELOAD_INCLUDE",
        "GRANIAN_RELOAD_EXCLUDE",
        "GRANIAN_IN_SUBPROCESS",
        "GRANIAN_USE_LITESTAR_LOGGER",
    ],
)
def test_litestar_run_cli_retired_envvars_absent(retired_envvar: str) -> None:
    """Verify retired envvars from packs/litestar-granian.toml are not bound on litestar run."""
    assert retired_envvar not in _collect_run_envvars()


def test_build_granian_command_dispatch_and_masking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify command dispatch, working-dir forwarding, and env masking."""
    monkeypatch.delenv("PYTHONPATH", raising=False)
    monkeypatch.setenv("GRANIAN_BLOCKING_THREADS", "4")
    monkeypatch.setenv("GRANIAN_WORKERS_KILL_TIMEOUT", "12")
    env = LitestarEnv(app_path="app:app", app=Litestar(route_handlers=[]), cwd=tmp_path)

    default_cmd = granian_command.build_granian_command(
        env,
        {"http": HTTPModes.http2, "ws_enabled": True, "workers_kill_timeout": 12},
        free_threaded=False,
    )
    try:
        assert default_cmd.argv[1:3] == ["-m", "granian"]
        assert "--interface=asgi" in default_cmd.argv
        assert "--http=2" in default_cmd.argv
        assert "--ws" in default_cmd.argv
        assert "--workers-kill-timeout=12" in default_cmd.argv
        assert f"--working-dir={tmp_path.resolve()}" in default_cmd.argv
        assert default_cmd.environment == {"GRANIAN_BLOCKING_THREADS": None}
        assert default_cmd.pass_fds == ()
    finally:
        default_cmd.cleanup()

    ft_cmd = granian_command.build_granian_command(env, {"workers_kill_timeout": 12}, free_threaded=True)
    try:
        assert not any(arg.startswith("--workers-kill-timeout") for arg in ft_cmd.argv)
        assert ft_cmd.environment["GRANIAN_WORKERS_KILL_TIMEOUT"] is None
        assert ft_cmd.environment["GRANIAN_BLOCKING_THREADS"] is None
    finally:
        ft_cmd.cleanup()

    other_dir = tmp_path / "run_cwd"
    other_dir.mkdir()
    split_dir_cmd = granian_command.build_granian_command(env, {"working_dir": other_dir}, free_threaded=False)
    try:
        assert f"--working-dir={other_dir.resolve()}" in split_dir_cmd.argv
        assert split_dir_cmd.environment["PYTHONPATH"] == str(tmp_path.resolve())
    finally:
        split_dir_cmd.cleanup()

    fd_cmd = granian_command.build_granian_command(env, {"fd": 7}, free_threaded=False)
    try:
        assert fd_cmd.argv[1:3] == ["-m", "litestar_granian._runner"]
        assert fd_cmd.environment["LITESTAR_GRANIAN_FILE_DESCRIPTOR"] == "7"
        assert fd_cmd.pass_fds == (7,)
    finally:
        fd_cmd.cleanup()

    include_cmd = granian_command.build_granian_command(env, {"reload_include": ("*.py",)}, free_threaded=False)
    try:
        assert include_cmd.argv[1:3] == ["-m", "litestar_granian._runner"]
        assert include_cmd.environment["LITESTAR_GRANIAN_RELOAD_INCLUDES"] == '["*.py"]'
    finally:
        include_cmd.cleanup()

    exclude_cmd = granian_command.build_granian_command(env, {"reload_exclude": ("tests/*",)}, free_threaded=False)
    try:
        assert exclude_cmd.argv[1:3] == ["-m", "litestar_granian._runner"]
        assert exclude_cmd.environment["LITESTAR_GRANIAN_RELOAD_EXCLUDES"] == '["tests/*"]'
    finally:
        exclude_cmd.cleanup()


def _plain_cli_output(output: str) -> str:
    """Strip ANSI escape codes, rich-click box borders, and repeated whitespace."""
    return " ".join(click.unstyle(output).replace("│", " ").split())


def test_litestar_run_cli_rejects_invalid_free_threaded_and_tls_options(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify public litestar run CLI rejects unsupported free-threaded flags and TLS 1.2-only ciphers."""
    _write_minimal_app(tmp_path)
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    cert.write_text("cert", encoding="utf-8")
    key.write_text("key", encoding="utf-8")
    runner = CliRunner()
    plain_env = {"NO_COLOR": "1", "FORCE_COLOR": "0", "TERM": "dumb", "COLUMNS": "200"}

    monkeypatch.setattr(granian_litestar_cli, "is_free_threaded_build", lambda: True)
    reload_res = runner.invoke(
        litestar_group,
        ["--app-dir", str(tmp_path), "--app", "app:app", "run", "--reload"],
        env=plain_env,
    )
    assert reload_res.exit_code == 2
    assert "--reload is not supported on free-threaded Python" in _plain_cli_output(reload_res.output)

    rss_res = runner.invoke(
        litestar_group,
        ["--app-dir", str(tmp_path), "--app", "app:app", "run", "--workers-max-rss", "256"],
        env=plain_env,
    )
    assert rss_res.exit_code == 2
    assert "--workers-max-rss is not supported on free-threaded Python" in _plain_cli_output(rss_res.output)

    monkeypatch.setattr(granian_litestar_cli, "is_free_threaded_build", lambda: False)
    tls_res = runner.invoke(
        litestar_group,
        [
            "--app-dir",
            str(tmp_path),
            "--app",
            "app:app",
            "run",
            "--ssl-certificate",
            str(cert),
            "--ssl-keyfile",
            str(key),
            "--ssl-protocol-min",
            "tls1.3",
            "--ssl-ciphers",
            "TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384",
        ],
        env=plain_env,
    )
    assert tls_res.exit_code == 2
    assert "at least one TLS 1.3 cipher suite" in _plain_cli_output(tls_res.output)


def test_granian_constants_settings_and_programmatic_servers() -> None:
    """Verify Granian 3.0 constants, HTTP defaults, removals, and server classes."""
    assert not hasattr(granian_constants, "TaskImpl")
    assert not hasattr(granian_embed, "Server")
    assert HTTPModes.auto.value == "auto"
    assert HTTPModes.http1.value == "1"
    assert HTTPModes.http2.value == "2"
    assert Interfaces.ASGI.value == "asgi"
    assert Interfaces.ASGINL.value == "asginl"
    assert Interfaces.RSGI.value == "rsgi"
    assert Interfaces.WSGI.value == "wsgi"
    assert Loops.zuvloop.value == "zuvloop"
    assert PyRuntimes.asyncio.value == "asyncio"
    assert PyRuntimes.trio.value == "trio"
    assert PyRuntimes.tonio.value == "tonio"
    assert PyRuntimes.tonio_colored.value == "tonio-colored"
    assert RuntimeModes.auto.value == "auto"
    assert RuntimeModes.mt.value == "mt"
    assert RuntimeModes.st.value == "st"
    assert SSLProtocols.tls12.value == "tls1.2"
    assert SSLProtocols.tls13.value == "tls1.3"
    assert SSLCipherSuites.tls13_aes_256_gcm_sha384.is_tls13 is True
    assert LogLevels.info.value == "info"
    assert DEFAULT_ACCESSLOG_FMT == '[%(time)s] %(addr)s - "%(method)s %(path)s %(protocol)s" %(status)d %(dt_ms).3f'
    assert HTTP1Settings.max_buffer_size == 417792
    assert HTTP1Settings.header_read_timeout == 30000
    assert HTTP1Settings.keep_alive is True
    assert HTTP1Settings.pipeline_flush is False
    assert HTTP2Settings.adaptive_window is False
    assert HTTP2Settings.initial_connection_window_size == 1048576
    assert HTTP2Settings.initial_stream_window_size == 1048576
    assert HTTP2Settings.keep_alive_interval is None
    assert HTTP2Settings.keep_alive_timeout == 20
    assert HTTP2Settings.max_concurrent_streams == 200
    assert HTTP2Settings.max_frame_size == 16384
    assert HTTP2Settings.max_headers_size == 16777216
    assert HTTP2Settings.max_send_buffer_size == 409600

    server = Granian(
        target="dummy.app:app",
        address="127.0.0.1",
        port=8000,
        interface=Interfaces.ASGI,
        workers=1,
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
        ssl_ciphers=[SSLCipherSuites.tls13_aes_256_gcm_sha384],
        metrics_enabled=False,
    )
    assert (server.bind_addr, server.bind_port, server.backlog, server.interface) == (
        "127.0.0.1",
        8000,
        1024,
        Interfaces.ASGI,
    )

    embedded = AsyncioEmbeddedServer(
        target=Litestar(route_handlers=[]),
        address="127.0.0.1",
        port=8000,
        interface=Interfaces.ASGI,
        runtime_threads=1,
        http=HTTPModes.auto,
        websockets=True,
    )
    assert (embedded.bind_addr, embedded.bind_port, embedded.backlog, embedded.interface) == (
        "127.0.0.1",
        8000,
        128,
        Interfaces.ASGI,
    )


def test_granian_proxy_headers_contract() -> None:
    """Verify proxy header wrappers rewrite client host and scheme for trusted proxies."""
    proxies_mod: Any = proxies
    asgi_wrapper = cast("Callable[..., Any]", proxies_mod.wrap_asgi_with_proxy_headers)
    assert callable(proxies_mod.wrap_wsgi_with_proxy_headers)

    @get("/proxy-info")
    async def proxy_info(request: Request[Any, Any, Any]) -> dict[str, str | None]:
        return {
            "client": request.client.host if request.client else None,
            "scheme": request.scope["scheme"],
        }

    app = Litestar(route_handlers=[proxy_info], middleware=[partial(asgi_wrapper, trusted_hosts=["*"])])
    with TestClient(app=app) as client:
        response = client.get(
            "/proxy-info",
            headers={"x-forwarded-for": "198.51.100.7", "x-forwarded-proto": "https"},
        )
        assert response.status_code == 200
        assert response.json() == {"client": "198.51.100.7", "scheme": "https"}


def test_standalone_granian_cli_contract() -> None:
    """Verify standalone granian options that differ from litestar run."""
    options = {option for parameter in granian_cli.params for option in (*parameter.opts, *parameter.secondary_opts)}
    expected_standalone_options = {
        "--interface",
        "--factory",
        "--no-factory",
        "--log",
        "--no-log",
        "--log-level",
        "--access-log",
        "--no-access-log",
        "--access-log-fmt",
        "--blocking-threads",
        "--blocking-threads-idle-timeout",
        "--runtime-threads",
        "--runtime-blocking-threads",
        "--runtime-mode",
        "--py-runtime",
        "--py-runtime-threads",
        "--backpressure-timeout",
        "--backpressure-response",
        "--ssl-certificate",
        "--ssl-keyfile",
        "--ssl-ciphers",
    }
    assert expected_standalone_options <= options


def test_logging_bridge_serialization_and_filtering() -> None:
    """Verify formatter serialization detaches converting containers and honors propagate=False."""
    isolated_logger = logging.getLogger("test_litestar_granian_converting")
    isolated_logger.propagate = False
    null_handler = logging.NullHandler()
    handler = logging.StreamHandler()
    handler.setFormatter(
        _MetadataFormatter(
            metadata=logging.config.ConvertingDict({"env": "prod"}),
            tags=logging.config.ConvertingList(["api", "edge"]),
            pair=logging.config.ConvertingTuple(("v1", "http")),
        )
    )
    isolated_logger.addHandler(null_handler)
    isolated_logger.addHandler(handler)
    try:
        config = build_logging_config(None, logger=isolated_logger)
        assert config is not None
        assert config.get("version") == 1
        assert {"generic", "access"} <= set(config["formatters"])
        reconstructed = cast(
            "_MetadataFormatter",
            load_serialized_formatter(config["formatters"]["generic"]["payload"]),
        )
        record = logging.LogRecord("test", logging.INFO, __file__, 1, "hello", (), None)
        assert reconstructed.format(record) == "prod::api,edge::v1:http::INFO: hello"
        assert type(reconstructed.metadata) is dict
        assert type(reconstructed.tags) is list
        assert type(reconstructed.pair) is tuple
    finally:
        isolated_logger.removeHandler(null_handler)
        isolated_logger.removeHandler(handler)

    no_propagate = LoggingConfig(
        formatters={"root_fmt": {"format": "ROOT: %(message)s"}},
        handlers={"root_handler": {"class": "logging.StreamHandler", "formatter": "root_fmt"}},
        loggers={"litestar": {"handlers": [], "level": "INFO", "propagate": False}},
        root={"handlers": ["root_handler"], "level": "INFO"},
    )
    assert build_logging_config(no_propagate, logger=isolated_logger) is None


def test_static_provider_discovery_contract(tmp_path: Path) -> None:
    """Verify static provider placement resolution and explicit CLI mount precedence."""
    static_dir = tmp_path / "dist"
    static_dir.mkdir()
    (static_dir / "app.js").write_text("console.log('ok');", encoding="utf-8")

    native_provider = _DummyStaticProvider(
        _DummyStaticConfig(
            mounts=(_DummyStaticMount(route="/static", directory=static_dir, directory_index="index.html"),),
            placement="native",
        )
    )
    app_native = Litestar(route_handlers=[], plugins=[GranianPlugin(static="auto"), native_provider])
    assert granian_static.resolve_static_mounts(app_native, static_mode="off") is None

    resolved_native = granian_static.resolve_static_mounts(app_native, static_mode="auto")
    assert resolved_native is not None
    assert (resolved_native.routes, resolved_native.mounts, resolved_native.directory_index) == (
        ("/static",),
        (static_dir.resolve(),),
        "index.html",
    )

    explicit = granian_static.resolve_static_mounts(
        app_native,
        static_mode="off",
        explicit_routes=("/assets",),
        explicit_mounts=(static_dir,),
        explicit_directory_index=None,
    )
    assert explicit is not None
    assert (explicit.routes, explicit.mounts, explicit.directory_index) == (
        ("/assets",),
        (static_dir.resolve(),),
        None,
    )

    asgi_provider = _DummyStaticProvider(
        _DummyStaticConfig(
            mounts=(_DummyStaticMount(route="/static", directory=static_dir),),
            placement="asgi",
            reason="dev server active",
        )
    )
    app_asgi = Litestar(route_handlers=[], plugins=[GranianPlugin(static="auto"), asgi_provider])
    assert granian_static.resolve_static_mounts(app_asgi, static_mode="auto") is None


@pytest.mark.parametrize("bad_index", [".", "..", "sub/index.html", "sub\\index.html"])
def test_static_provider_rejects_invalid_directory_index(tmp_path: Path, bad_index: str) -> None:
    """Verify static provider validation rejects dot and path-separated directory_index values."""
    static_dir = tmp_path / "dist"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("ok", encoding="utf-8")

    provider = _DummyStaticProvider(
        _DummyStaticConfig(
            mounts=(_DummyStaticMount(route="/static", directory=static_dir, directory_index=bad_index),),
            placement="native",
        )
    )
    app = Litestar(route_handlers=[], plugins=[GranianPlugin(static="auto"), provider])
    assert granian_static.resolve_static_mounts(app, static_mode="auto") is None


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signal semantics")
def test_supervisor_forwards_to_pid_and_kills_group(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify POSIX supervisor sends graceful signals via os.kill and escalates via os.killpg through run()."""
    sent_pid: list[tuple[int, int]] = []
    sent_group: list[tuple[int, int]] = []
    sup = granian_supervisor.GranianSupervisor(["granian"], kill_timeout=5.0, platform="linux")

    class _FakeProcess:
        pid = 4242

        def poll(self) -> int | None:
            return None

        def wait(self, timeout: float | None = None) -> int:
            _ = timeout
            sup.forward(signal.SIGHUP)
            sup.forward(signal.SIGTERM)
            sup.forward(signal.SIGTERM)
            return 0

    def _record_pid(pid: int, sig: int) -> None:
        sent_pid.append((pid, sig))

    def _record_group(pgid: int, sig: int) -> None:
        sent_group.append((pgid, sig))

    def _fake_popen(*args: Any, **kwargs: Any) -> _FakeProcess:
        _ = (args, kwargs)
        return _FakeProcess()

    monkeypatch.setattr(os, "kill", _record_pid)
    monkeypatch.setattr(os, "killpg", _record_group)
    monkeypatch.setattr(subprocess, "Popen", _fake_popen)

    assert sup.run() == 0
    assert sent_pid == [(4242, signal.SIGHUP), (4242, signal.SIGTERM)]
    assert sent_group == [(4242, signal.SIGKILL)]
