import importlib
import importlib.metadata
import inspect
import warnings
from enum import Enum
from pathlib import Path
from typing import Any, cast

import litestar_vite
import litestar_vite.codegen
import litestar_vite.inertia
import litestar_vite.ipc
import litestar_vite.scaffolding
import msgspec
import pytest
from litestar import Litestar, MediaType, get
from litestar.config.csrf import CSRFConfig
from litestar.enums import HttpMethod, ScopeType
from litestar.exceptions import NotFoundException, ValidationException
from litestar.middleware import ASGIMiddleware, DefineMiddleware
from litestar.testing import RequestFactory
from litestar_vite import (
    ComponentResponse,
    DeployConfig,
    ExternalDevServer,
    FragmentEngine,
    HTMLEntryResolutionError,
    InertiaConfig,
    InertiaSSRConfig,
    PathConfig,
    RuntimeConfig,
    StaticPlacement,
    StaticServerConfig,
    StaticServerMount,
    TauriConfig,
    TypeGenConfig,
    ViteAssetLoader,
    ViteConfig,
    VitePlugin,
    render_fragment,
)
from litestar_vite.cli import vite_group
from litestar_vite.codegen import (
    RouteNameCollisionError,
    export_asyncapi,
    find_asyncapi_plugin,
    generate_routes_json,
    generate_routes_ts,
    normalize_asyncapi_document,
    resolve_asyncapi_document,
)
from litestar_vite.config import (
    InertiaTypeGenConfig,
    LoggingConfig,
    PaginationContainer,
    SPAConfig,
    detect_runtime,
    detect_runtime_marker,
)
from litestar_vite.doctor import ViteDoctor
from litestar_vite.fragments import vite_fragment
from litestar_vite.handler._routing import request_accepts_html, spa_cache_key_builder
from litestar_vite.html_transform import (
    escape_json_for_html,
    extract_asset_crossorigin_modes,
    inject_inertia_ssr_tags,
    transform_asset_urls,
)
from litestar_vite.inertia import (
    InertiaMiddleware,
    InertiaRequest,
    PrecognitionResponse,
    always,
    clear_history,
    defer,
    error,
    except_,
    exception_to_http_response,
    flash,
    lazy,
    merge,
    normalize_validation_errors,
    once,
    only,
    optional,
    precognition,
    scroll_props,
    share,
)
from litestar_vite.ipc import (
    BaseIPCTransport,
    CircuitState,
    SSRCircuitBreaker,
    StdioIPCTransport,
    TCPStreamIPCTransport,
    WasmIPCTransport,
    is_wasm_available,
    resolve_ssr_transport,
)
from litestar_vite.plugin import (
    ProxyHeadersMiddleware,
    SSRProxyMiddleware,
    StaticFilesConfig,
    ViteProxyMiddleware,
    create_ssr_http_proxy_handler,
    create_vite_hmr_handler,
)
from litestar_vite.plugin._static import BLOCKED_STATIC_METADATA_FILES, is_blocked_static_metadata_path
from litestar_vite.plugin._utils import static_not_found_handler
from litestar_vite.scaffolding import FrameworkTemplate, TemplateContext, generate_project, get_available_templates
from litestar_vite.scaffolding.templates import FrameworkType, get_template
from litestar_vite.utils import find_node_modules_dirs, find_workspace_search_dirs


