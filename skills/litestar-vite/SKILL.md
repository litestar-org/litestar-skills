---
name: litestar-vite
description: "Use when working with litestar_vite, litestar-vite-plugin, VitePlugin, ViteConfig, PathConfig, RuntimeConfig, TauriConfig, DeployConfig, TypeGenConfig, vite.config.ts, routes.ts, channels.ts, createTypedChannels, vite_fragment, InertiaConfig, component=, or @inertiajs/*. Not for plain Vite or server-only HTMX."
---

# litestar-vite

`litestar-vite` connects a [Vite](https://vite.dev/) frontend pipeline to Litestar (`litestar-vite` `0.36.2`, `litestar>=2.25.0`, [`litestar-vite-plugin`](https://www.npmjs.com/package/litestar-vite-plugin)): dev proxying, HMR, production manifest resolution, SSR/fragments, Tauri v2 SPA builds, and OpenAPI/AsyncAPI TypeScript generation.

Canonical modes are `spa`, `template`, `hybrid`, and `framework`. Aliases `htmx` (`template`), `inertia` (`hybrid`), `ssr`/`ssg` (`framework`), and `external` (`framework` + `ExternalDevServer`) normalize at `ViteConfig` construction. `ViteConfig` is the source of truth: Python writes `.litestar.json` so `vite.config.ts` normally needs only `litestar({ input: [...] })`. See [Release Updates](references/release-updates.md).

## Code Style Rules

- **Python / TypeScript**: PEP 604 unions (`T | None`); consumer modules MAY use `from __future__ import annotations`. Strict TS, `defineConfig` from `vite`, one `vite.config.ts` per project, no `: any`.
- **Single source of truth**: Keep `bundleDir`, `hotFile`, and `assetUrl` in `ViteConfig` (via `.litestar.json`); omit JS overrides unless diverging intentionally.
- **Inertia (`mode="hybrid"`)**: return `msgspec.Struct(..., rename="camel")` prop bags, pass `csrfHeaders()` in `createInertiaApp({ defaults: { visitOptions } })`, use `useForm`, and read flashes from top-level `usePage().flash` (never `usePage().props.flash`).

## Quick Reference

### Minimal SPA setup

```python
from litestar import Litestar
from litestar_vite import PathConfig, ViteConfig, VitePlugin

vite_config = ViteConfig(
    mode="spa",
    enabled=True,
    paths=PathConfig(resource_dir="resources", bundle_dir="public", hot_file="hot"),
    dev_mode=True,
)

app = Litestar(plugins=[VitePlugin(config=vite_config)])
```

```ts
// vite.config.ts (.litestar.json supplies bundleDir, hotFile, assetUrl, types)
import react from "@vitejs/plugin-react"
import litestar from "litestar-vite-plugin"
import { defineConfig } from "vite"

export default defineConfig({
  plugins: [react(), !process.env.VITEST && litestar({ input: ["resources/main.tsx"] })].filter(Boolean),
  resolve: { alias: { "@": "/resources" } },
})
```

### Mode Selection

| Mode | Use For | Key Setup |
| --- | --- | --- |
| `spa` | React, Vue, Svelte, or Analog Angular SPA with a JSON API backend | `dev_mode=True` proxies to Vite; manifest in prod |
| `template` (`htmx` alias) | Server-rendered Jinja2/Mako pages and HTMX with Vite-bundled assets | `TemplateConfig` + `HTMXPlugin()` when using HTMX |
| `hybrid` (`inertia` alias) | Inertia.js routes returning JS page components (`component=`) | `ViteConfig(inertia=InertiaConfig(...))` |
| `framework` (`ssr`/`ssg`/`external`) | Nuxt, SvelteKit, Astro, Angular CLI, or external HTML dev server | Use framework entry or `ExternalDevServer` |

See [Modes Reference](references/modes.md) for the full 21-template `assets init --template` registry, secondary HTML entries (`resolve_html_entry`), and server-rendered `<litestar-island>` / `ComponentResponse` fragments.

### Runtime, Bridge, and Middleware Contracts

- **Auto-detection & hoisted workspaces**: Omit `RuntimeConfig.executor` to auto-detect `bun`/`deno`/`pnpm`/`yarn`/`npm` from lockfiles (`detect_runtime`; override with `LITESTAR_VITE_RUNTIME`/`VITE_EXECUTOR`). `ViteConfig` auto-enables `runtime.is_react=True` from `package.json` (`@vitejs/plugin-react`) or `deno.json*`. CLI commands and `ViteDoctor` search workspace-hoisted `node_modules/.bin` (`find_workspace_search_dirs`, `find_node_modules_dirs`), stopping inclusively at the nearest workspace (`package.json#workspaces`, `pnpm-workspace.yaml`, `deno.json#workspace`) or VCS root.
- **Single-port dev proxy & `ASGIMiddleware`**: `InertiaMiddleware`, `ProxyHeadersMiddleware`, `ViteProxyMiddleware`, and `SSRProxyMiddleware` subclass `litestar.middleware.ASGIMiddleware`; register configured instances directly rather than `DefineMiddleware` or bare classes. `ViteProxyMiddleware` proxies assets over `httpx2` (`trust_env=False`), forwards HTTP `QUERY` bodies, passes through `node_modules/.pnpm`, `node_modules/.vite`, and `.yarn` while blocking `.litestar.json`, `.env*`, `.git`, and dot-prefixed final segments, and reads `<hotfile>.hmr` (`hot.hmr`) before `hot`.
- **Bridge & `enabled`**: `enabled=None` skips non-serving `litestar assets ...` CLI contexts (`assets serve` included); `enabled=False` disables routes/lifespans. `write_runtime_config_file` writes `.litestar.json` atomically at `0o600` and skips rewrites/`chmod` when content matches (read-only container safe).
- **Prod headers, `crossorigin` alignment & static**: `RuntimeConfig` enables `link_preload_headers=True` and `immutable_cache_headers=True` (`early_hints=True` for ASGI `103 Early Hints`). `ViteAssetLoader.render_preload_headers(..., html=...)` matches stylesheet `crossorigin` (`anonymous` / `use-credentials`) against served HTML via `extract_asset_crossorigin_modes` (falling back to manifest SRI `integrity` and `.html` entries), and `AppHandler` invalidates cached preload headers on `index.html` reload. `VitePlugin.get_static_server_config()` narrows `StaticPlacement.NATIVE` to `<asset_url>/assets` when metadata exists.
- **WASM SSR & Rolldown**: `RuntimeConfig` sets `ssr_transport` (`"auto" | "stdio" | "wasm"`) and QuickJS caps (`wasm_memory_limit=134217728`, `wasm_max_stack_size=1048576`, `wasm_time_limit=None`; unsettled async promises raise `IPCWorkerCrashError`). Vite 8+ builds use `build.rolldownOptions.output.manualChunks` and `build.sourcemap: "hidden"` (`DeployConfig.include_sourcemaps=False`).
- **Tauri v2 SPA target**: Configure `ViteConfig(mode="spa", tauri=TauriConfig(...))` and run `litestar assets build --target tauri` / `litestar assets serve --target tauri`. Native bundles receive `import.meta.env.LITESTAR_TARGET === "tauri"`, skip the web manifest/bridge/`publicDir`, and use `createRoutes({ serverUrl })` from `routes.ts`. Web `assets build`/`serve`/`deploy` clear ambient `LITESTAR_VITE_TAURI`. See [Config Reference](references/config.md) and [Deployment Reference](references/deployment.md).

### Type Generation & Streams

`TypeGenConfig` defaults to `generate_sdk=True`, `generate_routes=True`, `generate_schemas=True`, `generate_page_props=True` (requires `inertia` enabled; set `False` for plain SPAs), `generate_channels=True` (exports AsyncAPI 3.0/3.1 `asyncapi.json` defaulting to `"3.1.0"` and `channels.ts` exposing `RealtimeChannels` + `CHANNEL_METADATA` when `AsyncAPIPlugin` is registered), `only_routes=()`, `exclude_routes=()`, and `output="src/generated"`. Ambiguous route names raise `RouteNameCollisionError` (`litestar_vite.codegen`) before modifying `.litestar.json` or artifacts. Opt a schema-hidden route into URL/page-prop export with handler-level `opt={"litestar_vite_route": "<name>"}` (`"openapi": false` in `routes.json`). Generated `routes.ts` compiles under `strict` + `noUncheckedIndexedAccess` and exports `createRoutes({ serverUrl, allowInsecureLoopback })`; `createTypedChannels` accepts either `CHANNEL_METADATA` directly or `TypedChannelsConfig` (`{ basePath?, metadata? }`), strips Litestar path converters, and preserves `basePath` origin/prefix.

```ts
import { CSRF_COOKIE_NAME, CSRF_HEADER_NAME, route } from "@/generated/routes"
import { QUEUE_SSE_EVENTS, createQueueEventStream, csrfFetch } from "litestar-vite-plugin/helpers"

await csrfFetch(route("users:get", { id: 123 }), { method: "POST" }, {
  headerName: CSRF_HEADER_NAME,
  cookieName: CSRF_COOKIE_NAME,
})

const stream = createQueueEventStream({
  scope: "task",
  taskId: () => activeTaskId,
  basePath: "/queues/events",
  transformUrl: (url) => `${url}?ticket=${encodeURIComponent(ticket)}`,
  onEvent: (event) => console.log(QUEUE_SSE_EVENTS, event),
})
```

See [TypeGen Reference](references/typegen.md) for all 10 generated outputs (`openapi.json`, `routes.json`, `routes.ts`, `api/`, `schemas.ts`, `inertia-pages.json`, `page-props.ts`, `static-props.ts`, `asyncapi.json`, `channels.ts`) and [Streams Reference](references/streams.md) for `scope` (`"task" | "queue" | "worker" | "global"`), `createTypedChannels`, and `<litestar-stream>`.

### Templates, Inertia, and CLI

- **Templates (`mode="template"`)**: `JinjaTemplateEngine` registers `{{ vite_hmr() }}` (before entrypoints), `{{ vite('...') }}`, `{{ vite_static(...) }}`, `{{ vite_routes() }}`, and `{{ vite_fragment(...) }}`. Pair with `HTMXPlugin()` for HTMX.
- **Inertia (`mode="hybrid"`)**: Configure `InertiaConfig` on one `VitePlugin`. `exception_to_http_response` honors `X-Inertia: true` on plain `Request` objects and masks 5xx details when `app.debug=False`. See [Inertia](references/inertia.md), [Deferred & Merge Props](references/inertia-deferred-and-merge-props.md), and [Advanced Inertia](references/inertia-advanced-patterns.md).

```bash
litestar assets init --template react-inertia  # scaffold Vite + package.json
litestar assets install                         # install JS deps via detected executor
litestar assets generate-types                  # export metadata + TS types
litestar assets build                           # production build (manifest + hashed assets)
litestar assets build --target tauri            # isolated Tauri v2 SPA bundle
litestar assets serve --target tauri            # Tauri v2 dev server (matching devUrl)
litestar assets deploy --dry-run                # preview fsspec CDN sync
litestar assets doctor --runtime-checks         # diagnose config, manifest, and runtime
```

<workflow>

## Workflow

1. **Pick the Mode**: Choose `spa`, `template`, `hybrid` (Inertia), or `framework`.
2. **Install**: Add `litestar-vite` and `litestar-vite-plugin` (or `litestar assets init --template <name>`).
3. **Configure Python (`ViteConfig`)**: Set `PathConfig`, `RuntimeConfig` (env-toggled `dev_mode`), optional `InertiaConfig`, and `TypeGenConfig` (`generate_page_props=False` without Inertia).
4. **Configure JS (`vite.config.ts`)**: Add `litestar({ input: [...] })` guarded by `!process.env.VITEST`; let `.litestar.json` supply paths and `assetUrl`.
5. **Wire UI**: Place `{{ vite_hmr() }}` before `{{ vite(...) }}` in Jinja templates, or `csrfHeaders()` + `usePage().flash` in `createInertiaApp()`.
6. **Verify**: Run `litestar assets generate-types`, `litestar run` in dev, and `litestar assets build` (`dev_mode=False`) for prod.

</workflow>

<guardrails>

## Guardrails

- **Keep `ViteConfig` authoritative** — omit JS `bundleDir`, `hotFile`, and `assetUrl` overrides unless intentionally overriding `.litestar.json`.
- **Use the single-port ASGI proxy** — keep HTTP and HMR WS on the Litestar origin (`proxy_mode`: `"vite"`, `"proxy"`, or `None`; legacy `VITE_PROXY_MODE=direct` warns and maps to `"vite"`). Do not add a second public dev origin or CORS workaround.
- **Put Vite 8.1+ HMR overrides in `server.ws`** — `server.hmr.*` network keys are Vite 7 / 8.0 only.
- **Env-toggle `dev_mode`** — never commit `dev_mode=True`; production requires `dev_mode=False`.
- **One `VitePlugin` owns Inertia** — never register a standalone `InertiaPlugin` or `@inertiajs/vite`.
- **Pass `ASGIMiddleware` instances directly (`0.36.0+`)** — register `InertiaMiddleware()`, `ProxyHeadersMiddleware(trusted_hosts=...)`, `ViteProxyMiddleware(...)`, and `SSRProxyMiddleware(...)` directly on `middleware=` instead of wrapping them in `DefineMiddleware` or passing bare classes.
- **Keep generated route names unique** — assign explicit `name=` values on conflicting handlers to avoid `RouteNameCollisionError`; opt schema-hidden routes in only at handler level with `opt={"litestar_vite_route": "<name>"}`.
- **Isolate Tauri v2 targets** — `TauriConfig` requires `mode="spa"` (no Inertia or active `ExternalDevServer`) and a dedicated `frontend_dist` separate from web outputs and sources; install `@hey-api/openapi-ts` and `typescript` locally under Bun.
- **Wire `csrfHeaders()` and read `usePage().flash`** — `useForm` omits CSRF headers, and flash lives on top-level `usePage().flash` (`Record<string, string[]>`).
- **Pass uninvoked callables to `defer`/`lazy`/`optional`/`once`** — e.g. `defer("stats", fetch_stats)`; do not stage async special props in `share()` before redirects.
- **Use `InertiaExternalRedirect` for cross-origin URLs** — `InertiaRedirect`/`InertiaBack` restrict targets to relative or same-origin URLs; `csrfFetch` restricts to same-origin or `trustedOrigins`.
- **Isolate Vitest and keep sourcemaps hidden** — guard `litestar(...)` with `!process.env.VITEST`, use `build.sourcemap: "hidden"` with `DeployConfig.include_sourcemaps=False`, and never long-cache `manifest.json`.
- **Commit generated types or check CI diff** — `litestar assets generate-types` requires `litestar-vite-typegen` in `node_modules/.bin` or `PATH`.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] Mode (`spa`/`template`/`hybrid`/`framework`) is explicit and `dev_mode` is env-toggled
- [ ] `vite.config.ts` omits conflicting overrides and guards `litestar(...)` with `!process.env.VITEST`
- [ ] `TypeGenConfig` sets `generate_page_props=False` when Inertia is off; frontend routes have unique `name=` values; generated types match CI
- [ ] Manual wiring of `litestar-vite` middlewares passes `ASGIMiddleware` instances directly (not `DefineMiddleware` or bare classes)
- [ ] Templates render `vite_hmr()` before `vite(...)`; HTMX pairs `mode="template"` with `HTMXPlugin()`
- [ ] Inertia apps use one `VitePlugin`, `csrfHeaders()`, `usePage().flash`, and session middleware for redirects/`extra_session_page_props`
- [ ] Vite 8.1+ HMR uses `server.ws`; Rolldown uses `build.rolldownOptions.output.manualChunks`
- [ ] Production sets `dev_mode=False`, runs `litestar assets build`, keeps `manifest.json` uncached, and previews `litestar assets deploy --dry-run`

