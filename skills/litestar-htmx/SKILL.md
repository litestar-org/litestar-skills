---
name: litestar-htmx
description: "Use when working with litestar_htmx, HTMXPlugin, HTMXConfig, HTMXRequest, HTMXTemplate, HXLocation, ReplaceUrl, TriggerEvent, or HX-* headers. Not for client-only HTMX — use litestar-vite."
---

# litestar-htmx

`litestar-htmx` is the standalone Litestar integration for HTMX (`0.5.0`), shipping `litestar_htmx` with request parsing, `HTMXPlugin`, `HTMXTemplate`, and typed `HX-*` response helpers.

## Code Style Rules

- Import from `litestar_htmx`, never the `litestar.plugins.htmx` compatibility shim.
- Use `HTMXRequest` (or a subclass) when handlers inspect `request.htmx`.
- Keep full-page `Template` routes and partial `HTMXTemplate` routes distinct.
- Use the typed `litestar_htmx` response classes instead of assembling `HX-*` headers manually.
- Keep browser-side `hx-ext="litestar"` extensions (`litestar-vite-plugin/helpers`) separate from `litestar-htmx`.

## Quick Reference

### Configure the plugin

```python
from litestar import Litestar
from litestar_htmx import HTMXPlugin, HTMXRequest

app = Litestar(route_handlers=[...], plugins=[HTMXPlugin()])
```

`HTMXPlugin()` registers `HTMXRequest` and all ten HTMX response classes in `app_config.signature_types`. Its default `HTMXConfig(set_request_class_globally=True)` sets `HTMXRequest` only when `app_config.request_class is None`; preserve an existing custom request class by subclassing `HTMXRequest`, or pass `HTMXConfig(set_request_class_globally=False)` when only response helpers are needed. The plugin is optional — `request_class=HTMXRequest` works directly without it.

### Inspect request headers

`request.htmx` is always an `HTMXDetails` instance; `bool(request.htmx)` is `True` only when `HX-Request` is `"true"`.

```python
from litestar import get
from litestar.response import Template
from litestar_htmx import HTMXRequest


@get("/items")
async def list_items(request: HTMXRequest) -> Template:
    template_name = "partials/item-list.html" if request.htmx else "pages/items.html"
    return Template(template_name=template_name, context={"items": []})
```

| Property | Source Header | Result |
| --- | --- | --- |
| `bool(request.htmx)` | `HX-Request` | `bool` |
| `request.htmx.boosted` | `HX-Boosted` | `bool` |
| `request.htmx.current_url` | `HX-Current-URL` | `str \| None` |
| `request.htmx.current_url_abs_path` | `HX-Current-URL` | Same-origin path/query/fragment, or `None` |
| `request.htmx.history_restore_request` | `HX-History-Restore-Request` | `bool` |
| `request.htmx.prompt` | `HX-Prompt` | `str \| None` (URL-decoded if `HX-Prompt-URI-AutoEncoded: true`) |
| `request.htmx.target` | `HX-Target` | `str \| None` |
| `request.htmx.trigger` | `HX-Trigger` | `str \| None` |
| `request.htmx.trigger_name` | `HX-Trigger-Name` | `str \| None` |
| `request.htmx.triggering_event` | `Triggering-Event` | Decoded JSON (or `None` on malformed JSON) |

### Return template fragments & HTMX headers

`HTMXTemplate` subclasses Litestar's `Template`. Annotate handlers with `Template` and pass `push_url`, `re_swap`, `re_target`, `trigger_event`, `params`, or `after` (`HTMXTemplate` does not accept `replace_url`). When `trigger_event` is set, `after` must be `"receive"`, `"settle"`, or `"swap"` (leaving `after=None` raises `ImproperlyConfiguredException`).

