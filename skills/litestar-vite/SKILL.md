---
name: litestar-vite
description: "Integrates Vite, Inertia.js, islands, Tauri v2, and TypeScript codegen with Litestar. Use when configuring VitePlugin, ViteConfig, vite.config.ts, routes.ts, or Inertia routes. Don't use for plain Vite or server-only HTMX."
license: MIT
user-invocable: false
disable-slash-command: true
---

# litestar-vite

Connects Vite 7/8+ (`litestar-vite-plugin`), Inertia.js, `<litestar-island>` fragments, Tauri v2 SPA builds, and OpenAPI/AsyncAPI TypeScript codegen to Litestar (Python 3.11+, Litestar 2.25+ and 3.0).

## Rules

- **Keep `ViteConfig` authoritative**: Python writes `.litestar.json` (atomic `0o600`, skipped when unchanged for read-only containers). Omit JS `bundleDir`, `hotFile`, and `assetUrl` overrides unless diverging intentionally.
- **Pick one canonical mode**: `spa`, `template`, `hybrid`, or `framework` (aliases `htmx`, `inertia`, `ssr`, `ssg`, and `external` normalize silently; `external` needs `ExternalDevServer`).
- **Env-toggle `dev_mode`**: Never commit `dev_mode=True`; omit `dev_mode` so `VITE_DEV_MODE` defaults to `False` (fail-closed in prod). `enabled=None` skips non-serving CLI commands; `enabled=False` disables routes, middleware, and lifespans.
- **Guard Vitest and hide sourcemaps**: Wrap `litestar(...)` and `litestarViteSsrPlugin(...)` with `!process.env.VITEST`. Set `build.sourcemap: "hidden"` and `DeployConfig.include_sourcemaps=False`.
- **Single-port proxy & `ASGIMiddleware`**: Keep HTTP and HMR WS on the Litestar origin (`proxy_mode`: `"vite"`, `"proxy"`, or `None`; `VITE_PROXY_MODE=direct` warns -> `"vite"`). Pass configured `InertiaMiddleware()`, `ProxyHeadersMiddleware(...)`, `ViteProxyMiddleware(...)`, and `SSRProxyMiddleware(...)` instances directly — never `DefineMiddleware` or bare classes.
- **Vite 8+ config**: Put Vite 8.1+ HMR network fields under `server.ws` (`server.hmr = false` still disables HMR). Prefer `build.rolldownOptions.output.codeSplitting`; `output.manualChunks` accepts a function callback only and is deprecated in Rolldown.
- **SPA `Accept` & 404 ownership**: `VitePlugin` registers no global `NotFoundException` override; SPA fallbacks honor `Accept` (`request_accepts_html()`), emit `Vary: Accept`, and cache via `spa_cache_key_builder`. Static misses return `MediaType.TEXT` 404.
- **Runtime extras over `nodeenv`**: Omit `executor` to auto-detect `bun`/`deno`/`pnpm`/`yarn`/`npm` from lockfiles. Prefer `litestar-vite[node]`, `[bun]`, or `[deno]` over deprecated `nodeenv` (`detect_nodeenv=True` / `provisioning_mode="nodeenv"` warn). Install `litestar-vite[cli]` (`click`) for `litestar assets` commands.
- **Stale-chunk recovery**: Call `registerPreloadErrorHandler()` (`litestar-vite-plugin/helpers`) in standalone SPA entrypoints (auto-wired by `assets init` scaffolds).
- **Deterministic TypeGen**: Set `generate_page_props=False` without Inertia. Duplicate route names raise `RouteNameCollisionError` before rewriting artifacts. Opt hidden routes in only at handler level via `opt={"litestar_vite_route": "<name>"}`.
- **One `VitePlugin` owns Inertia**: Never register standalone `InertiaPlugin` or `@inertiajs/vite`. Return `msgspec.Struct(..., rename="camel")` prop bags, wire `csrfHeaders()` in `createInertiaApp({ defaults: { visitOptions } })`, read top-level `usePage().flash`, pass uninvoked callables to `defer`/`lazy`/`optional`/`once`, and use `InertiaExternalRedirect` for cross-origin targets.
- **Isolate Tauri v2**: `TauriConfig` requires `mode="spa"` (no Inertia or `ExternalDevServer`) and dedicated `frontend_dist`. Web `assets build`/`serve`/`deploy` clear ambient `LITESTAR_VITE_TAURI`.