</validation>

<example>

## Example

**Task:** Configure a Litestar React + TanStack Router SPA with `.litestar.json`-driven Vite configuration, Vitest isolation, and Rolldown chunking.

```python
"""app/config/vite.py"""

import os
from pathlib import Path

from litestar_vite import PathConfig, RuntimeConfig, TypeGenConfig, ViteConfig

PROJECT_ROOT = Path(__file__).resolve().parents[3]

vite_config = ViteConfig(
    mode="spa",
    dev_mode=os.getenv("ENV", "dev") == "dev",
    paths=PathConfig(
        root=PROJECT_ROOT / "src/js/web",
        bundle_dir=PROJECT_ROOT / "src/py/app/server/static/web",
        asset_url="/static/web/",
    ),
    runtime=RuntimeConfig(port=5173),
    types=TypeGenConfig(generate_page_props=False, output="src/generated"),
)
```

```ts
// src/js/web/vite.config.ts
import path from "node:path"
import tailwindcss from "@tailwindcss/vite"
import { tanstackRouter } from "@tanstack/router-plugin/vite"
import react from "@vitejs/plugin-react"
import litestar from "litestar-vite-plugin"
import { defineConfig } from "vite"

export default defineConfig({
  clearScreen: false,
  publicDir: "public",
  build: {
    sourcemap: "hidden",
    rolldownOptions: {
      output: {
        manualChunks: (id) => (id.includes("node_modules/react") ? "react-vendor" : undefined),
      },
    },
  },
  plugins: [
    !process.env.VITEST && tanstackRouter({ target: "react", autoCodeSplitting: true }),
    tailwindcss(),
    react(),
    !process.env.VITEST && litestar({ input: ["src/main.tsx", "src/styles.css"] }),
  ].filter(Boolean),
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "./src") } },
})
```

