# litestar-vite — Troubleshooting

Quick fixes for common errors. Run `litestar --app app:app assets doctor --runtime-checks` for full diagnostics or `litestar --app app:app assets status` for read-only state.

## Assets, 404s & SPA Routing

| Symptom | Cause | Fix |
| --- | --- | --- |
| `/static/main.tsx` 404 in prod | `manifest.json` missing or wrong `bundle_dir` | Run `litestar assets build` and align `bundle_dir` |
| `/static/*` returns 401/403 | Global auth guard hits static routes | Keep `ViteConfig(exclude_static_from_auth=True)` |
| Non-HTML `Accept: application/json` gets SPA HTML | Older release lacked `Accept` check | Upgrade to `litestar-vite>=0.36.3` (`Vary: Accept` + `spa_cache_key_builder`) |
| `NotFoundException` override missing | Removed global override so Litestar/ProblemDetails/Inertia own 404s | Handle 404 via app exception handlers; static misses return `MediaType.TEXT` |
| `http://localhost:5173/...` 502 in prod | `dev_mode=True` left enabled | Env-toggle `dev_mode` |
| Stale tab fails loading lazy chunk after deploy | Cached HTML references purged chunk hash | Wire `registerPreloadErrorHandler()` from `litestar-vite-plugin/helpers` |
| `HTMLEntryResolutionError` | Secondary HTML missing on disk or dev server down | Rebuild or start Vite dev server |

## Runtime, Extras & Middleware

| Symptom | Cause | Fix |
| --- | --- | --- |
| `MissingDependencyException` on `litestar assets` | `click` missing (moved to optional extra) | Install `litestar-vite[cli]` |
| `DeprecationWarning` for `detect_nodeenv` or `provisioning_mode="nodeenv"` | `nodeenv` provisioning deprecated | Install `litestar-vite[node]`, `[bun]`, or `[deno]` and use `"auto"` / `"wheel"` |
| `DefineMiddleware` / `TypeError` on `InertiaMiddleware`, `ProxyHeadersMiddleware`, `ViteProxyMiddleware`, `SSRProxyMiddleware` | Subclass `ASGIMiddleware` (no `app` param) | Register configured instances directly on `middleware=` |
| `Cannot find module 'litestar-vite-plugin'` | Missing locally or hoisted above workspace/VCS root | Install inside workspace root (`package.json#workspaces`, `pnpm-workspace.yaml`, `deno.json#workspace`) |
| `tauri_target` doctor error / `devUrl` mismatch | `mode != "spa"` or `tauri.conf.json` disagrees | Match `frontendDist` and `devUrl` exactly; keep paths inside `paths.root` without symlinks |

## TypeGen, Build & CSRF

| Symptom | Cause | Fix |
| --- | --- | --- |
| `RouteNameCollisionError` | Two handlers share one generated route name | Add unique explicit `name=` values (artifacts stay preserved) |
| `routes.ts` empty | Missing `name=` on handlers or `include_in_schema=False` | Add `name=`; opt hidden routes in via handler-level `opt={"litestar_vite_route": "<name>"}` |
| `litestar-vite-typegen` not found | No `npx` fallback | Install `litestar-vite-plugin` locally or put binary on `PATH` |
| `@hey-api/openapi-ts` missing under Bun | Bun skips global auto-install cache | Install `@hey-api/openapi-ts` and `typescript` locally in project/workspace `node_modules` |
| Custom `CSRFConfig` ignored on static pages | `window.__LITESTAR_CSRF_*__` not injected | Pass `CSRF_COOKIE_NAME` and `CSRF_HEADER_NAME` from `routes.ts` into `csrfFetch`/`csrfHeaders` |
| CSS preload CORS warning | Custom HTML bypassed `AppHandler` | Pass rendered HTML to `ViteAssetLoader.render_preload_headers(..., html=html)` |
| `Rolldown` / `emptyOutDir` error | Mismatched `input` or `build.outDir` | Match `bundle_dir` and set `build.emptyOutDir: true` |

## Inertia, SSR & Fragments

| Symptom | Cause | Fix |
| --- | --- | --- |
| Page renders JSON instead of HTML | Missing `InertiaConfig` or `component=` | Set `ViteConfig(mode="hybrid", inertia=InertiaConfig(...))` |
| `usePage().props.flash` is `undefined` | Flash moved to top level | Read `usePage().flash` (`Record<string, string[]>`) |
| Dev SSR or `vite_fragment` fails | Missing `litestarViteSsrPlugin` | Register `litestarViteSsrPlugin()` from `litestar-vite-plugin/dev-ssr` |
| `IPCWorkerCrashError` under WASM SSR | Unsettled async Promise or memory/stack/time limit | Fix dangling Promise or raise `RuntimeConfig.wasm_*` limits |
| HMR fails or shows Vite 8.1 deprecation | Explicit `server.hmr` or `server.origin` | Remove overrides in proxy mode, or move network fields to `server.ws` |