def test_litestar_vite_config_and_extras_contract() -> None:
    """Verify ViteConfig family defaults, mode aliases, extras, and nodeenv deprecation."""
    config = ViteConfig()
    assert config.mode == "template"
    assert config.enabled is None
    assert config.static_props == {}
    assert config.dev_mode is False
    assert config.exclude_static_from_auth is True
    assert config.include_root_spa_paths is False
    assert config.tauri is None
    assert isinstance(config.deploy, DeployConfig)
    assert config.deploy.enabled is False

    assert TauriConfig().conf_path == "src-tauri/tauri.conf.json"
    assert TauriConfig().frontend_dist == "native-dist"
    assert TauriConfig().public_dir is None

    path_cfg = PathConfig()
    assert path_cfg.bundle_dir == Path("public")
    assert path_cfg.resource_dir == Path("src")
    assert path_cfg.static_dir == Path("src/public")
    assert path_cfg.manifest_name == "manifest.json"
    assert path_cfg.hot_file == "hot"
    assert path_cfg.asset_url == "/static/"

    runtime_cfg = RuntimeConfig()
    assert runtime_cfg.host == "127.0.0.1"
    assert runtime_cfg.port == 5173
    assert runtime_cfg.protocol == "http"
    assert runtime_cfg.executor == "node"
    assert runtime_cfg.provisioning_mode == "auto"
    assert runtime_cfg.detect_nodeenv is False
    assert runtime_cfg.ssr_transport == "auto"
    assert runtime_cfg.wasm_memory_limit == 128 * 1024 * 1024
    assert runtime_cfg.wasm_max_stack_size == 1024 * 1024
    assert runtime_cfg.wasm_time_limit is None
    assert runtime_cfg.link_preload_headers is True
    assert runtime_cfg.early_hints is False
    assert runtime_cfg.immutable_cache_headers is True
    assert callable(detect_runtime)
    assert callable(detect_runtime_marker)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        RuntimeConfig(detect_nodeenv=True)
        RuntimeConfig(provisioning_mode="nodeenv")
    assert sum(1 for item in caught if issubclass(item.category, DeprecationWarning)) == 2

    assert SPAConfig().inject_csrf is True
    assert SPAConfig().csrf_var_name == "__LITESTAR_CSRF__"
    assert LoggingConfig().show_paths_absolute is False

    deploy_cfg = DeployConfig()
    assert deploy_cfg.enabled is True
    assert deploy_cfg.include_manifest is False
    assert deploy_cfg.delete_orphaned is False
    assert deploy_cfg.include_sourcemaps is False
    overridden = deploy_cfg.with_overrides(
        storage_backend="s3://bucket/assets",
        delete_orphaned=True,
        include_sourcemaps=True,
        asset_url="https://cdn.example.com/",
    )
    assert overridden.storage_backend == "s3://bucket/assets"
    assert overridden.delete_orphaned is True
    assert overridden.include_sourcemaps is True

    typegen_cfg = TypeGenConfig(only_routes=("users:list",), exclude_routes=("admin:*",))
    assert typegen_cfg.generate_sdk is True
    assert typegen_cfg.generate_zod is False
    assert typegen_cfg.generate_routes is True
    assert typegen_cfg.generate_schemas is True
    assert typegen_cfg.generate_page_props is True
    assert typegen_cfg.generate_channels is True
    assert typegen_cfg.only_routes == ("users:list",)
    assert typegen_cfg.exclude_routes == ("admin:*",)

    requires = importlib.metadata.requires("litestar-vite") or []
    for extra in ("cli", "node", "bun", "deno", "wasm", "asyncapi", "jinja", "http2", "nodeenv"):
        assert any(f"extra == '{extra}'" in req for req in requires)
    assert any("click" in req and "extra == 'cli'" in req for req in requires)

    assert ViteConfig(mode="htmx").mode == "template"
    assert ViteConfig(mode="inertia").mode == "hybrid"
    assert ViteConfig(mode="ssr").mode == "framework"
    assert ViteConfig(mode="ssg").mode == "framework"
    ext = ExternalDevServer(target="http://127.0.0.1:3000")
    assert ViteConfig(mode="external", runtime=RuntimeConfig(external_dev_server=ext)).mode == "framework"


def test_litestar_vite_exports_and_pagination_protocol() -> None:
    """Verify public exports and structural PaginationContainer protocol."""
    expected_top = {
        "ComponentResponse",
        "DeployConfig",
        "ExternalDevServer",
        "FragmentEngine",
        "HTMLEntryResolutionError",
        "InertiaConfig",
        "InertiaSSRConfig",
        "PathConfig",
        "RuntimeConfig",
        "StaticPlacement",
        "StaticServerConfig",
        "StaticServerMount",
        "TauriConfig",
        "TypeGenConfig",
        "ViteAssetLoader",
        "ViteConfig",
        "VitePlugin",
        "render_fragment",
    }
    assert expected_top.issubset(set(litestar_vite.__all__))
    assert "RouteNameCollisionError" in litestar_vite.codegen.__all__
    assert issubclass(RouteNameCollisionError, ValueError)

    class Item(msgspec.Struct, rename="camel"):
        item_id: int

    class OffsetPage(msgspec.Struct):
        items: list[Item]
        limit: int
        offset: int
        total: int

    assert isinstance(OffsetPage(items=[Item(item_id=1)], limit=10, offset=0, total=1), PaginationContainer)


