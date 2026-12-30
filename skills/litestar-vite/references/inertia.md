# litestar-vite — Inertia.js Reference

- [Protocol & Page Envelope](#protocol--page-envelope)
- [Backend Setup](#backend-setup)
- [Route Handlers & Prop Bags](#route-handlers--prop-bags)
- [Shared Props & Flash Messages](#shared-props--flash-messages)
- [Redirects](#redirects)
- [Client Adapters & SSR Worker](#client-adapters--ssr-worker)
- [Forms & Scoped Error Bags](#forms--scoped-error-bags)

`litestar-vite` integrates Inertia.js (generated scaffolds target Inertia v3) in `hybrid` mode (`mode="hybrid"`, alias `mode="inertia"`). For prop wrappers and pagination see [inertia-deferred-and-merge-props.md](inertia-deferred-and-merge-props.md); for Precognition, error masking, `InertiaRequest`, and circuit breakers see [inertia-advanced-patterns.md](inertia-advanced-patterns.md). For Litestar routing/DI basics, see sibling `litestar` skill.

## Protocol & Page Envelope

1. **Initial visit**: Returns `text/html`. With `use_script_element=True` (default), page JSON is embedded in `<script type="application/json" id="app_page" data-page="app">` via `escape_json_for_html` (`inertia_page` is exposed as Jinja `Markup`). With `False`, JSON is escaped into `<div id="app" data-page="...">`.
2. **Subsequent visits**: Requests send `X-Inertia: true` and `X-Inertia-Version`; responses return JSON with `X-Inertia: true`.
3. **Top-level keys**: `component`, `props` (contains `errors`, shared props, page props), `url`, `version`, `flash` (always a top-level dict, `{}` when empty, never inside `props`), `encryptHistory`, `clearHistory`, `deferredProps` (initial renders only), `onceProps`, `mergeProps`, `prependProps`, `deepMergeProps`, `matchPropsOn`, and `scrollProps` (keyed by returned data prop name).

## Backend Setup

Register one `VitePlugin` with `inertia=True` or `InertiaConfig(...)`. Never register a standalone `InertiaPlugin`. `InertiaMiddleware` subclasses `litestar.middleware.ASGIMiddleware` (`scopes=(ScopeType.HTTP,)`); wire `InertiaMiddleware()` directly when configuring manually. On Litestar 3.0, `InertiaConfig` is also registered as a typed DI provider in the outermost `dependency_scopes`.

```python
from litestar import Litestar
from litestar.middleware.session.client_side import CookieBackendConfig
from litestar_vite import InertiaConfig, InertiaSSRConfig, PathConfig, TypeGenConfig, ViteConfig, VitePlugin
from litestar_vite.config import InertiaTypeGenConfig

vite = VitePlugin(
    config=ViteConfig(
        mode="hybrid",
        paths=PathConfig(resource_dir="resources"),
        inertia=InertiaConfig(
            root_template="base.html",
            extra_static_page_props={"appName": "Acme"},
            extra_session_page_props={"currentUser": CurrentUser},
            shared_page_prop_types={"auth": AuthContext, "permissions": Permissions | None},
            use_script_element=True,
            precognition=True,
            type_gen=InertiaTypeGenConfig(include_default_auth=True, include_default_flash=True),
            ssr=InertiaSSRConfig(enabled=True, timeout=2.0, target_selector="#app"),
        ),
        types=TypeGenConfig(generate_page_props=True, output="resources/generated"),
    )
)
app = Litestar(plugins=[vite], middleware=[CookieBackendConfig(secret=b"dev-only-secret-32-chars-minimum").middleware])
```

| Option | Default | Purpose |
| --- | --- | --- |
| `root_template` | `"index.html"` | Root HTML/Jinja shell |
| `component_opt_keys` | `("component", "page")` | Route `opt` keys holding component name |
| `redirect_unauthorized_to` | `None` | Target for 401/403 redirects (falls back to `?error=` without writable session) |
| `redirect_404` | `None` | Target for 404/405 redirects |
| `extra_static_page_props` | `{}` | Static props merged into every page |
| `extra_session_page_props` | `set()` | Session keys copied into props; prefer `dict[str, type]` for exact TS types |
| `shared_page_prop_types` | `None` | Types for props pushed via `share()` (emitted into `inertia.d.ts`) |
| `encrypt_history` | `False` | Encrypt browser history state via Web Crypto API |
| `use_script_element` | `True` | Use `<script type="application/json">` bootstrap (~37% smaller) |
| `precognition` | `False` | Enable `@precognition` validation handling |
| `type_gen` | `None` (`InertiaTypeGenConfig()`) | Toggle default `auth` and `flash` ambient types |
| `ssr` | `None` | `InertiaSSRConfig` or `bool` |

**Session optionality**: Direct `InertiaResponse` renders work without session middleware via request-local `InertiaTransientState`. Redirects (`InertiaRedirect`, `InertiaBack`, `InertiaExternalRedirect`) and `extra_session_page_props` require writable session middleware to persist staged flashes, errors, shared props, or `clear_history`.

Schema-hidden Inertia routes (`include_in_schema=False`) opt into inline prop-type export via handler-level `opt={"litestar_vite_route": "<handler-name>"}` matching `name=`.

## Route Handlers & Prop Bags

Handlers with `component=` / `page=` may return `dict`, `msgspec.Struct` (encoded via `msgspec.to_builtins()`, preserving `rename="camel"` and `msgspec.field(name=...)`), dataclass, Pydantic `BaseModel`, `PaginationContainer`, or `InertiaResponse`. Top-level fields are extracted shallowly so nested prop wrappers (`defer`, `lazy`, `optional`, `once`, `always`, `merge`) remain intact. Scalar returns nest under `props["content"]`.

```python
import msgspec
from litestar import get
from litestar_vite.inertia import defer
from litestar_vite.inertia.helpers import DeferredProp


class DashboardProps(msgspec.Struct, rename="camel"):
    analytics: DeferredProp[dict[str, int]]
    can_export: bool = False


@get("/dashboard", component="dashboard/Index")
async def dashboard(service) -> DashboardProps:
    return DashboardProps(analytics=defer("analytics", service.compute_analytics), can_export=True)
```

## Shared Props & Flash Messages

Read shared props from `usePage().props`; read flashes from top-level `usePage().flash` (`Record<string, string[]>`), never `usePage().props.flash`.

```python
from litestar import Request, get, post
from litestar_vite.inertia import InertiaBack, InertiaResponse, error, flash, only, share


@get("/dashboard", component="Dashboard")
async def dashboard(request: Request) -> InertiaResponse:
    share(request, "auth", {"user": request.user})
    return InertiaResponse(content={"summary": await load_summary()}, prop_filter=only("summary"))


@post("/users")
async def create_user(request: Request, data: UserCreate) -> InertiaBack:
    if await email_exists(data.email):
        error(request, "email", "Email already exists")
        return InertiaBack(request)
    await save_user(data)
    flash(request, "User created.", category="success")
    return InertiaBack(request)
```

```tsx
import { usePage } from "@inertiajs/react"

export function FlashBanner() {
  const { flash } = usePage()
  return (
    <>
      {flash.success?.map((msg, i) => <div key={i}>{msg}</div>)}
      {flash.error?.map((msg, i) => <div key={i}>{msg}</div>)}
    </>
  )
}
```

## Redirects

| Class | Behavior |
| --- | --- |
| `InertiaRedirect(request, redirect_to)` | Allows only leading-slash relative or same-origin HTTP(S) URLs (prevents open redirects). `307` for `GET`, `303` for mutations. Returns `409` with `X-Inertia-Redirect` if target contains `#fragment` on an Inertia request. Persists staged state to session automatically. |
| `InertiaBack(request)` | Redirects to validated same-origin `Referer` (fallback `request.base_url`). |
| `InertiaExternalRedirect(request, redirect_to)` | Cross-origin target (OAuth, Stripe). Returns `409` + `X-Inertia-Location` for Inertia visits, `307`/`303` + `Location` otherwise. |

## Client Adapters & SSR Worker

Use `litestar-vite-plugin` in `vite.config.ts` (never add `@inertiajs/vite`). Pass `csrfHeaders()` in `defaults.visitOptions` because `useForm` omits CSRF headers.

```tsx
// React (resources/app.tsx)
import { createInertiaApp } from "@inertiajs/react"
import { createRoot, hydrateRoot } from "react-dom/client"
import { csrfHeaders } from "litestar-vite-plugin/helpers"
import { resolvePageComponent } from "litestar-vite-plugin/inertia-helpers"

createInertiaApp({
  resolve: (name) => resolvePageComponent(`./pages/${name}.tsx`, import.meta.glob("./pages/**/*.tsx")),
  defaults: { visitOptions: (_href, options) => ({ headers: csrfHeaders(options.headers ?? {}) }) },
  setup({ el, App, props }) {
    if (el.hasChildNodes()) hydrateRoot(el, <App {...props} />)
    else createRoot(el).render(<App {...props} />)
  },
})
```

- **Vue 3**: Same pattern with `@inertiajs/vue3` and `createApp({ render: () => h(App, props) }).use(plugin).mount(el)`.
- **Svelte 5**: Use `resolvePageModule` from `litestar-vite-plugin/inertia-helpers` (`resolvePageComponent` also preserves `.svelte` module wrappers) with `mount(App, { target: el, props })`.
- **Inertia v2 clients**: Add `future: { useScriptElementForInitialPage: true }` under `defaults` (client + SSR) or set `InertiaConfig(use_script_element=False)`.

```tsx
// SSR worker entrypoint (resources/ssr.tsx)
import type { Page } from "@inertiajs/core"
import { createInertiaApp } from "@inertiajs/react"
import { renderToString } from "react-dom/server"
import { resolvePageComponent } from "litestar-vite-plugin/inertia-helpers"
import { startSsrWorker } from "litestar-vite-plugin/ssr-worker"

const pages = import.meta.glob("./pages/**/*.tsx")

export default async function render(page: Page) {
  return createInertiaApp({
    page,
    render: renderToString,
    resolve: (name) => resolvePageComponent(`./pages/${name}.tsx`, pages),
    setup: ({ App, props }) => <App {...props} />,
  })
}

if (!import.meta.env?.DEV) startSsrWorker({ render })
```

## Forms & Scoped Error Bags

```tsx
import { useForm } from "@inertiajs/react"

export function CreateProject() {
  const { data, setData, post, processing, errors } = useForm({ name: "" })
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    post("/projects", { errorBag: "createProject" })
  }
  return (
    <form onSubmit={submit}>
      <input value={data.name} onChange={(e) => setData("name", e.target.value)} />
      {errors.name && <span>{errors.name}</span>}
      <button type="submit" disabled={processing}>Create</button>
    </form>
  )
}
```

Passing `errorBag` sends `X-Inertia-Error-Bag`, scoping validation errors under `props.errors.createProject`. `ValidationException` (422), `HTTP_400_BAD_REQUEST`, and `PermissionDeniedException` automatically extract field errors, flash detail, and return `InertiaBack(request)`.
