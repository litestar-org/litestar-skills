# litestar-vite — Deployment Reference

- [Production Build & Toggles](#production-build--toggles)
- [Stale-Chunk Reload Recovery](#stale-chunk-reload-recovery)
- [Tauri v2 SPA Target](#tauri-v2-spa-target)
- [Static Hosting & Granian Native Static](#static-hosting--granian-native-static)
- [CDN Deployment (fsspec)](#cdn-deployment-fsspec)
- [Cache Strategy, Preload Headers & Accept Negotiation](#cache-strategy-preload-headers--accept-negotiation)
- [CI Pipeline & Rollback](#ci-pipeline--rollback)

## Production Build & Toggles

```bash
litestar assets update          # within package.json ranges
litestar assets update --latest # ignore ranges deliberately
litestar assets build
```

Production config sets `ViteConfig(dev_mode=False, runtime=RuntimeConfig(start_dev_server=False))`. `vite()` reads `<bundle_dir>/<manifest_name>` first and `<bundle_dir>/.vite/<manifest_name>` second; `vite_hmr()` becomes a no-op. Keep `manifest.json` beside Litestar even when a CDN serves hashed assets under `assets/`.

## Stale-Chunk Reload Recovery

Open tabs across a deploy still reference old hashed chunk names; Vite fires cancelable `vite:preloadError` on `window`. Register `registerPreloadErrorHandler()` from `litestar-vite-plugin/helpers` in standalone SPA entrypoints (already wired into `react`, `react-router`, `react-tanstack`, `vue`, `svelte`, and `angular` scaffolds):

```ts
import { registerPreloadErrorHandler } from "litestar-vite-plugin/helpers"

registerPreloadErrorHandler()
```

- Tracks a bounded timestamped map (64 active entries) plus overflow pause under `DEFAULT_PRELOAD_ERROR_STORAGE_KEY` (`"litestar:vite-preload-error"`) in `sessionStorage`, preventing reload loops when multiple distinct chunks fail persistently.
- Enforces `cooldownMs` (default `DEFAULT_PRELOAD_ERROR_COOLDOWN_MS` = `30_000` ms; `Infinity` suppresses for the session) so URL-less dynamic import failures (e.g. Safari) recover on later deploys.
- Guards against duplicate `onReload()`/`reload()` calls in one page load, ignores events with `event.defaultPrevented`, and calls `event.preventDefault()` only after `onReload()`/`reload()` succeed.
- Exports `clearPreloadErrorState()` and `getPreloadErrorChunkKey()` for manual recovery/tests; falls back safely when `sessionStorage` is unavailable.

## Tauri v2 SPA Target

```python
from litestar_vite import RuntimeConfig, TauriConfig, ViteConfig

vite_config = ViteConfig(
    mode="spa",
    runtime=RuntimeConfig(host="127.0.0.1", port=1420),
    tauri=TauriConfig(conf_path="src-tauri/tauri.conf.json", frontend_dist="native-dist"),
    types=True,
)
```

In `src-tauri/tauri.conf.json`: set `build.beforeBuildCommand` to `"litestar assets build --target tauri"`, `beforeDevCommand` to `"litestar assets serve --target tauri"`, `devUrl` matching `runtime.protocol`/`host`/`port` exactly, and relative `frontendDist` matching `frontend_dist`.

- Native builds emit relative URLs, define `import.meta.env.LITESTAR_TARGET === "tauri"`, skip web `publicDir`, manifest, `.litestar.json`, and `virtual:litestar-static-props`, and reject `--production` on `--target tauri`.
- Explicit web `assets build`, `assets serve`, and `assets deploy` clear ambient `LITESTAR_VITE_TAURI`.
- Call the API using `createRoutes({ serverUrl, allowInsecureLoopback })` with bearer tokens, `credentials: "omit"`, and `redirect: "error"`. Verify via `litestar assets doctor`.

## Static Hosting & Granian Native Static

```python
from litestar import Litestar
from litestar_vite import RuntimeConfig, ViteConfig, VitePlugin

vite_plugin = VitePlugin(
    config=ViteConfig(
        dev_mode=False,
        runtime=RuntimeConfig(set_static_folders=True),
        exclude_static_from_auth=True,
    )
)
app = Litestar(plugins=[vite_plugin])
```

- `exclude_static_from_auth=True` attaches `opt={"exclude_from_auth": True}` directly to static handlers.
- Static routes block metadata files (`manifest.json`, `.vite/manifest.json`, `ssr-manifest.json`, `.vite/ssr-manifest.json`, `.litestar.json`, `hot`, and configured names) and return empty `MediaType.TEXT` 404 responses via `static_not_found_handler()`. Non-dev static serving omits `resource_dir`.
- `vite_plugin.get_static_server_config()` returns `StaticServerConfig(placement=StaticPlacement.NATIVE | ASGI, mounts=(...), reason=...)`. When `bundle_dir` has metadata, `NATIVE` narrows to `<asset_url>/assets` (falling back to `ASGI` without a clean `assets/` directory). Granian 0.16+ (`GranianPlugin(static="auto")`) consumes `NATIVE` mounts when `dev_mode=False`, `set_static_folders=True`, `asset_url` is a local prefix, and no custom `static_files_config` overrides apply.
- For high-traffic apps, mount `bundle_dir` on nginx/Caddy/Cloudflare directly.

## CDN Deployment (fsspec)

```python
from litestar_vite import DeployConfig, ViteConfig

vite_config = ViteConfig(
    deploy=DeployConfig(
        enabled=True,
        storage_backend="s3://my-bucket/assets",
        storage_options={"anon": False},
        asset_url="https://cdn.example.com/assets/",
        delete_orphaned=False,
        include_manifest=False,
        include_sourcemaps=False,
        content_types={".wasm": "application/wasm"},
    )
)
```

Install the provider (`s3fs`, `gcsfs`, or `adlfs`), preview with `litestar assets deploy --dry-run`, then run `litestar assets deploy` (supports `--no-build`, `--no-delete`, `--include-sourcemaps`, `--storage`, `--storage-option`). Always review `--dry-run` before enabling orphan deletion.

## Cache Strategy, Preload Headers & Accept Negotiation

- `immutable_cache_headers=True` sets `Cache-Control: public, max-age=31536000, immutable` on hashed `assets/*`.
- `link_preload_headers=True` emits RFC 8288 `Link` preload/modulepreload headers; `ViteAssetLoader.render_preload_headers(..., html=...)` matches stylesheet `crossorigin` (`anonymous`/`use-credentials`) via `extract_asset_crossorigin_modes()` (falling back to manifest SRI `integrity` and `.html` entries). `AppHandler` invalidates cached headers on `index.html` reload, and `transform_asset_urls()` prevents duplicate `crossorigin` attributes.
- `early_hints=False` (opt-in) sends ASGI `103 Early Hints` when the server advertises `http.response.early_hint`.
- SPA responses emit `MediaType.HTML` (single `charset=utf-8`), emit `Vary: Accept`, honor RFC 9110 `Accept` via `request_accepts_html()`, and isolate cached production HTML via `spa_cache_key_builder`.

| Asset | Cache Policy |
| --- | --- |
| `assets/*.js`, `assets/*.css` (hashed) | `max-age=31536000, immutable` |
| `manifest.json` | `no-cache` (blocked on static routes) |
| `index.html` | `no-cache` |
| `public/*` (favicon, images) | `max-age=86400` |

## CI Pipeline & Rollback

CI order: `assets install` -> `assets generate-types` -> `git diff --exit-code src/generated` -> `assets build` -> `assets deploy --no-build --dry-run` -> `assets deploy --no-build`. Never purge old hashed assets immediately; roll back by redeploying the previous Litestar image/manifest (or switching `ASSET_URL`). Never commit `dev_mode=True`, never long-cache `manifest.json`, and keep `build.sourcemap: "hidden"` with `include_sourcemaps=False`.
