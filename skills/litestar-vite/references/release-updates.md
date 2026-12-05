# litestar-vite - Release Updates 0.26.0 to 0.34.0

This guidance is audited against `litestar-vite` `0.34.0` and covers release changes from `0.26.0` through `0.34.0`.

## Release Anchors

| Version | Upstream change | Skill guidance |
| --- | --- | --- |
| `0.26.0` | Four canonical modes with normalized aliases. | Use `spa`, `template`, `hybrid`, or `framework`. Treat `htmx`, `inertia`, `ssr`, and `ssg` as aliases; `external` also normalizes to `framework` and needs an `ExternalDevServer`. |
| `0.26.0` | `ViteConfig.enabled` and `VITE_ENABLED`. | Set `enabled=False` for CLI, worker, and test processes that need config access without runtime routes, middleware, lifespans, static routers, or SPA handlers. |
| `0.26.0` | Single-port proxy and hot-file recovery. | Keep browser HTTP and HMR WebSocket traffic on the Litestar origin. Legacy `VITE_PROXY_MODE=direct` warns and becomes `vite`; it is not a valid constructor mode. Let the bridge and hot file track the internal Vite target. |
| `0.26.0` | Correct Inertia partial and asset-version protocol. | Partial data and partial except filter plain dict props independently; except wins on overlap. Partial responses omit `deferredProps`. Only stale `GET` visits receive `409` plus `X-Inertia-Location`; non-GET submissions continue. |
| `0.26.0` | Infinite-scroll metadata shape. | Read `scrollProps.<propName>`; the protocol emits a record keyed by the returned data prop. |
| `0.26.0` | Type generation hardening. | Production generation failures fail by default; dev-server failures warn. Set `fail_on_error=False` only for deliberate warn-only builds. Generated hey-api output lives under `output/api/`; static bridge types live in `static-props.ts`. |
| `0.26.0` | Transactional, current scaffolds. | Use `assets init --template ...`; framework variants, current hey-api/TanStack/Vite APIs, dependency pins, collision handling, and non-interactive behavior come from the shipped template registry. |
| `0.26.0` | Manifest and deploy fixes. | Resolve `<bundle_dir>/<manifest_name>` first and `.vite/<manifest_name>` second. `assets deploy` recursively detects nested changes. |
| `0.26.1` | Build ordering fix. | `assets build` writes `.litestar.json` before pre-build generators and the JS typegen CLI read it. |
| `0.27.0` | Lifecycle logging cleanup. | Routine start, stop, initialization, health-check success, and type-export success messages are silent. Quiet mode suppresses warnings; non-TTY warnings/errors use Python logging. Missing-manifest messages avoid absolute paths and point to `assets build`. |
| `0.28.0` | Browser stream helpers and the `<litestar-stream>` element. | Zero-dependency WebSocket/SSE helpers cover generic routes, Channels routes, and Litestar Queues routes, with reconnect backoff, heartbeat filtering, and deduplication. For JSON streams prefer them over `htmx-ext-ws` / `htmx-ext-sse` rather than stacking a second reconnect policy. |
| `0.28.0` | Server-neutral production static-provider contract. | Optional native serving on Granian 0.16+ (`GranianPlugin(static="auto")`); Litestar's static route is retained on every other ASGI server. Placement resolves to native or ASGI with a diagnostic reason. |
| `0.28.0` | Hotfile readiness and Vite 8.1 HMR. | The JS plugin writes the hotfile only once the dev server listens, so startup requests fall through to built assets instead of returning `502`. Vite 8.1+ emits network options under `server.ws.*`; Vite 7 / 8.0 keep `server.hmr.*`. |
| `0.29.0` | `mode="external"` is permanent again. | It no longer emits a `DeprecationWarning`. All five aliases normalize silently. |
| `0.29.0` | `InertiaConfig.shared_page_prop_types` and generated `inertia.d.ts`. | Declare types for props pushed via `share()` so guard/middleware props resolve to real generated types instead of a synthesized `AuthData`. The generated `inertia.d.ts` makes `page.flash.success` a `string[]`; `include_default_flash=False` skips it. |
| `0.29.0` | Custom CSRF names reach the browser. | `csrfCookieName` / `csrfHeaderName` ride the `.litestar.json` bridge, so `getCsrfToken()`, `csrfHeaders()`, `csrfFetch()`, and the HTMX extension follow `CSRFConfig(cookie_name=..., header_name=...)`. |
| `0.29.0` | SPA/proxy prefix reservation narrowed. | `/api` and `/schema` are reserved only when real Litestar routes, OpenAPI config, or `RuntimeConfig.extra_route_prefixes` claim them. Add `extra_route_prefixes=("/api",)` if an app relied on the old guessed fallback. |
| `0.29.0` | CSP-safe HTMX JSON-template interpreter. | Assignment, `new`, functions/arrows, computed indexing, array literals, and globals other than `JSON` and `Math` are gone. `@event` exposes a sanitized `$event`. Drop `script-src 'unsafe-eval'` when nothing else needs it. |
| `0.29.0` | **Breaking:** `MissingDependencyError` takes `extra=` in place of `install_package=`. | `extra` names a `litestar-vite` extra and may be omitted. |
| `0.29.0` | **Breaking:** `litestar_vite.commands` and `init_vite()` removed. | Use `litestar_vite.scaffolding` (`TemplateContext` plus `generate_project()`), which is what `litestar assets init` calls. |
| `0.29.0` | Deprecated `materialize_shared_props_to_session()` for removal in `v0.30.0`. | Inertia redirect responses perform the session handoff automatically. |
| `0.29.1` | Hotfile and HMR fixes. | Relative hot-file paths resolve beneath an absolute `bundleDir`. Vite 8.1+ HMR merges only defined values, so explicit overrides and disable flags survive; proxy mode lets Vite infer the browser client port. |
| `0.30.0` | Direct `msgspec.Struct` field-rename preservation in Inertia (#347). | Direct `msgspec.Struct` returns from `component=` handlers encode via `msgspec.to_builtins()` so `rename=` rules (`camel`, `kebab`, `pascal`) and `msgspec.field(name=...)` aliases survive as top-level page props. |
| `0.30.0` | Secondary Vite HTML entry resolution (#348). | Added `ViteAssetLoader.resolve_html_entry(entry, *, production_path, absolute_dev_asset_urls=False)` and `resolve_html_entry_sync(...)`, `HTMLEntryResolutionError`, and `/__litestar__/transform-index` `{ entry }` support for secondary HTML entrypoints. |
| `0.30.1` | Static auth exclusion and Granian static eligibility (#351). | `ViteConfig.exclude_static_from_auth=True` emits `opt={"exclude_from_auth": True}` directly on static route handlers and decouples `VitePlugin.get_static_server_config()` (`StaticServerConfig`, `StaticPlacement`, `StaticServerMount`) for Granian native static serving. |
| `0.31.0` | CSRF constants in `routes.ts` and static helper fallbacks (#354). | `generate_routes_ts` emits `CSRF_COOKIE_NAME` and `CSRF_HEADER_NAME` from `app.csrf_config`. `getCsrfHeaderName`, `getCsrfToken`, `csrfHeaders`, and `csrfFetch` accept `CsrfOptions` / `CsrfFetchOptions` (`headerName`, `cookieName`) when `window.__LITESTAR_CSRF_*__` globals are absent. |
| `0.32.0` | UI component fragments & `<litestar-island>` (#369). | Render React, Vue, Svelte, or Astro fragments from Python via `ComponentResponse(component, props=..., mode="static" \| "island")`, `FragmentEngine`, `render_fragment`, or Jinja `{{ vite_fragment(...) }}`, with scoped CSS chunk extraction from `manifest.json` and `<litestar-island>` client hydration (`getIslandClientScript()` from `litestar-vite-plugin/fragments`). |
| `0.32.0` | Persistent IPC SSR worker, Vite 7+ `ModuleRunner`, and circuit breaker (#369). | `litestar_vite.ipc` provides `StdioIPCTransport` (prod stdin/stdout JSON-RPC worker running `startSsrWorker` from `litestar-vite-plugin/ssr-worker`), `TCPStreamIPCTransport` (dev `/__litestar_ssr__` via `litestarViteSsrPlugin` using Vite 7+ `ModuleRunner`), and `SSRCircuitBreaker` (`CircuitState`). `InertiaSSRConfig` removes legacy HTTP `url`/`auto_start`/`health_check`/`health_check_timeout` fields and adds `fallback_to_client`, `circuit_breaker_enabled`, `circuit_breaker_failure_threshold`, and `circuit_breaker_reset_timeout`. |
| `0.32.0` | AsyncAPI 3.0 & typed channels (#368). | `TypeGenConfig(generate_channels=True)` (default `True`) exports `asyncapi.json` and `channels.ts` (`ChannelMap`) when `AsyncAPIPlugin` (`litestar-asyncapi`, extra `litestar-vite[asyncapi]`) is registered on the Litestar app (removing stale outputs when absent), paired with `createTypedChannels()` in `litestar-vite-plugin/helpers`. |
| `0.32.0` | Single-port AnyIO streaming proxy, Vite `>=7.0.0` floor, & Inertia slot tokens (#369). | Unifies dev mode on the single-port AnyIO byte-streaming proxy (`ViteProxyMiddleware` + `/static/vite-hmr`), enforces Vite `>=7.0.0` peer dependency floor, and supports `<!--inertia-head-->`, `<!--inertia-body-->` / `<!--inertia-->`, and `@inertiaHead` / `@inertia` slot replacement with fallback to `#app`. |
| `0.33.0` | QuickJS WASM SSR transport (`WasmIPCTransport`), `resolve_ssr_transport()`, and `RuntimeConfig.ssr_transport`. | `ssr_transport` (`"auto" \| "stdio" \| "wasm"`, default `"auto"`) uses `StdioIPCTransport` (`resolve_ssr_command` for `node`/`bun`/`deno`) when a runtime binary or custom `command` is available, or falls back to in-process QuickJS `WasmIPCTransport` (`litestar-vite[wasm]`). |
| `0.33.0` | Lockfile JS runtime auto-detection, `RuntimeConfig.provisioning_mode`, and PEP 425 runtime wheels. | Omit `executor` to auto-detect `bun`/`deno`/`pnpm`/`yarn`/`npm` via `detect_runtime` (`bun.lock*`, `deno.lock`, `deno.json*`, `pnpm-lock.yaml`, `yarn.lock`, `package-lock.json`, `package.json#packageManager`), override with `LITESTAR_VITE_RUNTIME` / `VITE_EXECUTOR`, and control wheel/nodeenv/PATH discovery with `provisioning_mode` (`"auto" \| "wheel" \| "nodeenv" \| "system"`). React auto-detection also inspects `deno.json` / `deno.jsonc` import maps. |
| `0.33.0` | RFC 8288 `Link` preload headers, `103 Early Hints`, immutable cache headers, & static metadata guards. | Production HTML responses emit `Link` preload/modulepreload headers (`RuntimeConfig.link_preload_headers=True`, `ViteAssetLoader.render_preload_headers()`) and optional ASGI `103 Early Hints` (`early_hints=False`, `EarlyHintsASGIResponse`). `immutable_cache_headers=True` sets `Cache-Control: public, max-age=31536000, immutable` on hashed `assets/*` while blocking static requests to `manifest.json`, `.litestar.json`, and `hot`. |
| `0.33.1` | Static routing exclusion & SvelteKit 3 / Astro 7 scaffold alignment. | Non-dev static mounts omit `resource_dir` under `asset_url`; scaffolds update SvelteKit 3, Astro 7, `@hey-api/openapi-ts ^0.99.0`, and `vite ^7.3.7 \|\| >=8.3.3` with `jinja2>=3.1.6`. |
| `0.34.0` | Loopback dev server, strict redirect/CSRF/HTML sanitization, narrowed native static, WASM/proxy/error-handler fixes, & `TypeGenConfig` route filters. | Vite dev server defaults to `127.0.0.1` (`VITE_ALLOW_REMOTE=1` to keep non-loopback `VITE_HOST`), `VITE_AUTO_DEV_MODE`, `DeployConfig.delete_orphaned`, `DeployConfig.include_manifest`, and `DeployConfig.include_sourcemaps` default to `False`, `litestar assets generate-types` removes the `npx` fallback (`litestar-vite-typegen` must be in `node_modules/.bin` or `PATH`), `InertiaRedirect` / `InertiaBack` allow only leading-slash relative or same-origin HTTP(S) URLs, `StaticPlacement.NATIVE` mounts `<asset_url>/assets` when `bundle_dir` has manifest metadata and falls back to `ASGI` without a clean `assets/` directory, `TypeGenConfig` adds `only_routes` / `exclude_routes` (with `generate_page_props=True` and `generate_channels=True` defaults), `RuntimeConfig` adds `wasm_memory_limit` / `wasm_max_stack_size` / `wasm_time_limit`, `exception_to_http_response` honors `X-Inertia` headers and masks 5xx responses when `debug=False`, `_write_runtime_config_atomic` skips unchanged `.litestar.json` writes on read-only filesystems, `ViteProxyMiddleware` keeps `node_modules/.pnpm` and `node_modules/.vite` proxied while blocking dotfiles/metadata, `httpx2` backs dev HTTP proxying, `create_hmr_target_getter` reads `<hotfile>.hmr` (`hot.hmr`), `escape_json_for_html` + `inertia_page` (`Markup`) harden script/HTML serialization, `generate_routes_ts` emits double-quoted JSON string literals (`"..."`), and `csrfFetch` / `sanitizeHtml` enforce same-origin/`trustedOrigins` and an allowlist. |

## Inertia Protocol Boundary

- Initial non-Inertia visits return HTML; Inertia visits return JSON.
- Structured handler returns (`dict`, `msgspec.Struct`, dataclass, Pydantic) become top-level props, preserving `msgspec.Struct` `rename=` and `field(name=...)` rules (`0.30.0+`).
- Initial responses advertise deferred groups.
- Partial responses omit `deferredProps`, including unrequested groups.
- `X-Inertia-Partial-Data` and `X-Inertia-Partial-Except` apply only when the
  partial component matches the route component.
- Asset versions come from the Vite asset loader. A stale `GET` receives a
  protocol refresh response; stale mutation requests keep their method and body.
- Precognition validation requests (`@precognition`, `InertiaConfig.precognition=True`) return 204 No Content with `Precognition-Success: true` (`PrecognitionResponse`) when validation succeeds; validation errors return 422 with formatted errors.

## Scaffolds

`litestar assets init --template <name>` ships React, React Router, React
TanStack, React Inertia, Vue, Vue Inertia, Svelte, Svelte Inertia, SvelteKit,
Nuxt, Astro, HTMX/Jinja, Angular Vite, and Angular CLI families. Inertia Jinja
and SSR variants are separate template names. Use `--no-prompt` for automation
and `--overwrite` only after reviewing collisions.

## Upstream Sources

- `v0.26.0`: <https://github.com/litestar-org/litestar-vite/tree/v0.26.0>
- `v0.26.1`: <https://github.com/litestar-org/litestar-vite/tree/v0.26.1>
- `v0.27.0`: <https://github.com/litestar-org/litestar-vite/tree/v0.27.0>
- `v0.28.0`: <https://github.com/litestar-org/litestar-vite/tree/v0.28.0>
- `v0.29.0`: <https://github.com/litestar-org/litestar-vite/tree/v0.29.0>
- `v0.29.1`: <https://github.com/litestar-org/litestar-vite/tree/v0.29.1>
- `v0.30.0`: <https://github.com/litestar-org/litestar-vite/tree/v0.30.0>
- `v0.30.1`: <https://github.com/litestar-org/litestar-vite/tree/v0.30.1>
- `v0.31.0`: <https://github.com/litestar-org/litestar-vite/tree/v0.31.0>
- `v0.32.0`: <https://github.com/litestar-org/litestar-vite/tree/v0.32.0>
- `v0.33.0`: <https://github.com/litestar-org/litestar-vite/tree/v0.33.0>
- `v0.34.0`: <https://github.com/litestar-org/litestar-vite/tree/v0.34.0>
- Tagged changelog: <https://github.com/litestar-org/litestar-vite/blob/v0.34.0/docs/changelog.md>
- Tagged configuration: <https://github.com/litestar-org/litestar-vite/tree/v0.34.0/src/py/litestar_vite/config>
- Tagged Inertia tests: <https://github.com/litestar-org/litestar-vite/tree/v0.34.0/src/py/tests/unit/inertia>
- Tagged CLI tests: <https://github.com/litestar-org/litestar-vite/tree/v0.34.0/src/py/tests>