</example>

---

## References Index

- **[Config](references/config.md)** — `ViteConfig`, `PathConfig`, `RuntimeConfig` (WASM caps, auto-detect), `TauriConfig`, `TypeGenConfig`, `DeployConfig`, `vite.config.ts`.
- **[Modes](references/modes.md)** — Modes, 21 `assets init` templates, Jinja2 helpers, `resolve_html_entry`, `<litestar-island>`.
- **[Inertia](references/inertia.md)** — `InertiaConfig`, `InertiaSSRConfig`, `InertiaMiddleware` (`ASGIMiddleware`), prop bags, `share()`/`flash()`, redirects, client adapters.
- **[Inertia Deferred & Merge Props](references/inertia-deferred-and-merge-props.md)** — Partial reloads, `defer`, `lazy`, `optional`, `once`, `always`, `merge`, `scrollProps`.
- **[Inertia Advanced Patterns](references/inertia-advanced-patterns.md)** — `@precognition`, `X-Inertia` 5xx masking, error bags, history encryption, circuit breakers.
- **[TypeGen](references/typegen.md)** — Generated files, `RouteNameCollisionError`, `litestar_vite_route`, `createRoutes`, CSRF constants, Bun local resolution, AsyncAPI `channels.ts`.
- **[HMR](references/hmr.md)** — Single-port `ASGIMiddleware` proxy (`httpx2`), HTTP `QUERY` proxying, `.pnpm`/`.vite` pass-through, `hot.hmr`, Vite 8.1+ `server.ws`.
- **[Streams](references/streams.md)** — `createEventStream`, `createTypedChannels`, `createQueueEventStream`, `<litestar-stream>`.
- **[Deployment](references/deployment.md)** — Production build, Tauri v2 SPA target, Granian native static, CDN `DeployConfig`, preload/cache headers.
- **[Troubleshooting](references/troubleshooting.md)** — Errors, `assets doctor` (`tauri_target`), `assets status`.
- **[Release Updates](references/release-updates.md)** — `0.26.0` through `0.36.2` anchors.

## Official References

- <https://vite.dev/guide/>
- <https://vite.dev/config/>
- <https://inertiajs.com/docs/v3>
- <https://github.com/litestar-org/litestar-vite>
- <https://pypi.org/project/litestar-vite/>
- <https://www.npmjs.com/package/litestar-vite-plugin>

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [TypeScript](../litestar-styleguide/references/typescript.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