| Helper | Constructor | Behavior |
| --- | --- | --- |
| `HXStopPolling` | `HXStopPolling()` | Status `286` (`HTMX_STOP_POLLING`) |
| `ClientRedirect` | `ClientRedirect(redirect_to)` | Status `200`; URL-quoted `HX-Redirect`, deletes `Location` |
| `ClientRefresh` | `ClientRefresh()` | Status `200`; `HX-Refresh: true` |
| `PushUrl` | `PushUrl(content, push_url, **kwargs)` | Status `200`; sets `HX-Push-Url` |
| `ReplaceUrl` | `ReplaceUrl(content, replace_url, **kwargs)` | Status `200`; sets `HX-Replace-Url` |
| `Reswap` | `Reswap(content, method, **kwargs)` | Sets `HX-Reswap` |
| `Retarget` | `Retarget(content, target, **kwargs)` | Sets `HX-Retarget` |
| `TriggerEvent` | `TriggerEvent(content, name, after, params=None, **kwargs)` | Sets `HX-Trigger`, `HX-Trigger-After-Settle`, or `HX-Trigger-After-Swap` |
| `HXLocation` | `HXLocation(redirect_to, source=None, event=None, target=None, select=None, swap=None, hx_headers=None, values=None, **kwargs)` | Status `200`; JSON `HX-Location`, deletes `Location` |
| `HTMXTemplate` | `HTMXTemplate(push_url=None, re_swap=None, re_target=None, trigger_event=None, params=None, after=None, **kwargs)` | `Template` subclass combining `HX-Push-Url`, `HX-Reswap`, `HX-Retarget`, and trigger headers |

Pass a URL `str` or `False` to `push_url`/`replace_url` — any `bool` (including `True`) serializes as `"false"`.

### Exported types and `HTMXHeaders` enum

`litestar_htmx` exports `HTMXHeaders` (`str, Enum` with 9 request and 10 response header constants: `REQUEST`, `BOOSTED`, `CURRENT_URL`, `HISTORY_RESTORE_REQUEST`, `PROMPT`, `TARGET`, `TRIGGER_ID`, `TRIGGER_NAME`, `TRIGGERING_EVENT`; `REDIRECT`, `REFRESH`, `PUSH_URL`, `REPLACE_URL`, `RE_SWAP`, `RE_TARGET`, `LOCATION`, `TRIGGER_EVENT`, `TRIGGER_AFTER_SETTLE`, `TRIGGER_AFTER_SWAP`) and typing definitions from `litestar_htmx.types`:

- `EventAfterType`: `"receive" | "settle" | "swap" | None`
- `PushUrlType`: `str | bool` (pass URL `str` or `False`)
- `ReSwapMethod`: `"innerHTML" | "outerHTML" | "beforebegin" | "afterbegin" | "beforeend" | "afterend" | "delete" | "none" | None`
- `LocationType` / `TriggerEventType` / `HtmxHeaderType`: TypedDict schemas for `HXLocation`, `TriggerEvent`, and header configs

### Soft navigation (`HXLocation`) & events (`TriggerEvent`)

```python
from litestar import post
from litestar_htmx import HXLocation, TriggerEvent


@post("/items")
async def create_item() -> HXLocation:
    return HXLocation(
        redirect_to="/items",
        source="#create-item",
        event="submit",
        target="#content",
        select="#item-list",
        swap="innerHTML",
        hx_headers={"X-View": "compact"},
        values={"created": "true"},
    )


@post("/items/inline")
async def create_inline() -> TriggerEvent[str]:
    return TriggerEvent(
        content="<li>Saved</li>",
        name="itemCreated",
        after="swap",
        params={"id": 42},
        media_type="text/html",
    )
```

### Litestar Vite client layer (`hx-ext="litestar"`)

`HTMXPlugin()` does not install or enable client-side `hx-ext="litestar"` JSON templating (`ls-*`) or CSRF helpers; those ship with `litestar-vite-plugin/helpers`. When `<body hx-ext="litestar">` is enabled in mixed apps, isolate ordinary HTML fragment panels (such as search panels) from JSON templating with `hx-ext="ignore:litestar"`. See [Litestar Vite Integration](references/litestar_vite.md).

<workflow>

## Workflow

1. Confirm `litestar-htmx` (`0.5.0`) and check whether the app defines a custom `request_class`.
2. Register `HTMXPlugin()` or set `request_class=HTMXRequest` (subclass `HTMXRequest` if extending an existing request class).
3. Separate full-page `Template` routes from partial `HTMXTemplate` routes (branch on `bool(request.htmx)` only when one URL intentionally serves both).
4. Choose the narrowest `litestar_htmx` helper (`HXLocation`, `ClientRedirect`, `TriggerEvent`, etc.) for required `HX-*` headers.
5. Wire CSRF tokens for state-changing HTMX requests, and isolate HTML subtrees with `hx-ext="ignore:litestar"` when `<body hx-ext="litestar">` is active.
6. Verify status codes, fragment HTML, and exact `HX-*` response headers in tests.