On Litestar 3.0, `VitePlugin`/`InertiaPlugin` register typed `litestar.di.Provider` entries (`ViteConfig`, `ViteAssetLoader`, `FragmentEngine` when enabled, `InertiaConfig`) in the outermost `dependency_scopes` without overwriting user providers.

For HTMX (`mode="template"` + `HTMXPlugin()`), server routes, and queues, see sibling `litestar-htmx`, `litestar`, and `litestar-queues` skills.

## Minimal SPA Setup

```python
from litestar import Litestar
from litestar_vite import PathConfig, TypeGenConfig, ViteConfig, VitePlugin

vite_config = ViteConfig(
    mode="spa",
    paths=PathConfig(resource_dir="src", bundle_dir="public", hot_file="hot"),
    types=TypeGenConfig(generate_page_props=False),
)
app = Litestar(plugins=[VitePlugin(config=vite_config)])
```

```ts
import react from "@vitejs/plugin-react"
import litestar from "litestar-vite-plugin"
import { defineConfig } from "vite"

export default defineConfig({
  build: {
    sourcemap: "hidden",
    rolldownOptions: { output: { manualChunks: (id) => (id.includes("node_modules/react") ? "react-vendor" : undefined) } },
  },
  plugins: [react(), !process.env.VITEST && litestar({ input: ["src/main.tsx"] })].filter(Boolean),
  resolve: { alias: { "@": "/src" } },
})
```

```bash
litestar assets init --template react          # scaffold Vite + package.json
litestar assets install                         # install JS deps
litestar assets generate-types                  # export metadata + TS types
litestar assets build                           # prod build (or add --target tauri)
litestar assets deploy --dry-run                # preview fsspec CDN sync
litestar assets doctor --runtime-checks         # diagnose config, manifest, runtime
```

## References

| File | Read When |
| --- | --- |
| [config.md](references/config.md) | `ViteConfig`, `PathConfig`, `RuntimeConfig`, `TauriConfig`, `TypeGenConfig`, `DeployConfig`, extras, `vite.config.ts` |
| [modes.md](references/modes.md) | Modes, 21 `assets init` templates, Jinja2 helpers, `resolve_html_entry`, `<litestar-island>` |
| [inertia.md](references/inertia.md) | `InertiaConfig`, prop bags, `share()`/`flash()`, redirects, React/Vue/Svelte adapters, SSR worker |
| [inertia-deferred-and-merge-props.md](references/inertia-deferred-and-merge-props.md) | Partial reloads, `defer`/`lazy`/`optional`/`once`/`always`/`merge`, `PaginationContainer`, infinite scroll |
| [inertia-advanced-patterns.md](references/inertia-advanced-patterns.md) | `@precognition`, 5xx masking, history encryption, `409` conflicts, `InertiaRequest`, circuit breakers |
| [typegen.md](references/typegen.md) | OpenAPI/AsyncAPI types, `routes.ts`, `createRoutes`, CSRF constants, `RouteNameCollisionError`, `channels.ts` |
| [hmr.md](references/hmr.md) | Single-port `ASGIMiddleware` proxy, HTTP `QUERY`, `hot.hmr`, Vite 8.1+ `server.ws` |
| [streams.md](references/streams.md) | `createEventStream`, `createChannelsStream`, `createTypedChannels`, `createQueueEventStream`, `<litestar-stream>` |
| [deployment.md](references/deployment.md) | Prod builds, `registerPreloadErrorHandler()`, Tauri v2, Granian native static, preload headers, CDN deploy |
| [troubleshooting.md](references/troubleshooting.md) | 404/401/`Accept`, `nodeenv` warnings, `cli` extra, `RouteNameCollisionError`, Bun SDK, SSR/fragment errors |
