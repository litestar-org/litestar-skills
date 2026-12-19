# litestar-vite — TypeGen Reference

End-to-end type generation from the Litestar backend to TypeScript.

## What Gets Generated

| Output | Source | Purpose |
| --- | --- | --- |
| `openapi.json` | Litestar OpenAPI schema | Source of truth for SDK + schemas |
| `routes.json` | Route metadata | JSON consumed by `litestar-vite-plugin` |
| `routes.ts` | Route registry + `app.csrf_config` | Typed URL builder (`route()`, `wsRoute()`, `createRoutes()`) + `CSRF_COOKIE_NAME` and `CSRF_HEADER_NAME` constants (`0.31.0+`, `0.35.0+`) |
| `api/` | Litestar OpenAPI schema | hey-api `types.gen.ts`, schemas, SDK functions, and fetch client |
| `schemas.ts` | Route metadata plus hey-api types | `FormInput`, `FormResponse`, and `SuccessResponse` route helpers |
| `inertia-pages.json` | Inertia handler metadata | JSON consumed by `litestar-vite-plugin` |
| `page-props.ts` | Inertia page-prop types | Typed props for Inertia page components |
| `static-props.ts` | `.litestar.json` `staticProps` | Typed default and named exports for static bridge values (`virtual:litestar-static-props`) |
| `asyncapi.json` | `AsyncAPIPlugin` (`litestar-asyncapi`) + Channels / WebSocket / SSE routes | AsyncAPI 3.0/3.1 specification (defaults missing `asyncapi` version to `"3.1.0"`) when `AsyncAPIPlugin` is registered and `generate_channels=True` |
| `channels.ts` | `asyncapi.json` | Generated `RealtimeChannels`, `ChannelKey`, `ChannelAddress`, and `CHANNEL_METADATA` consumed by `createTypedChannels()` |

## Configuration

```python
from litestar_vite import TypeGenConfig

TypeGenConfig(
    generate_zod=False,
    generate_sdk=True,
    generate_routes=True,
    generate_schemas=True,
    generate_page_props=True,
    generate_channels=True,
    global_route=False,
    only_routes=(),
    exclude_routes=(),
    fail_on_error=None,
    output="src/generated",
)
```

`generate_channels=True` is enabled by default and exports `asyncapi.json` (honoring `app.type_encoders` when `serializer=None` and recognizing `media_type="text/event-stream"` plus union/generic `ServerSentEvent` returns during stale-output checks) and `channels.ts` whenever `AsyncAPIPlugin` (`from litestar_asyncapi import AsyncAPIPlugin`, install via `litestar-vite[asyncapi]`) is registered on the `Litestar` app (removing stale outputs when absent). `normalize_asyncapi_document()` defaults missing `asyncapi` versions to `"3.1.0"`, applies RFC 6901 pointer escaping, and rewrites `#/channels/*` pointers inside messages, payloads, and `components`. The JS emitter handles Draft07 `type` arrays, `const`, tuples (`maxItems`/`additionalItems`), `MultiFormatSchema` wrappers, boolean schemas (`true` -> `unknown`, `false` -> `never`), empty objects with `additionalProperties: false` (`Record<string, never>`), `operation.reply`, and `#/components/messages/*` refs:

```python
from litestar_vite import TypeGenConfig

TypeGenConfig(
    output="src/generated",
    generate_channels=True,
    asyncapi_path="src/generated/asyncapi.json",
    channels_ts_path="src/generated/channels.ts",
)
```

## CLI

```bash
litestar assets generate-types              # generate everything enabled
litestar assets export-routes               # routes.json metadata
litestar assets export-routes --only users,posts --except admin
litestar assets export-routes --typescript  # routes.ts only
```

The Python pipeline exports and validates metadata first (`openapi.json`, `routes.json`, `routes.ts`, `inertia-pages.json`, and `asyncapi.json` when enabled). In `0.35.1+`, `litestar assets build` and `litestar assets generate-types` validate route names before writing `.litestar.json` or removing stale AsyncAPI outputs. It then runs `extra_commands` via the configured JS executor (`node_modules/.bin`, `npx`, `bunx`, `pnpm dlx`, `yarn dlx`, or `deno run`). Finally, it invokes `litestar-vite-typegen` directly from `node_modules/.bin` or `PATH` (in `0.34.0+`, `litestar assets generate-types` fails if the binary is absent rather than falling back to `npx`).