</workflow>

<guardrails>

## Guardrails

- **Import from `litestar_htmx`, never `litestar.plugins.htmx`** — `litestar.plugins.htmx` is only a compatibility re-export shim.
- **Pass required helper arguments** — `TriggerEvent` and `HTMXTemplate(trigger_event=...)` require `after` (`"receive" | "settle" | "swap"`, never `None`); `PushUrl`/`ReplaceUrl`/`Reswap`/`Retarget` require `content`; `HTMXTemplate` does not accept `replace_url`.
- **Pass a URL `str` or `False` for `push_url`/`replace_url`** — any `bool` (including `True`) serializes as `"false"`.
- **Distinguish `HXLocation.select` vs `target`** — `select` picks the fragment from the fetched response; `target` picks the DOM container receiving the swap.
- **Do not expect `HTMXPlugin` to replace an existing `request_class`** — it preserves any non-null `AppConfig.request_class`.
- **Test `bool(request.htmx)` directly** — `request.htmx` is always an `HTMXDetails` object, never `None`.
- **`ClientRedirect` and `HXLocation` return `200`** — both set HTMX headers and strip `Location` instead of emitting HTTP `3xx`.
- **Keep `hx-ext="litestar"` and `hx-ext="ignore:litestar"` scoped to the Vite client layer** — do not attribute `ls-*` directives to `litestar-htmx`, and never return unsanitized concatenated HTML.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] Imports resolve from `litestar_htmx`; custom request classes extend `HTMXRequest`
- [ ] Full-page (`Template`) and partial (`HTMXTemplate`) endpoints have clear boundaries
- [ ] `TriggerEvent` / `HTMXTemplate(trigger_event=...)` set non-null `after`; `push_url`/`replace_url` pass a URL `str` or `False`
- [ ] State-changing HTMX requests send CSRF tokens; mixed Vite HTML subtrees use `hx-ext="ignore:litestar"` when needed
- [ ] Tests assert response status (`200`/`286`), fragment body, and exact `HX-*` headers

</validation>

<example>

## Example

```python
from litestar import Controller, get
from litestar.response import Template
from litestar_htmx import HTMXRequest, HTMXTemplate


class ItemController(Controller):
    path = "/items"

    @get("/")
    async def index(self, request: HTMXRequest) -> Template:
        items = [{"id": 1, "name": "Widget"}]
        if request.htmx:
            return HTMXTemplate(
                template_name="partials/item-list.html",
                context={"items": items},
                re_target="#item-list",
                re_swap="outerHTML",
                push_url=False,
            )
        return Template(template_name="pages/items.html", context={"items": items})
```

```python
async def test_htmx_item_list(client) -> None:
    response = await client.get(
        "/items/",
        headers={"HX-Request": "true", "HX-Target": "item-list"},
    )
    assert response.status_code == 200
    assert response.headers["HX-Retarget"] == "#item-list"
    assert response.headers["HX-Reswap"] == "outerHTML"
    assert response.headers["HX-Push-Url"] == "false"
    assert "<html" not in response.text
```

</example>

## References Index

- **[Litestar Vite Integration](references/litestar_vite.md)** — `mode="template"`, `hx-ext="litestar"`, and `hx-ext="ignore:litestar"` subtree isolation.
- **[Litestar](../litestar/SKILL.md)** — Application setup, templates, and lifecycle fundamentals.
- **[Litestar Vite](../litestar-vite/SKILL.md)** — Asset bundling, template mode, HMR, and the client helper package.
- **[Litestar Testing](../litestar-testing/SKILL.md)** — Async clients and application fixtures.

## Official References

- <https://pypi.org/project/litestar-htmx/0.5.0/>
- <https://github.com/litestar-org/litestar-htmx/tree/v0.5.0/litestar_htmx>
- <https://github.com/litestar-org/litestar-htmx/blob/v0.5.0/litestar_htmx/request.py>
- <https://github.com/litestar-org/litestar-htmx/blob/v0.5.0/litestar_htmx/response.py>
- <https://github.com/litestar-org/litestar-htmx/tree/v0.5.0/tests>
- <https://htmx.org/reference/>

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
- [Testing](../litestar-styleguide/references/testing.md)