def test_litestar_vite_inertia_and_precognition_contract() -> None:
    """Verify Inertia config, helpers, IPC SSR, circuit breaker, and validation normalization."""
    expected_inertia = {
        "InertiaBack",
        "InertiaConfig",
        "InertiaExternalRedirect",
        "InertiaMiddleware",
        "InertiaRedirect",
        "InertiaRequest",
        "InertiaResponse",
        "PrecognitionResponse",
        "always",
        "clear_history",
        "defer",
        "error",
        "except_",
        "exception_to_http_response",
        "flash",
        "lazy",
        "merge",
        "normalize_validation_errors",
        "once",
        "only",
        "optional",
        "precognition",
        "scroll_props",
        "share",
    }
    assert expected_inertia.issubset(set(litestar_vite.inertia.__all__))

    assert defer("stats", lambda: {"count": 1}, group="analytics").once().group == "analytics"
    assert merge("items", [1, 2], strategy="append", match_on="id").strategy == "append"
    assert merge("cfg", {"a": 1}, strategy="deep").strategy == "deep"
    assert always("auth", {"ok": True}).key == "auth"
    assert once("settings", {"theme": "dark"}).key == "settings"
    assert optional("comments", list).key == "comments"
    assert lazy("export", lambda: "csv").key == "export"
    assert scroll_props(page_name="page", current_page=1, next_page=2).next_page == 2
    assert only("a") is not None
    assert except_("b") is not None
    assert callable(flash)
    assert callable(share)
    assert callable(error)
    assert callable(clear_history)
    assert callable(precognition)
    for attr in (
        "is_inertia",
        "inertia_enabled",
        "inertia_version",
        "is_partial_render",
        "partial_keys",
        "partial_except_keys",
        "except_once_props_keys",
        "reset_keys",
        "error_bag",
        "merge_intent",
        "is_precognition",
        "precognition_validate_only",
    ):
        assert hasattr(InertiaRequest, attr)

    inertia_cfg = InertiaConfig()
    assert inertia_cfg.use_script_element is True
    assert inertia_cfg.encrypt_history is False
    assert inertia_cfg.precognition is False
    assert InertiaTypeGenConfig().include_default_auth is True
    assert InertiaTypeGenConfig().include_default_flash is True

    ssr = InertiaSSRConfig()
    assert ssr.enabled is True
    assert ssr.fallback_to_client is True
    assert ssr.circuit_breaker_enabled is True
    assert not hasattr(ssr, "url")

    response = PrecognitionResponse()
    assert response.status_code == 204
    assert response.headers["Precognition-Success"] == "true"

    class ErrCode(Enum):
        INVALID = "invalid"

    exc = ValidationException(extra=[{"key": "items[0].name", "message": "required", "code": ErrCode.INVALID}])
    normalized = normalize_validation_errors(exc)
    assert normalized["errors"] == {"items.0.name": ["required"]}

    expected_ipc = {
        "BaseIPCTransport",
        "CircuitBreakerOpenError",
        "CircuitState",
        "IPCError",
        "IPCRequest",
        "IPCResponse",
        "IPCTimeoutError",
        "IPCWorkerCrashError",
        "SSRCircuitBreaker",
        "StdioIPCTransport",
        "TCPStreamIPCTransport",
        "WasmIPCTransport",
        "is_wasm_available",
        "resolve_ssr_transport",
    }
    assert expected_ipc.issubset(set(litestar_vite.ipc.__all__))
    assert isinstance(StdioIPCTransport(command=["node", "ssr.js"]), BaseIPCTransport)
    assert isinstance(TCPStreamIPCTransport(), BaseIPCTransport)
    assert inspect.isclass(WasmIPCTransport)
    assert callable(is_wasm_available)
    assert callable(resolve_ssr_transport)

    breaker = SSRCircuitBreaker(failure_threshold=2, reset_timeout=15.0)
    breaker.record_failure()
    assert breaker.state is CircuitState.CLOSED
    breaker.record_failure()
    assert breaker.state == CircuitState.OPEN  # type: ignore[comparison-overlap]
    breaker.record_success()
    assert breaker.state is CircuitState.CLOSED

    shell = "<html><head><!--inertia-head--></head><body><!--inertia-body--></body></html>"
    injected = inject_inertia_ssr_tags(shell, head=["<title>T</title>"], body="<div id='app'>B</div>")
    assert "<title>T</title>" in injected
    assert "<div id='app'>B</div>" in injected
    directives = inject_inertia_ssr_tags(
        "<html><head>@inertiaHead</head><body>@inertia</body></html>",
        head=["<meta name='x' content='1'>"],
        body="<div>D</div>",
    )
    assert "<meta name='x' content='1'>" in directives
    assert "<div>D</div>" in directives