Under monorepo workspaces, CLI commands and `ViteDoctor` search nearest-first across `find_node_modules_dirs(root)` (bounded inclusively by the nearest workspace manifest — `package.json#workspaces`, `pnpm-workspace.yaml`, `deno.json#workspace` — or VCS root `.git`/`.hg`/`.jj`; a non-JS shim in a child `.bin` stops fallback). Under Bun, SDK generation resolves `@hey-api/openapi-ts` and `zod` from local or hoisted workspace `node_modules` directly (bypassing Bun's global auto-install cache) and prints the pinned install command when missing because `bunx` cannot invoke two pinned packages at once.

### Route Name Stability & Schema-Hidden Opt-In (`0.35.0+` / `0.35.1+`)

- **Collision rejection**: Two distinct handlers sharing one generated route name raise `RouteNameCollisionError` (subclass of `ValueError`, re-exported from `litestar_vite.codegen` in `0.35.1+`) and preserve existing artifacts. Give conflicting handlers explicit, unique `name=` values. A single handler mounted on multiple paths keeps its generated aliases.
- **Schema-hidden opt-in**: Routes with `include_in_schema=False` stay omitted by default. Set handler-level `opt={"litestar_vite_route": "<handler-name>"}` matching the handler's explicit `name=` (ignored if inherited from a router, controller, or app layer) to export its URL and inline Inertia page-prop types without adding private models to OpenAPI. Opted-in entries carry `"openapi": false` in `routes.json` and are excluded from SDK operation mappings in `schemas.ts`. `TypeGenConfig.only_routes` / `exclude_routes` apply after eligibility.
- **OpenAPI prefix matching (`0.35.1+`)**: Schema mount exclusion matches on a segment boundary, so schema-visible routes like `/schemas` and `/schema-status` remain exported.
- **Strict TypeScript (`0.35.0+`)**: Generated `routes.ts` compiles under `strict` and `noUncheckedIndexedAccess`, including when no routes are exported.

## Frontend Use

### Routes & CSRF Constants (`0.31.0+`)

When `app.csrf_config` is configured on the Litestar app, `routes.ts` exports `CSRF_COOKIE_NAME` and `CSRF_HEADER_NAME` (empty strings when CSRF is disabled). Pass them as static fallbacks when `window.__LITESTAR_CSRF_*__` globals are not injected:

```ts
import { CSRF_COOKIE_NAME, CSRF_HEADER_NAME, route } from "@/generated/routes"
import { csrfFetch, csrfHeaders, getCsrfHeaderName, getCsrfToken } from "litestar-vite-plugin/helpers"

const url = route("users:get", { id: 123 })
// → "/api/users/123"

const token = getCsrfToken({ cookieName: CSRF_COOKIE_NAME })
const header = getCsrfHeaderName(CSRF_HEADER_NAME)
const headers = csrfHeaders({ "Content-Type": "application/json" }, { headerName: CSRF_HEADER_NAME, cookieName: CSRF_COOKIE_NAME })
await csrfFetch(url, { method: "POST", headers })
```

Route names come from Litestar handler `name=` parameters. Set `TypeGenConfig(global_route=True)` if you also want `window.route` registered globally.

For Tauri or cross-origin clients (`0.35.0+`), bind `route`, `route.ws`, and `wsRoute` to one validated API origin via `createRoutes()`:

```ts
import { createRoutes } from "@/generated/routes"

const { route, wsRoute } = createRoutes({
  serverUrl: "https://api.example.com",
  allowInsecureLoopback: false,
})
const apiUrl = route("users:get", { id: 123 })
const socketUrl = wsRoute("ws_notifications")
```

`serverUrl` must be an HTTPS origin with no credentials, path prefix, query, fragment, or whitespace. Set `allowInsecureLoopback: true` only for HTTP on `localhost`, `127.0.0.1`, or `[::1]` during local development.

### OpenAPI Types and SDK

```ts
import type { User } from "@/generated/api"
import { listUsers } from "@/generated/api"

const response = await listUsers()
```

### Route Request and Response Helpers

```ts
import type {
  FormInput,
  FormResponse,
  SuccessResponse,
} from "@/generated/schemas"

type LoginInput = FormInput<"auth:login">
type LoginCreated = SuccessResponse<"auth:login">
type LoginBadRequest = FormResponse<"auth:login", 400>
```

### Typed Realtime Channels

When `generate_channels=True`, `channels.ts` exports `RealtimeChannels`, `ChannelKey`, `ChannelAddress`, and `CHANNEL_METADATA` derived from `ChannelsPlugin`, `@websocket`, `websocket_listener`, and `ServerSentEvent` routes. Pass `CHANNEL_METADATA` directly or wrap it in `TypedChannelsConfig` (`{ basePath, metadata: CHANNEL_METADATA }`):

```ts
import { createTypedChannels } from "litestar-vite-plugin/helpers"
import { CHANNEL_METADATA, type RealtimeChannels } from "@/generated/channels"

const channels = createTypedChannels<RealtimeChannels>({
  basePath: "/ws",
  metadata: CHANNEL_METADATA,
})
const stream = channels.stream("notifications", {
  onEvent: (event) => console.log(event),
})
stream.connect()
```

## CI Integration

Generated files should either be:

1. **Committed and verified in CI**: regenerate in CI and `git diff --exit-code`. If diff, fail.
2. **Generated in CI before build**: not committed; CI runs `litestar assets generate-types` before `npm run build`.

Pattern (1) is preferred — diffs surface in PR review.

## Triggers

| Change | Re-trigger needed |
| --- | --- |
| Add/change a route handler or `CSRFConfig` | yes (`routes.json` and `routes.ts`) |
| Add/change a Pydantic / msgspec DTO | yes (`openapi.json`, `api/`, and `schemas.ts`) |
| Change Inertia handler / page name | yes (`inertia-pages.json` and `page-props.ts`) |
| Add/change `ChannelsPlugin`, WebSocket, or SSE route (`0.32.0+`) | yes (`asyncapi.json` and `channels.ts`) |
| Refactor internal modules | no (if no API surface change) |

## Pitfalls

- **Out-of-date types ⇒ runtime errors**. Always regenerate before `npm run build` in CI.
- **Frontend imports stale generated/**. Add `.gitignore` if generating in CI; otherwise commit and verify.
- **Inertia page-prop generation requires page handlers to use `component=` or Inertia response helpers** — generic JSON handlers won't appear in `inertia-pages.json`.
- **Generation failure semantics differ by command**. Production builds fail by
  default; dev-server generation warns. Set `fail_on_error=False` only when a
  warn-only production build is intentional.
- **hey-api owns `output/api/`**. Do not place handwritten files there because
  `@hey-api/openapi-ts` clears its output directory.
