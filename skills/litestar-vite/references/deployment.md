# litestar-vite — Deployment Reference

Production build, static hosting, and CDN patterns.

## Production Build

```bash
litestar assets update          # refresh within package.json ranges, when intended
litestar assets update --latest # deliberately ignore ranges
litestar assets build
```

Outputs (under `bundle_dir`):

```text
manifest.json or .vite/manifest.json
                                 URL → hashed-asset map
assets/main.<hash>.js            hashed JS bundles
assets/main.<hash>.css           hashed CSS bundles
<files from publicDir>           copied verbatim
```

## Production Toggles

```python
ViteConfig(
    dev_mode=False,
    runtime=RuntimeConfig(start_dev_server=False),
)
```

In production:

- `vite()` resolves URLs from `manifest.json`
- `vite_hmr()` becomes a no-op
- No proxy to Vite dev server

Manifest resolution checks `<bundle_dir>/<manifest_name>` first and then
`<bundle_dir>/.vite/<manifest_name>`. Keep the manifest beside the Litestar
runtime even when a CDN serves the hashed assets.

## Tauri v2 SPA Target (`0.35.0+`)

Share one SPA source tree between web and Tauri v2 builds using `TauriConfig`:

```python
from litestar_vite import RuntimeConfig, TauriConfig, ViteConfig

vite_config = ViteConfig(
    mode="spa",
    runtime=RuntimeConfig(host="127.0.0.1", port=1420),
    tauri=TauriConfig(
        conf_path="src-tauri/tauri.conf.json",
        frontend_dist="native-dist",
        public_dir=None,
    ),
    types=True,
)
```

Configure `build` in `src-tauri/tauri.conf.json` (`frontendDist` resolves relative to `conf_path`):

```json
{
  "build": {
    "beforeBuildCommand": "litestar assets build --target tauri",
    "beforeDevCommand": "litestar assets serve --target tauri",
    "devUrl": "http://127.0.0.1:1420",
    "frontendDist": "../native-dist"
  }
}
```

- Native builds emit relative asset URLs from a static root `index.html`, set `import.meta.env.LITESTAR_TARGET === "tauri"`, skip the web `publicDir`, manifest, `.litestar.json` bridge, and `virtual:litestar-static-props`, and track output ownership with a sibling lock/owner marker.
- `litestar assets serve --target tauri` requires a fixed Vite port (`strictPort`) and exact scheme, host, and port match against `build.devUrl`. `--production` is rejected on `--target tauri`.
- In `0.35.1+`, explicit web `assets build`, `assets serve`, and `assets deploy` invocations clear any ambient `LITESTAR_VITE_TAURI`.
- Bind native API calls to one validated origin via `createRoutes({ serverUrl, allowInsecureLoopback })` from generated `routes.ts` (HTTPS only unless `allowInsecureLoopback: true` for `localhost`, `127.0.0.1`, or `[::1]`). Use bearer tokens with `credentials: "omit"` and `redirect: "error"` on native clients rather than web cookies/CSRF.
- Run `litestar assets doctor --check` to verify the `tauri_target` check against declared settings.

## Static Hosting Options

### Litestar serves static (small/medium apps) or Granian native static (`0.30.1+`)

```python
from litestar import Litestar
from litestar_vite import RuntimeConfig, ViteConfig, VitePlugin

vite_config = ViteConfig(
    runtime=RuntimeConfig(set_static_folders=True),
    exclude_static_from_auth=True,
    dev_mode=False,
)

vite_plugin = VitePlugin(config=vite_config)
app = Litestar(plugins=[vite_plugin])
```

- `ViteConfig.exclude_static_from_auth=True` (default) attaches `opt={"exclude_from_auth": True}` directly to static route handlers (`0.30.1+`).
- Static route guards (`0.33.0+`) block direct requests to build metadata files (`manifest.json`, `.vite/manifest.json`, `ssr-manifest.json`, `.vite/ssr-manifest.json`, `.litestar.json`, `hot`, and configured `manifest_name` / `hot_file`).
- `vite_plugin.get_static_server_config()` returns `StaticServerConfig(placement=StaticPlacement.NATIVE | StaticPlacement.ASGI, mounts=(StaticServerMount(...),), reason=...)`. When `bundle_dir` contains build metadata (e.g. `manifest.json`), `0.34.0+` narrows `StaticPlacement.NATIVE` to mount only `<asset_url>/assets` against a clean non-empty `assets/` subdirectory and falls back to `StaticPlacement.ASGI` when no clean `assets/` directory exists (instead of exposing top-level bundle files natively). Non-dev static serving also no longer mounts `resource_dir` under `asset_url`. Granian 0.16+ (`GranianPlugin(static="auto")`) consumes `StaticPlacement.NATIVE` mounts when `dev_mode=False`, `set_static_folders=True`, `asset_url` is a local path prefix, and no custom `static_files_config` overrides are set.

