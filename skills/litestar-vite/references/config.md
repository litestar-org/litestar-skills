# litestar-vite — Config Reference

- [ViteConfig & Extras](#viteconfig--extras)
- [TauriConfig](#tauriconfig)
- [VitePlugin & Static Server Contract](#viteplugin--static-server-contract)
- [PathConfig](#pathconfig)
- [RuntimeConfig](#runtimeconfig)
- [SPAConfig & LoggingConfig](#spaconfig--loggingconfig)
- [TypeGenConfig](#typegenconfig)
- [InertiaConfig & InertiaSSRConfig](#inertiaconfig--inertiassrconfig)
- [DeployConfig](#deployconfig)
- [vite.config.ts Contract](#viteconfigts-contract)
- [Env Toggles](#env-toggles)

## ViteConfig & Extras

`ViteConfig` is the Python source of truth. `write_runtime_config_file` writes `.litestar.json` atomically (`0o600`, preserving `proxyToken` outside dev) and skips rewrites/`chmod` when unchanged (read-only container safe).

Requires Python `>=3.11` and Litestar `>=2.25.0` (Litestar 3.0 compatible). Extras: `cli` (`click`), `node` (`nodejs-wheel`), `bun` (`bun-wheel`), `deno` (`deno`), `wasm` (`quickjs`), `asyncapi` (`litestar-asyncapi`), `jinja` (`jinja2>=3.1.6`), `http2` (`h2`), and deprecated `nodeenv`. Without `click`, `litestar_vite` stays importable; `cli`/`doctor` raise `MissingDependencyException`.

| Option | Default | Purpose |
| --- | --- | --- |
| `mode` | inferred (`"template"`) | `"spa"`, `"template"`, `"hybrid"`, `"framework"` (aliases `"htmx"`, `"inertia"`, `"ssr"`, `"ssg"`, `"external"` normalize silently) |
| `paths` | `PathConfig()` | Filesystem and asset URL config |
| `runtime` | `RuntimeConfig()` | Dev server, proxy, runtime, SSR, headers |
| `types` | `None` | `True` or `TypeGenConfig(...)` |
| `inertia` | `None` | `True` or `InertiaConfig(...)` (auto-sets `mode="hybrid"` if `mode=None`) |
| `spa` | `True` (`spa`/`hybrid`) or `SPAConfig` | HTML transform & CSRF injection |
| `logging` | `None` (`LoggingConfig()`) | Lifecycle logging |
| `deploy` | `False` (`DeployConfig(enabled=False)`) | fsspec CDN deploy |
| `static_props` | `{}` | JSON dict for `virtual:litestar-static-props` and `static-props.ts` |
| `dev_mode` | `False` | Sets `runtime.dev_mode=True` (read effective state via `config.is_dev_mode`) |
| `base_url` | `VITE_BASE_URL` or `None` | Public Litestar base URL |
| `enabled` | `None` (`VITE_ENABLED`) | `None` skips non-serving CLI; `False` disables routes/middleware/lifespans/SPA |
| `guards` | `None` | Guards on SPA catch-all routes |
| `exclude_static_from_auth` | `True` | Sets `opt={"exclude_from_auth": True}` on static handlers |
| `spa_path` | `None` (`"/"`) | SPA catch-all prefix |
| `include_root_spa_paths` | `False` | Register root `/` catch-all when `spa_path` is non-root |
| `tauri` | `None` | Opt-in `TauriConfig(...)` for Tauri v2 SPA builds |

`PaginationContainer` (`litestar_vite.config`) is the runtime-checkable protocol (`items: Sequence[Any]`) unwrapped for Inertia pagination/scroll props.

## TauriConfig

Frozen dataclass (`litestar_vite` / `litestar_vite.config`): `conf_path="src-tauri/tauri.conf.json"` (strict RFC 8259 via `decode_json`), `frontend_dist="native-dist"` (matches relative `build.frontendDist`), `public_dir=None`. Requires `mode="spa"` without Inertia or `ExternalDevServer`. Paths stay inside `paths.root` without symlinks and separate from web outputs, sources, `.git`, `node_modules`, and TypeGen dirs. `assets serve --target tauri` requires exact `build.devUrl` match against `runtime.protocol`/`host`/`port`; web `build`/`serve`/`deploy` clear ambient `LITESTAR_VITE_TAURI`.

## VitePlugin & Static Server Contract

```python
from litestar_vite import StaticPlacement, StaticServerConfig, StaticServerMount, VitePlugin
from litestar_vite.plugin import StaticFilesConfig

plugin = VitePlugin(config=cfg, static_files_config=StaticFilesConfig(opt={"exclude_from_auth": True}))
static_cfg: StaticServerConfig = plugin.get_static_server_config()
```

- `static_files_config` forwards `create_static_files_router` kwargs (`after_request`, `after_response`, `before_request`, `cache_control`, `exception_handlers`, `guards`, `middleware`, `opt`, `security`, `tags`).
- `get_static_server_config()` returns `StaticServerConfig(placement=StaticPlacement.NATIVE | ASGI, mounts=(StaticServerMount(...),), reason=...)`. With metadata in `bundle_dir`, `NATIVE` narrows to `<asset_url>/assets` (falling back to `ASGI` without a clean `assets/` dir).
- No global `NotFoundException` override; static misses return empty `MediaType.TEXT` 404 via `static_not_found_handler()`.
- Litestar 3.0 registers typed `litestar.di.Provider` entries (`ViteConfig`, `ViteAssetLoader`, `FragmentEngine` when enabled) in `app_config.dependency_scopes[0]` (default `"app"`), without overwriting user providers.
- `InertiaMiddleware`, `ProxyHeadersMiddleware`, `ViteProxyMiddleware`, `SSRProxyMiddleware` subclass `ASGIMiddleware` (no `app` param); pass instances directly, never `DefineMiddleware`.

## PathConfig

| Option | Default | Purpose |
| --- | --- | --- |
| `root` | `Path.cwd()` | Project root (parent of `vite.config.*`) |
| `resource_dir` / `bundle_dir` | `"src"` / `"public"` | Source root / production output |
| `static_dir` | `"public"` | Copied verbatim; shifts to `<resource_dir>/public` if colliding with `bundle_dir` |
| `manifest_name` / `hot_file` | `"manifest.json"` / `"hot"` | Manifest name / dev marker written via `.litestar.json` |
| `asset_url` / `ssr_output_dir` | `ASSET_URL` or `"/static/"` / `None` | Public asset prefix / SSR bootstrap dir |

## RuntimeConfig

| Option | Default | Purpose |
| --- | --- | --- |
| `dev_mode` | `VITE_DEV_MODE` or `False` | Enable dev mode |
| `host` / `port` / `protocol` | `"127.0.0.1"` / `5173` / `"http"` | Bind address (`VITE_ALLOW_REMOTE=1` allows non-loopback; exports `VITE_PROTOCOL`) |
| `executor` | `None` (auto or `"node"`) | `"node"`, `"bun"`, `"deno"`, `"yarn"`, `"pnpm"` via env or `detect_runtime()` |
| `provisioning_mode` | `"auto"` | `"auto"`, `"wheel"`, `"system"`, or deprecated `"nodeenv"` |
| `detect_nodeenv` | `False` | Deprecated; use `node`/`bun`/`deno` wheel extras |
| `ssr_transport` | `"auto"` | `"auto"`, `"stdio"`, or `"wasm"` (`litestar-vite[wasm]`) |
| `wasm_memory_limit` / `wasm_max_stack_size` | `134217728` / `1048576` | Positive QuickJS heap and stack byte caps |
| `wasm_time_limit` | `None` | Positive CPU limit in seconds (defaults to `InertiaSSRConfig.timeout` or `10.0`s) |
| `run_command` / `build_command` / `build_watch_command` / `serve_command` / `install_command` | `None` | Custom command overrides |
| `start_dev_server` / `health_check` | `True` / `False` | Auto-start dev server / wait for readiness (`VITE_HEALTH_CHECK`) |
| `is_react` | `False` | Fast Refresh preamble (auto-detected from `package.json` or `deno.json*`) |
| `proxy_mode` | mode-derived | `"vite"`, `"proxy"`, or `None` (`VITE_PROXY_MODE=direct` warns -> `"vite"`) |
| `external_dev_server` | `None` | `ExternalDevServer(target, command, build_command, http2, enabled)` |
| `set_environment` / `set_static_folders` / `spa_handler` / `http2` | `True` | Env export, static routes, SPA handler, HTTP/2 proxy (`h2`) |
| `extra_route_prefixes` | `()` | Extra prefixes excluded from SPA fallback |
| `trusted_proxies` / `csp_nonce` | `LITESTAR_TRUSTED_PROXIES` / `None` | Proxy CIDRs / script CSP nonce |
| `link_preload_headers` / `immutable_cache_headers` / `early_hints` | `True` / `True` / `False` | `Link` preload headers (`crossorigin`-aligned), `immutable` `assets/*`, ASGI `103` |

`detect_runtime` and `detect_runtime_marker` check `bun.lock*`, `deno.lock`, `deno.json*`, `pnpm-lock.yaml`, `yarn.lock`, `package-lock.json`, and `package.json#packageManager`.

## SPAConfig & LoggingConfig

`SPAConfig`: `inject_csrf=True`, `csrf_var_name="__LITESTAR_CSRF__"`, `app_selector="#app"`, `cache_transformed_html=True`, `cache_duration=0` (indefinite in prod).

`LoggingConfig`: `level="normal"` (`LITESTAR_VITE_LOG_LEVEL`: `"quiet"|"normal"|"verbose"`), `show_paths_absolute=False`, `suppress_npm_output=False`, `suppress_vite_banner=False`, `timestamps=False`. Routine messages are silent; non-TTY warnings/errors use Python logging.

## TypeGenConfig

| Option | Default | Purpose |
| --- | --- | --- |
| `output` | `Path("src/generated")` | Relative to `paths.root` |
| `openapi_path` / `routes_path` / `routes_ts_path` | `output/{openapi,routes}.json`, `routes.ts` | OpenAPI & route outputs |
| `page_props_path` / `schemas_ts_path` | `output/inertia-pages.json`, `schemas.ts` | Inertia & schema helpers |
| `asyncapi_path` / `channels_ts_path` | `output/asyncapi.json`, `channels.ts` | AsyncAPI 3.0/3.1 (`"3.1.0"`) & channels |
| `generate_sdk` / `generate_routes` / `generate_schemas` | `True` | hey-api SDK (`output/api/`), `routes.ts`, `schemas.ts` |
| `generate_page_props` / `generate_channels` | `True` / `True` | Set `generate_page_props=False` without Inertia; channels need `AsyncAPIPlugin` |
| `generate_zod` / `global_route` | `False` / `False` | Opt-in Zod schemas / `window.route` |
| `fail_on_error` / `fallback_type` | `None` / `"unknown"` | Fail builds, warn dev; untyped Inertia fallback (`"unknown"` or `"any"`) |
| `type_import_paths` / `only_routes` / `exclude_routes` / `extra_commands` | `{}` / `()` / `()` / `[]` | Custom imports, route filters, pre-typegen commands |

## InertiaConfig & InertiaSSRConfig

`InertiaConfig`: `root_template="index.html"`, `component_opt_keys=("component", "page")`, `redirect_unauthorized_to=None`, `redirect_404=None`, `extra_static_page_props={}`, `extra_session_page_props=set()`, `shared_page_prop_types=None`, `encrypt_history=False`, `type_gen=None` (`InertiaTypeGenConfig(include_default_auth=True, include_default_flash=True)`), `ssr=None`, `use_script_element=True`, `precognition=False`.

`InertiaSSRConfig`: `enabled=True`, `timeout=2.0`, `target_selector="#app"`, `command=None`, `cwd=None`, `fallback_to_client=True`, `circuit_breaker_enabled=True`, `circuit_breaker_failure_threshold=3`, `circuit_breaker_reset_timeout=30.0`. `litestar_vite.ipc` exports `BaseIPCTransport`, `StdioIPCTransport`, `TCPStreamIPCTransport`, `WasmIPCTransport`, `is_wasm_available`, `resolve_ssr_transport`, `SSRCircuitBreaker`, `CircuitState`, and IPC errors.

## DeployConfig

`DeployConfig`: `enabled=True` (`ViteConfig.deploy` defaults to `False`), `storage_backend=None` (`VITE_DEPLOY_STORAGE`), `storage_options={}`, `asset_url=None` (`VITE_DEPLOY_ASSET_URL`), `include_manifest=False`, `delete_orphaned=False` (`VITE_DEPLOY_DELETE`), `include_sourcemaps=False`, `content_types={}`. Clone with `with_overrides(...)`.

## vite.config.ts Contract

`litestar({ input: [...] })` reads `.litestar.json`. `PluginConfig` options: `input` (required), `assetUrl` (bridge/`"/static/"`), `deployAssetUrl`, `bundleDir` (bridge/`"public"`), `staticDir`, `resourceDir`, `hotFile`, `ssr`, `ssrOutDir`, `refresh` (`true`), `detectTls` (`false`), `autoDetectIndex` (`true`), `inertiaMode` (bridge), `transformOnServe`, `types` (`undefined`, auto-detect from `.litestar.json`), `executor`.

Add `litestarViteSsrPlugin({ endpoint: "/__litestar_ssr__", entrypoint: "resources/ssr.tsx" })` (`litestar-vite-plugin/dev-ssr`) for dev SSR/fragments. Guard both plugins with `!process.env.VITEST`. Set `build.sourcemap: "hidden"`, `build.rolldownOptions.output.manualChunks` (Vite 8+), and `server.ws` (Vite 8.1+; `server.hmr` on Vite 7/8.0).

## Env Toggles

`ASSET_URL`, `VITE_BASE_URL`, `VITE_PORT` (`5173`), `VITE_HOST` (`127.0.0.1`), `VITE_PROTOCOL`, `VITE_ENABLED`, `VITE_DEV_MODE`, `VITE_AUTO_DEV_MODE` (`False`), `LITESTAR_VITE_RUNTIME` / `VITE_EXECUTOR`, `VITE_PROXY_MODE`, `VITE_PROXY_DEBUG`, `VITE_HEALTH_CHECK`, `VITE_ALLOW_REMOTE`, `LITESTAR_VITE_TAURI`, `LITESTAR_TRUSTED_PROXIES`, `LITESTAR_VITE_LOG_LEVEL`, `VITE_DEPLOY_STORAGE`, `VITE_DEPLOY_ASSET_URL`, `VITE_DEPLOY_DELETE`.
