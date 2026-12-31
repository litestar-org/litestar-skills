# litestar-vite — Modes & Templates

- [Decision Matrix](#decision-matrix)
- [Supported Templates](#supported-templates)
- [SPA Mode](#spa-mode)
- [Template & HTMX Mode](#template--htmx-mode)
- [Hybrid (Inertia) Mode](#hybrid-inertia-mode)
- [Framework Mode](#framework-mode)
- [Secondary HTML Entrypoints](#secondary-html-entrypoints)
- [UI Component Fragments & Islands](#ui-component-fragments--islands)
- [Shared Conventions](#shared-conventions)

## Decision Matrix

| Use Case | Mode | Key Setup |
| --- | --- | --- |
| Full client-side routing + JSON API | `spa` | `dev_mode` env-toggle; manifest in prod |
| Server-rendered Jinja2/Mako with JS/CSS assets | `template` | `TemplateConfig` + `JinjaTemplateEngine` |
| HTMX hypermedia with Vite assets | `template` (`htmx` alias) | Add `HTMXPlugin()` (sibling `litestar-htmx` skill) |
| Server routes returning JS page components | `hybrid` (`inertia` alias) | `ViteConfig(inertia=InertiaConfig(...))` |
| Nuxt, SvelteKit 3, or Astro 7 owns HTML | `framework` (`ssr`/`ssg` aliases) | Framework owns rendering; Litestar serves API |
| Angular CLI or non-Vite dev server | `framework` (`external` alias) | Requires `RuntimeConfig(external_dev_server=...)` |

Aliases `htmx`, `inertia`, `ssr`, `ssg`, and `external` normalize silently at `ViteConfig` construction.

## Supported Templates

Prefer `litestar assets init --template <name>` (`--no-prompt` for automation, `--overwrite` only after reviewing collisions). All 21 shipped templates:

- **React**: `react`, `react-router`, `react-tanstack`, `react-inertia`, `react-inertia-jinja`
- **Vue**: `vue`, `vue-inertia`, `vue-inertia-ssr`, `vue-inertia-jinja`, `vue-inertia-jinja-ssr`
- **Svelte**: `svelte`, `svelte-inertia`, `svelte-inertia-jinja`, `sveltekit`
- **SSR/SSG frameworks**: `nuxt`, `astro`
- **HTMX / Jinja**: `htmx`, `jinja-htmx`, `htmx-no-jinja`
- **Angular**: `angular`, `angular-cli`

Standalone SPA templates (`react`, `react-router`, `react-tanstack`, `vue`, `svelte`, `angular`) wire `registerPreloadErrorHandler()` automatically. Template scaffolding targets Vite 8.x, Inertia 3.x, Svelte 5 / SvelteKit 3, Astro 7, Vue 3.5, React 19, and Angular 22.

## SPA Mode

Client-side router owns navigation; Litestar serves the JSON API and manifest-backed HTML shell.

- TypeGen output convention: `src/generated` (set `generate_page_props=False`).
- `VitePlugin` registers no global `NotFoundException` override; SPA fallbacks honor the request `Accept` header via `request_accepts_html()` (RFC 9110 specificity and `q=0` rejection; missing/blank/wildcard accepted), emit `Vary: Accept`, emit `MediaType.HTML` without duplicate `charset`, and isolate cached prod responses via `spa_cache_key_builder`.

```python
from pathlib import Path
from litestar_vite import PathConfig, TypeGenConfig, ViteConfig, VitePlugin

vite = VitePlugin(
    config=ViteConfig(
        mode="spa",
        dev_mode=False,
        paths=PathConfig(root=Path(__file__).parent),
        types=TypeGenConfig(output=Path("src/generated"), generate_page_props=False),
    )
)
```

## Template & HTMX Mode

`JinjaTemplateEngine` auto-registers these helpers when `mode="template"`:

| Helper | Purpose |
| --- | --- |
| `{{ vite_hmr() }}` | Inject HMR client in dev (place before entrypoints); no-op in prod |
| `{{ vite('src/main.js') }}` | Emit module script + CSS tags (alias: `vite_asset`) |
| `{{ vite_static('favicon.svg') }}` | Resolve a static asset URL |
| `{{ vite_routes() }}` | Embed inline route metadata |
| `{{ vite_fragment('components/Card.vue', props=..., mode='static') }}` | Render a component fragment or `<litestar-island>` |

```python
from pathlib import Path
from litestar import Litestar
from litestar.plugins.jinja import JinjaTemplateEngine
from litestar.template.config import TemplateConfig
from litestar_vite import PathConfig, ViteConfig, VitePlugin

here = Path(__file__).parent
app = Litestar(
    plugins=[VitePlugin(config=ViteConfig(mode="template", paths=PathConfig(root=here, resource_dir="resources")))],
    template_config=TemplateConfig(directory=here / "templates", engine=JinjaTemplateEngine),
)
```

For HTMX, register `HTMXPlugin()` alongside `VitePlugin`. Adding `hx-ext="litestar"` enables the CSP-safe `ls-*` JSON-template interpreter (`ls-for`, `ls-key`, `ls-if`, `ls-else`, `${expr}`, `:attr="expr"`, `$data`). Assignments, `new`, arrow functions, computed indexing, array literals, and globals other than `JSON` and `Math` are disallowed; `@event` exposes a sanitized `$event`, so `script-src 'unsafe-eval'` is not needed. For server-side partials (`HTMXTemplate`, `HX-*` headers), see sibling `litestar-htmx` skill.

```html
<body hx-ext="litestar">
  <button hx-get="/api/books" hx-target="#books" hx-swap="json">Load</button>
  <div id="books">
    <template ls-for="book in $data" ls-key="book.id">
      <article :id="`book-${book.id}`"><h3>${book.title}</h3></article>
    </template>
  </div>
</body>
```

## Hybrid (Inertia) Mode

Server routes specify `component="PageName"` and return prop bags (`dict`, `msgspec.Struct`, dataclass, Pydantic, `PaginationContainer`, or `InertiaResponse`). TypeGen output convention: `resources/generated`.

```python
from litestar import Controller, Litestar, get
from litestar.middleware.session.client_side import CookieBackendConfig
from litestar_vite import InertiaConfig, PathConfig, TypeGenConfig, ViteConfig, VitePlugin


class PageController(Controller):
    @get("/", component="Home")
    async def index(self) -> dict[str, str]:
        return {"message": "Welcome"}


app = Litestar(
    route_handlers=[PageController],
    plugins=[
        VitePlugin(
            config=ViteConfig(
                mode="hybrid",
                paths=PathConfig(resource_dir="resources"),
                inertia=InertiaConfig(root_template="index.html"),
                types=TypeGenConfig(output="resources/generated"),
            )
        )
    ],
    middleware=[CookieBackendConfig(secret=b"development-only-secret-32-chars").middleware],
)
```

See [inertia.md](inertia.md) for adapters, shared props, flashes, and redirects.

## Framework Mode

Nuxt (TypeGen output `app/generated`), SvelteKit 3 (`#lib/*` imports and inline `sveltekit()` in `vite.config.ts`), and Astro 7 run their own build/render pipeline. For Angular CLI or any non-Vite server, configure `ExternalDevServer`:

```python
from litestar_vite import ExternalDevServer, RuntimeConfig, ViteConfig

vite_config = ViteConfig(
    mode="framework",
    runtime=RuntimeConfig(
        external_dev_server=ExternalDevServer(
            target="http://127.0.0.1:4200",
            command=["npm", "run", "dev"],
            build_command=["npm", "run", "build"],
        )
    ),
)
```

- **Astro 7 (`astro.config.mjs`)**: Import from `litestar-vite-plugin/astro` (no `vite.config.ts`). Keep `apiProxy` in server config (Nuxt keeps `apiProxy` in server-only `runtimeConfig.litestar`).

```js
import tailwindcss from "@tailwindcss/vite"
import { defineConfig } from "astro/config"
import litestar from "litestar-vite-plugin/astro"

export default defineConfig({
  integrations: [litestar({ apiProxy: "http://127.0.0.1:8000", apiPrefix: "/api", types: true })],
  vite: { plugins: [tailwindcss()] },
})
```

- **Angular (`@analogjs/vite-plugin-angular`)**: Place `angular()` first in `plugins` and set `resolve.mainFields: ["module"]`.

```ts
import angular from "@analogjs/vite-plugin-angular"
import litestar from "litestar-vite-plugin"
import { defineConfig } from "vite"

export default defineConfig({
  resolve: { mainFields: ["module"] },
  plugins: [angular(), litestar({ input: ["src/main.ts", "src/styles.css"] })],
})
```

## Secondary HTML Entrypoints

Resolve extra Vite-transformed HTML shells via `ViteAssetLoader.resolve_html_entry()` (or `resolve_html_entry_sync()`):

```python
from pathlib import Path
from litestar import get
from litestar.response import Response
from litestar_vite import HTMLEntryResolutionError, ViteAssetLoader


@get("/widget", media_type="text/html")
async def widget(loader: ViteAssetLoader) -> Response[str]:
    try:
        html = await loader.resolve_html_entry(
            "resources/widget.html",
            production_path=Path("public/widget.html"),
            absolute_dev_asset_urls=True,
        )
    except HTMLEntryResolutionError as exc:
        return Response(content=str(exc), status_code=503)
    return Response(content=html, media_type="text/html")
```

In dev, it POSTs `{ "entry": ... }` to `/__litestar__/transform-index`; in prod, it reads `production_path` from disk. Missing files or dev-server errors raise `HTMLEntryResolutionError`.

## UI Component Fragments & Islands

Server-render individual React, Vue, Svelte, or Astro components inside template/HTMX pages:

- `mode="static"`: pure HTML plus scoped `<link rel="stylesheet">` tags extracted from `manifest.json` (including transitive imports).
- `mode="island"`: wraps output in `<litestar-island data-island-component="..." data-island-props="...">` hydrated by `getIslandClientScript()` from `litestar-vite-plugin/fragments`.

```python
from litestar import get
from litestar_vite import ComponentResponse


@get("/fragments/card")
async def card() -> ComponentResponse:
    return ComponentResponse("resources/components/Card.vue", props={"title": "Hello"}, mode="static")


@get("/fragments/counter")
async def counter() -> ComponentResponse:
    return ComponentResponse("resources/components/Counter.tsx", props={"initial": 10}, mode="island")
```

In Jinja2: `{{ vite_fragment("resources/components/Counter.tsx", props={"initial": 0}, mode="island") }}`. Dev uses `TCPStreamIPCTransport` (`/__litestar_ssr__` via `litestarViteSsrPlugin`); prod uses `resolve_ssr_transport()` (`StdioIPCTransport` with `startSsrWorker`, or QuickJS `WasmIPCTransport`).

## Shared Conventions

- Use Tailwind v4 (`@tailwindcss/vite`).
- Default `@hey-api/openapi-ts` client is `@hey-api/client-fetch`; Zod is opt-in (`generate_zod=True`).
- Output paths: `src/generated` (SPA), `resources/generated` (Inertia), `app/generated` (Nuxt).
- Canonical `package.json` scripts: `dev`, `build`, `preview`/`serve`, `generate-types`.
