# litestar-vite — HMR Reference

- [Single-Port Proxy Architecture](#single-port-proxy-architecture)
- [Vite 8.1+ HMR Config Shape](#vite-81-hmr-config-shape)
- [Common Issues](#common-issues)
- [Debugging Checklist](#debugging-checklist)

## Single-Port Proxy Architecture

Browser HTTP and HMR WebSocket traffic stay on the Litestar origin (`:8000`):

1. `litestar run` (or `litestar assets serve`, which honors `ViteConfig.is_dev_mode` including `debug=True`, preserves `runtime.host`/`port`, and clears `LITESTAR_VITE_TAURI` on web runs) starts Vite when `start_dev_server=True`.
2. Python writes `.litestar.json`; the JS plugin writes `hot_file` only after the dev server starts listening (avoiding startup `502` responses).
3. `ViteProxyMiddleware` proxies assets and `/static/vite-hmr` over AnyIO byte-streaming and `httpx2` (`trust_env=False`).

- `InertiaMiddleware`, `ProxyHeadersMiddleware`, `ViteProxyMiddleware`, and `SSRProxyMiddleware` subclass `litestar.middleware.ASGIMiddleware` (no `app` param). Wire configured instances directly instead of `DefineMiddleware` or bare classes.
- `ViteProxyMiddleware`, `SSRProxyMiddleware`, and `create_ssr_http_proxy_handler()` forward request bodies for HTTP `QUERY` (RFC 10008); `create_ssr_http_proxy_handler()` registers `HttpMethod.QUERY` when exposed by Litestar.
- `ViteProxyMiddleware` passes through `node_modules/.pnpm`, `node_modules/.vite`, and `.yarn` while blocking `.litestar.json`, `.env*`, `.git`, and dot-prefixed final segments.
- `create_hmr_target_getter` checks `<hotfile>.hmr` (e.g. `hot.hmr`) before falling back to the main hotfile.
- Legacy `VITE_PROXY_MODE=direct` warns and maps to `"vite"`.
- For secondary HTML documents opened outside the app origin via `ViteAssetLoader.resolve_html_entry()`, pass `absolute_dev_asset_urls=True`.
- Keep `{{ vite_hmr() }}` before `{{ vite(...) }}` in Jinja templates for React Fast Refresh and HMR client injection.

## Vite 8.1+ HMR Config Shape

Vite 8.1 moved HMR network fields from `server.hmr.*` to `server.ws.*`. Omit explicit network overrides in proxy mode unless the bridge-derived values must change:

```ts
export default defineConfig({
  server: {
    ws: { host: "localhost", path: "vite-hmr", clientPort: 8000, protocol: "ws" },
  },
})
```

- Vite 8.1+: `host`, `port`, `clientPort`, `path`, `protocol`, `timeout` go under `server.ws`.
- Vite 7 / 8.0: keep those fields under `server.hmr`.
- Disabling HMR stays `server.hmr = false`.

## Common Issues

| Symptom | Cause | Fix |
| --- | --- | --- |
| Stale prod URLs in dev | `hotFile` JS override disagrees with `paths.hot_file`, Vite stopped, or `dev_mode=False` | Remove JS `hotFile` override; confirm Vite started |
| Port conflict / dead HMR after restart | Explicit public-origin override | Remove overrides; proxy re-reads hotfile by mtime |
| Vite 8.1 deprecation warning | Network options under `server.hmr` | Move to `server.ws` or let `litestar-vite-plugin` emit them |
| Full reloads on every edit | Module top-level side effects, missing React plugin, or missing `import.meta.hot` boundary | Isolate side effects and verify framework plugin |
| WebSocket fails directly to Vite port | User `server.origin`, `server.hmr`, or `server.ws` bypasses proxy | Remove overrides so HMR routes through Litestar |

## Debugging Checklist

- [ ] Load the Litestar origin, not the internal Vite port
- [ ] `hot_file` exists during dev and `vite_hmr()` renders a `<script>` tag
- [ ] Network tab shows JS and HMR WS traffic on the Litestar origin with `[vite] connected`
- [ ] Vite 8.1+ overrides use `server.ws`