@pytest.mark.parametrize(
    ("middleware_cls", "expected_scopes"),
    [
        (InertiaMiddleware, (ScopeType.HTTP,)),
        (ProxyHeadersMiddleware, (ScopeType.HTTP, ScopeType.WEBSOCKET, ScopeType.ASGI)),
        (ViteProxyMiddleware, (ScopeType.HTTP, ScopeType.ASGI)),
        (SSRProxyMiddleware, (ScopeType.HTTP, ScopeType.ASGI)),
    ],
)
def test_litestar_vite_asgi_middleware_contract(
    middleware_cls: type[ASGIMiddleware],
    expected_scopes: tuple[ScopeType, ...],
) -> None:
    """Verify middlewares subclass ASGIMiddleware without an app constructor parameter."""
    assert issubclass(middleware_cls, ASGIMiddleware)
    assert middleware_cls.scopes == expected_scopes
    assert "app" not in inspect.signature(middleware_cls.__init__).parameters


def test_litestar_vite_plugin_proxy_and_spa_negotiation(tmp_path: Path) -> None:
    """Verify middleware instances, QUERY proxy support, 404 ownership, and Accept negotiation."""
    vite_cfg = ViteConfig(
        mode="spa",
        dev_mode=True,
        paths=PathConfig(root=tmp_path, bundle_dir=tmp_path / "public"),
        runtime=RuntimeConfig(trusted_proxies="127.0.0.1"),
        inertia=InertiaConfig(),
    )
    app = Litestar(route_handlers=[], plugins=[VitePlugin(config=vite_cfg)])
    assert any(isinstance(mw, ProxyHeadersMiddleware) for mw in app.middleware)
    assert any(isinstance(mw, ViteProxyMiddleware) for mw in app.middleware)
    assert any(isinstance(mw, InertiaMiddleware) for mw in app.middleware)
    assert not any(isinstance(mw, DefineMiddleware) for mw in app.middleware)
    assert NotFoundException not in cast("Any", app).exception_handlers

    static_miss = static_not_found_handler(
        RequestFactory(app=app).get("/static/missing.js"),
        NotFoundException(),
    )
    assert static_miss.status_code == 404
    assert static_miss.media_type == MediaType.TEXT
    assert static_miss.content == b""

    html_req = RequestFactory(app=app).get("/items", headers={"Accept": "text/html"})
    json_req = RequestFactory(app=app).get("/items", headers={"Accept": "application/json"})
    rejected_req = RequestFactory(app=app).get("/items", headers={"Accept": "text/html;q=0"})
    wildcard_req = RequestFactory(app=app).get("/items", headers={"Accept": "*/*"})
    assert request_accepts_html(html_req) is True
    assert request_accepts_html(json_req) is False
    assert request_accepts_html(rejected_req) is False
    assert request_accepts_html(wildcard_req) is True
    assert spa_cache_key_builder(html_req) != spa_cache_key_builder(json_req)

    proxy_mod = importlib.import_module("litestar_vite.plugin._proxy")
    body_methods: frozenset[str] = vars(proxy_mod)["_BODY_METHODS"]
    assert "QUERY" in body_methods
    assert callable(create_vite_hmr_handler)
    ssr_handler = create_ssr_http_proxy_handler(target="http://127.0.0.1:4321")
    query_method = getattr(HttpMethod, "QUERY", None)
    if query_method is not None:
        assert query_method in ssr_handler.http_methods