### Reverse proxy (nginx, Caddy, Cloudflare)

Mount `bundle_dir` as a static volume; reverse proxy serves `/static/*` directly without hitting Litestar. Best for high-traffic apps.

### CDN (CloudFront, Cloudflare, Fastly)

Use the built-in fsspec deployer when the target has an fsspec backend:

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

Install the provider separately (`s3fs`, `gcsfs`, or `adlfs`), then preview and
apply:

```bash
litestar assets deploy --dry-run
litestar assets deploy
litestar assets deploy --storage gcs://my-bucket/assets --storage-option project=my-proj --no-delete
```

The command builds first, recursively compares nested bundle assets, uploads
changed files, and removes remote orphans when `delete_orphaned=True` (`VITE_DEPLOY_DELETE`). Use
`--no-build` only for an already verified bundle and `--no-delete` for
additive-only rollout.

## Cache Strategy & Preload Headers (`0.33.0+`)

`RuntimeConfig` ships production HTTP header defaults (also available programmatically via `ViteAssetLoader.render_preload_headers()`, `send_early_hints()`, and `EarlyHintsASGIResponse`):

- `immutable_cache_headers=True` (default): automatically attaches `Cache-Control: public, max-age=31536000, immutable` on hashed files served under `assets/`.
- `link_preload_headers=True` (default): emits RFC 8288 `Link` `modulepreload`/`preload` headers for entry scripts, chunks, and CSS on production HTML responses. `ViteAssetLoader.render_preload_headers(..., html=...)` inspects served HTML via `extract_asset_crossorigin_modes()` to match stylesheet `crossorigin` (`anonymous` / `use-credentials`) and falls back to manifest SRI `integrity` and `.html` entry detection; `AppHandler` invalidates cached preload headers whenever `index.html` reloads, Inertia prioritizes `spa_handler.get_preload_headers()` when active (otherwise passing rendered HTML), and `transform_asset_urls()` avoids adding duplicate `crossorigin` attributes.
- `early_hints=False` (opt-in): emits an ASGI `103 Early Hints` informational frame before `200 OK` when the ASGI server advertises `http.response.early_hint`.

| Asset | Cache TTL | Why |
| --- | --- | --- |
| `assets/*.js`, `assets/*.css` (hashed) | `max-age=31536000, immutable` | Hashed names → safe to cache forever |
| `manifest.json` | `no-cache` (blocked on static routes) | Must reflect latest deploy; never expose publicly via static route |
| `index.html` (template mode) | `no-cache` | References hashed assets via manifest |
| `public/*` (favicon, images) | `max-age=86400` | Stable but might change |

## CI Pipeline

```yaml
# Example (GitHub Actions)
- name: Install JS deps
  run: litestar --app app:app assets install

- name: Generate types
  run: litestar --app app:app assets generate-types

- name: Verify types are committed
  run: git diff --exit-code src/generated

- name: Build assets
  run: litestar --app app:app assets build

- name: Preview CDN sync
  run: litestar --app app:app assets deploy --no-build --dry-run

- name: Deploy CDN assets
  run: litestar --app app:app assets deploy --no-build
```

## Multi-Region / Edge

For edge deployments (Cloudflare Workers, Vercel Edge):

- Build assets in CI
- Push to edge KV or R2
- Set `ASSET_URL` to the edge URL
- Litestar runs in origin region; assets served from edge
- `manifest.json` deployed alongside Litestar (in origin) so URL resolution is consistent

## Rollback

Because assets are hashed, old versions remain valid as long as they're still hosted. To roll back:

1. Deploy old Litestar code (which references old `manifest.json`).
2. Old hashed assets must still be reachable on CDN — never purge by hash.
3. Set `ASSET_URL` to the old version dir if using versioned dirs.

## Pitfalls

- **Forgetting `dev_mode=False` in prod** — proxies to a non-existent Vite server.
- **`manifest.json` cached too long** — new deploys reference hashed files, but old manifest still served, so browsers fetch wrong filenames.
- **Purging old hashed assets** — breaks rollbacks and clients with stale tabs.
- **Mismatched `base` in dev vs prod** — prefer always reading from `process.env.ASSET_URL` with a sensible default.
- **Deploying without a dry run** — remote orphan deletion may remove assets
  still referenced by another release. Review `assets deploy --dry-run` first.
