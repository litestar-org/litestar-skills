# Litestar Vite Integration

Use `litestar-vite` alongside `litestar-htmx` when an HTMX app needs bundled assets, HMR, generated routes, automatic CSRF header injection, or client-side JSON templating.

| Layer | Package | Responsibility |
| --- | --- | --- |
| Server | `litestar-htmx` / `litestar_htmx` | `HTMXRequest`, `HTMXTemplate`, `HTMXPlugin`, `HX-*` helpers |
| Assets | `litestar-vite` / `litestar_vite` | Vite lifecycle, manifest assets, HMR, template helpers |
| Browser | `litestar-vite-plugin/helpers` | `hx-ext="litestar"` for CSRF injection and JSON templating |

`HTMXPlugin()` does not install or enable the browser extension.

## Server Setup

Use `mode="template"` (`mode="htmx"` is an alias that normalizes to `"template"`):

```python
from pathlib import Path

from litestar import Litestar
from litestar.plugins.jinja import JinjaTemplateEngine
from litestar.template.config import TemplateConfig
from litestar_htmx import HTMXPlugin
from litestar_vite import PathConfig, ViteConfig, VitePlugin

here = Path(__file__).parent
vite = VitePlugin(
    config=ViteConfig(
        mode="template",
        paths=PathConfig(root=here, resource_dir="resources"),
    )
)
templates = TemplateConfig(directory=here / "templates", engine=JinjaTemplateEngine)
app = Litestar(route_handlers=[...], plugins=[vite, HTMXPlugin()], template_config=templates)
```

`VitePlugin` registers the Jinja globals `vite_hmr`, `vite`, `vite_static`, `vite_routes`, and `vite_fragment` when paired with `JinjaTemplateEngine`.

## Browser Extension

```javascript
import htmx from "htmx.org"
import { registerHtmxExtension } from "litestar-vite-plugin/helpers"
import "./styles.css"

window.htmx = htmx
registerHtmxExtension()
htmx.process(document.body)
```

```html
<head>
  <meta name="csrf-token" content="{{ csrf_token | default('') }}">
  {{ vite_hmr() }}
  {{ vite('resources/main.js') }}
</head>
<body hx-ext="litestar">
  {% block content %}{% endblock %}
</body>
```

`registerHtmxExtension(options?)` registers the `litestar` extension, injects the CSRF token from the meta tag on same-origin requests (plus optional `trustedOrigins`), and enables `hx-swap="json"` templating. Isolate server-rendered HTML fragment subtrees from JSON templating with `hx-ext="ignore:litestar"` when `<body hx-ext="litestar">` is active.

## Choose the Rendering Path

| Requirement | Use |
| --- | --- |
| Server-rendered template fragment | `HTMXTemplate` (`litestar_htmx`) |
| `HX-*` response behavior | `litestar_htmx` response helpers |
| Bundled CSS/JS or HMR | `VitePlugin(config=ViteConfig(mode="template"))` |
| Server-rendered UI component fragment | `ComponentResponse` or `vite_fragment` (`litestar_vite`) |
| JSON rendered via `ls-*` templates | `hx-ext="litestar"` (`litestar-vite-plugin/helpers`) |
