# litestar-vite — TypeGen Reference

- [Generated Outputs](#generated-outputs)
- [Configuration & AsyncAPI](#configuration--asyncapi)
- [CLI & Workspace Resolution](#cli--workspace-resolution)
- [Route Collisions & Schema-Hidden Opt-In](#route-collisions--schema-hidden-opt-in)
- [Frontend Usage](#frontend-usage)
- [CI Integration & Pitfalls](#ci-integration--pitfalls)

## Generated Outputs

| Output | Source | Purpose |
| --- | --- | --- |
| `openapi.json` | Litestar OpenAPI schema | Source for SDK and `schemas.ts` |
| `routes.json` | Route metadata | Consumed by `litestar-vite-plugin` |
| `routes.ts` | Route registry + `app.csrf_config` | `route()`, `wsRoute()`, `createRoutes()`, `CSRF_COOKIE_NAME`, `CSRF_HEADER_NAME` |
| `api/` | OpenAPI schema | hey-api `types.gen.ts`, SDK functions, fetch client (owned by `@hey-api/openapi-ts`) |
| `schemas.ts` | Route metadata + hey-api types | `FormInput`, `FormResponse`, `SuccessResponse` |
| `inertia-pages.json` | Inertia handler metadata | Consumed by `litestar-vite-plugin` |
| `page-props.ts` | Inertia page-prop metadata | Typed props for Inertia pages |
| `static-props.ts` | `.litestar.json` `staticProps` | Typed exports for `virtual:litestar-static-props` |
| `asyncapi.json` | `AsyncAPIPlugin` + WS/SSE/Channels routes | AsyncAPI 3.0/3.1 spec (default `"3.1.0"`) |
| `channels.ts` | `asyncapi.json` | `RealtimeChannels`, `ChannelKey`, `ChannelAddress`, `CHANNEL_METADATA` |

## Configuration & AsyncAPI

```python
from litestar_vite import TypeGenConfig

TypeGenConfig(
    output="src/generated",
    generate_sdk=True,
    generate_zod=False,
    generate_routes=True,
    generate_schemas=True,
    generate_page_props=False,
    generate_channels=True,
    global_route=False,
    only_routes=(),
    exclude_routes=(),
    fail_on_error=None,
)
```

`generate_channels=True` exports `asyncapi.json` and `channels.ts` whenever `AsyncAPIPlugin` (`litestar-vite[asyncapi]`) is registered, removing stale outputs when absent. `export_asyncapi()` applies `app.type_encoders` when `serializer=None`; stale-output checks recognize `media_type="text/event-stream"` and union/generic `ServerSentEvent` returns. `normalize_asyncapi_document()` defaults missing `asyncapi` versions to `"3.1.0"`, applies RFC 6901 pointer escaping, and rewrites `#/channels/*` pointers inside messages, payloads, and `components`. `channels.ts` codegen supports Draft07 `type` arrays, `const`, tuples (`maxItems`/`additionalItems`), `MultiFormatSchema`, boolean schemas (`true` -> `unknown`, `false` -> `never`), empty objects with `additionalProperties: false` (`Record<string, never>`), `operation.reply`, and `#/components/messages/*`.

## CLI & Workspace Resolution

```bash
litestar assets generate-types
litestar assets export-routes --only users,posts --except admin
litestar assets export-routes --typescript
```

Both `assets build` and `assets generate-types` validate route names before writing `.litestar.json` or deleting stale AsyncAPI outputs. `litestar-vite-typegen` must exist in `node_modules/.bin` or `PATH` (there is no `npx` fallback).

In monorepos, CLI commands and `ViteDoctor` search nearest-first via `find_workspace_search_dirs()` / `find_node_modules_dirs()`, stopping inclusively at the nearest workspace manifest (`package.json#workspaces`, `pnpm-workspace.yaml`, `deno.json#workspace`) or VCS root (`.git`, `.hg`, `.jj`). A non-JS shim in a child `.bin` stops fallback. Under Bun, SDK generation resolves `@hey-api/openapi-ts` and `zod` from local/workspace `node_modules` directly (skipping Bun's global auto-install cache) and prints the pinned install command when missing.

## Route Collisions & Schema-Hidden Opt-In

- **Collisions**: Two distinct handlers sharing one generated route name raise `RouteNameCollisionError` (subclass of `ValueError`, exported from `litestar_vite.codegen`) without modifying artifacts. Assign explicit unique `name=` values. A single handler mounted on multiple paths keeps its aliases.
- **Schema-hidden opt-in**: Routes with `include_in_schema=False` stay excluded by default. Set handler-level `opt={"litestar_vite_route": "<handler-name>"}` matching `name=` (ignored if inherited) to emit URL and inline Inertia prop types (`"openapi": false` in `routes.json`, omitted from SDK mappings in `schemas.ts`). `only_routes` / `exclude_routes` apply afterward.
- **Prefix boundary**: OpenAPI schema mount exclusion matches on segment boundaries, keeping `/schemas` and `/schema-status` exported.
- **Strict TS**: Generated `routes.ts` compiles under `strict` and `noUncheckedIndexedAccess`, including when zero routes are exported.

## Frontend Usage

```ts
import { CSRF_COOKIE_NAME, CSRF_HEADER_NAME, createRoutes, route } from "@/generated/routes"
import { csrfFetch, csrfHeaders, getCsrfHeaderName, getCsrfToken } from "litestar-vite-plugin/helpers"

const url = route("users:get", { id: 123 })
const token = getCsrfToken({ cookieName: CSRF_COOKIE_NAME })
const header = getCsrfHeaderName(CSRF_HEADER_NAME)
const headers = csrfHeaders({ "Content-Type": "application/json" }, { headerName: CSRF_HEADER_NAME, cookieName: CSRF_COOKIE_NAME })
await csrfFetch(url, { method: "POST", headers })

const api = createRoutes({ serverUrl: "https://api.example.com", allowInsecureLoopback: false })
const remoteUrl = api.route("users:get", { id: 123 })
const socketUrl = api.wsRoute("ws_notifications")
```

- `CSRF_COOKIE_NAME` and `CSRF_HEADER_NAME` are emitted from `app.csrf_config` (empty strings when CSRF is disabled) as fallbacks when `window.__LITESTAR_CSRF_*__` globals are absent.
- `createRoutes({ serverUrl, allowInsecureLoopback })` requires HTTPS origins with no credentials, path prefix, query, fragment, or whitespace; allow HTTP only on `localhost`, `127.0.0.1`, or `[::1]` with `allowInsecureLoopback: true`.
- `csrfFetch()` restricts targets to same-origin (`document.baseURI`) or explicit `trustedOrigins`.

```ts
import { listUsers, type User } from "@/generated/api"
import type { FormInput, FormResponse, SuccessResponse } from "@/generated/schemas"
import { createTypedChannels } from "litestar-vite-plugin/helpers"
import { CHANNEL_METADATA, type RealtimeChannels } from "@/generated/channels"

const users: User[] = (await listUsers()).data ?? []
type LoginInput = FormInput<"auth:login">
type LoginCreated = SuccessResponse<"auth:login">
type LoginBadRequest = FormResponse<"auth:login", 400>

const channels = createTypedChannels<RealtimeChannels>({ basePath: "/ws", metadata: CHANNEL_METADATA })
const stream = channels.stream("notifications", { onEvent: (ev) => console.log(ev) })
stream.connect()
```

## CI Integration & Pitfalls

Preferred CI pattern: commit generated files, re-run `litestar assets generate-types` in CI, and fail on `git diff --exit-code`.

- Regenerate on changes to route handlers, `CSRFConfig`, DTOs, Inertia `component=` handlers, or Channels/WS/SSE routes.
- Production builds fail on typegen errors by default; dev warns. Set `fail_on_error=False` only for deliberate warn-only builds.
- Never place handwritten files inside `output/api/`; `@hey-api/openapi-ts` clears that directory.
- On Litestar 3.0, codegen uses Litestar 3's OpenAPI registry and handles single-item `allOf` wrappers automatically.