def test_litestar_vite_static_fragments_html_entry_and_masking(tmp_path: Path) -> None:
    """Verify static placement, metadata blocking, fragments, HTML entries, and 5xx masking."""
    bundle_dir = tmp_path / "public"
    bundle_dir.mkdir()
    (bundle_dir / "manifest.json").write_text("{}", encoding="utf-8")
    entry_file = bundle_dir / "widget.html"
    entry_file.write_text("<html><body>widget</body></html>", encoding="utf-8")

    cfg = ViteConfig(
        mode="spa",
        dev_mode=False,
        paths=PathConfig(root=tmp_path, bundle_dir=bundle_dir, asset_url="/static/"),
        runtime=RuntimeConfig(set_static_folders=True),
        exclude_static_from_auth=True,
    )
    plugin = VitePlugin(config=cfg, static_files_config=StaticFilesConfig(opt={"exclude_from_auth": True}))
    assert plugin.get_static_server_config().placement == StaticPlacement.ASGI

    assets_dir = bundle_dir / "assets"
    assets_dir.mkdir()
    (assets_dir / "main.1234.js").write_text("console.log(1);", encoding="utf-8")
    static_cfg = plugin.get_static_server_config()
    assert isinstance(static_cfg, StaticServerConfig)
    assert static_cfg.placement == StaticPlacement.NATIVE
    assert isinstance(static_cfg.mounts[0], StaticServerMount)
    assert static_cfg.mounts[0].route == "/static/assets"
    assert {"manifest.json", ".vite/manifest.json", ".litestar.json", "hot"}.issubset(BLOCKED_STATIC_METADATA_FILES)
    assert is_blocked_static_metadata_path(".litestar.json") is True
    assert is_blocked_static_metadata_path("assets/main.1234.js") is False

    app_inertia = Litestar(
        route_handlers=[],
        debug=False,
        plugins=[VitePlugin(config=ViteConfig(mode="hybrid", inertia=InertiaConfig()))],
    )
    req_inertia = RequestFactory(app=app_inertia).get("/", headers={"X-Inertia": "true"})
    masked = exception_to_http_response(req_inertia, RuntimeError("internal-secret"))
    assert masked.status_code == 500
    assert masked.content == {"status_code": 500, "message": "Internal Server Error"}

    loader = ViteAssetLoader(config=cfg)
    assert "widget" in loader.resolve_html_entry_sync("resources/widget.html", production_path=entry_file)
    with pytest.raises(HTMLEntryResolutionError):
        loader.resolve_html_entry_sync("resources/missing.html", production_path=bundle_dir / "missing.html")

    assert render_fragment is vite_fragment
    comp_resp = ComponentResponse("resources/components/Counter.tsx", props={"initial": 5}, mode="island")
    assert comp_resp.mode == "island"
    assert FragmentEngine(config=cfg, asset_loader=loader).get_component_css_urls("missing.tsx") == []


def test_litestar_vite_typegen_hoisting_preload_and_cli(tmp_path: Path) -> None:
    """Verify routes.ts, collisions, opt-in hidden routes, AsyncAPI 3.1, hoisting, preload, and CLI."""

    def make_first() -> Any:
        @get("/first")
        async def shared() -> dict[str, str]:
            return {"ok": "1"}

        return shared

    def make_second() -> Any:
        @get("/second")
        async def shared() -> dict[str, str]:
            return {"ok": "2"}

        return shared

    with pytest.raises(RouteNameCollisionError):
        generate_routes_json(Litestar(route_handlers=[make_first(), make_second()]))

    @get("/schemas", name="schemas:list")
    async def list_schemas() -> dict[str, str]:
        return {"ok": "schemas"}

    @get("/hidden-skip", name="hidden:skip", include_in_schema=False)
    async def hidden_skip() -> dict[str, str]:
        return {"ok": "skip"}

    @get("/hidden-opt", name="hidden_opt", include_in_schema=False, opt={"litestar_vite_route": "hidden_opt"})
    async def hidden_opt() -> dict[str, str]:
        return {"ok": "opt"}

    csrf_secret = "".join(("test", "-csrf-key"))
    app = Litestar(
        route_handlers=[list_schemas, hidden_skip, hidden_opt],
        csrf_config=CSRFConfig(secret=csrf_secret, cookie_name="custom_csrf", header_name="x-custom-csrf"),
    )
    routes_json = generate_routes_json(app)
    assert "schemas:list" in routes_json["routes"]
    assert "hidden:skip" not in routes_json["routes"]
    assert routes_json["routes"]["hidden_opt"]["openapi"] is False

    routes_ts = generate_routes_ts(app)
    assert 'export const CSRF_COOKIE_NAME = "custom_csrf";' in routes_ts
    assert 'export const CSRF_HEADER_NAME = "x-custom-csrf";' in routes_ts
    assert "export function createRoutes(" in routes_ts
    assert "</script>" not in escape_json_for_html('{"html":"</script>"}')
    assert normalize_asyncapi_document({})["asyncapi"] == "3.1.0"
    assert callable(export_asyncapi)
    assert callable(find_asyncapi_plugin)
    assert callable(resolve_asyncapi_document)

    ws_root = tmp_path / "monorepo"
    pkg_dir = ws_root / "apps" / "web"
    pkg_dir.mkdir(parents=True)
    (ws_root / "package.json").write_text('{"name": "root", "workspaces": ["apps/*"]}', encoding="utf-8")
    (ws_root / "node_modules").mkdir()
    assert ws_root.resolve() in find_workspace_search_dirs(pkg_dir)
    assert find_node_modules_dirs(pkg_dir) == ((ws_root / "node_modules").resolve(),)

    html = (
        '<html><head><link rel="stylesheet" href="/static/assets/app.css" crossorigin="use-credentials"></head></html>'
    )
    stylesheets, _ = extract_asset_crossorigin_modes(html)
    assert stylesheets.get("/static/assets/app.css") == "use-credentials"
    manifest: dict[str, Any] = {"static/assets/app.css": {"file": "assets/app-abc.css", "integrity": "sha384-test"}}
    transformed = transform_asset_urls(html, manifest, asset_url="/static/")
    assert transformed.count('crossorigin="use-credentials"') == 1
    assert 'integrity="sha384-test"' in transformed
    assert "html" in inspect.signature(ViteAssetLoader.render_preload_headers).parameters

    commands: dict[str, Any] = getattr(vite_group, "commands", {})
    assert {
        "init",
        "install",
        "update",
        "serve",
        "build",
        "deploy",
        "generate-types",
        "export-routes",
        "doctor",
        "status",
    }.issubset(commands.keys())
    for cmd_name in ("build", "serve"):
        target_param = next(param for param in commands[cmd_name].params if param.name == "target")
        assert tuple(target_param.type.choices) == ("web", "tauri")
    assert hasattr(ViteDoctor, "_check_tauri_target")


@pytest.mark.parametrize("spa_template", ["react", "react-router", "react-tanstack", "vue", "svelte", "angular"])
def test_litestar_vite_spa_scaffolds_preload_error_handler(spa_template: str) -> None:
    """Verify standalone SPA templates wire registerPreloadErrorHandler and registry count matches."""
    assert len(get_available_templates()) == 21
    assert len(FrameworkType) == 21
    assert isinstance(get_template(spa_template), FrameworkTemplate)
    assert inspect.isclass(TemplateContext)
    assert callable(generate_project)
    template_dir = Path(litestar_vite.scaffolding.__file__).parent.parent / "templates" / spa_template / "src"
    entrypoints = list(template_dir.glob("main.*"))
    assert entrypoints
    assert any("registerPreloadErrorHandler" in ep.read_text(encoding="utf-8") for ep in entrypoints)
