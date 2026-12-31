---
name: litestar-htmx
description: "Handle HTMX requests and emit typed HX-* responses in Litestar. Use when wiring HTMXPlugin, HTMXRequest, HTMXTemplate, HXLocation, or TriggerEvent. Don't use for client-only HTMX helpers owned by litestar-vite."
license: MIT
user-invocable: false
disable-slash-command: true
---

# litestar-htmx

`litestar-htmx` provides `HTMXPlugin`, `HTMXRequest` header parsing, `HTMXTemplate`, and typed `HX-*` response helpers for Litestar.

## Rules

- Import from `litestar_htmx`, never the legacy `litestar.plugins.htmx` compatibility shim.
- Register `HTMXPlugin()` to add `HTMXRequest` and all ten response classes to `app_config.signature_types`. It only sets `request_class=HTMXRequest` when `app_config.request_class` is `None`; subclass `HTMXRequest` to keep custom request behavior, or pass `HTMXConfig(set_request_class_globally=False)` when you only need response helpers. Setting `request_class=HTMXRequest` also works without the plugin.
- Branch on `bool(request.htmx)` directly; `request.htmx` is always an `HTMXDetails` instance (never `None`), true only when `HX-Request` is `"true"`.
- Keep full-page `Template` routes and partial `HTMXTemplate` routes distinct; branch on `request.htmx` only when one URL intentionally serves both.
- Use typed `litestar_htmx` response helpers instead of building `HX-*` headers by hand.
- Always pass a non-null `after` (`"receive"`, `"settle"`, or `"swap"`) to `TriggerEvent` and `HTMXTemplate(trigger_event=...)`; `after=None` raises `ImproperlyConfiguredException`.
- Pass a URL `str` or `False` to `push_url` and `replace_url`; any `bool` (including `True`) serializes as `"false"`.
- Do not pass `replace_url` to `HTMXTemplate`; it accepts `push_url`, `re_swap`, `re_target`, `trigger_event`, `params`, and `after`. Use `ReplaceUrl(content, replace_url)` for `HX-Replace-Url`.
- Expect status `200` (not `3xx`) from `ClientRedirect` and `HXLocation`; both strip `Location` and emit HTMX headers.
- On `HXLocation`, `select` chooses the fragment from the fetched response while `target` chooses the DOM container receiving the swap.
- Keep `hx-ext="litestar"` and `ls-*` JSON templating scoped to `litestar-vite-plugin/helpers` (not `litestar-htmx`), and isolate plain HTML fragment subtrees with `hx-ext="ignore:litestar"` when `<body hx-ext="litestar">` is active.

## Quick Reference

`HTMXDetails` properties: `bool(request.htmx)` (`HX-Request`), `boosted`, `current_url`, `current_url_abs_path` (same-origin or `None`), `history_restore_request`, `prompt` (URL-decoded when `HX-Prompt-URI-AutoEncoded: true`), `target`, `trigger`, `trigger_name`, `triggering_event` (decoded JSON or `None`).

| Helper | Behavior |
| --- | --- |
| `HXStopPolling()` | Status `286` (`HTMX_STOP_POLLING`) |
| `ClientRedirect(redirect_to)` | Status `200`; URL-quoted `HX-Redirect`, drops `Location` |
| `ClientRefresh()` | Status `200`; `HX-Refresh: true` |
| `PushUrl(content, push_url)` | Status `200`; `HX-Push-Url` |
| `ReplaceUrl(content, replace_url)` | Status `200`; `HX-Replace-Url` |
| `Reswap(content, method)` / `Retarget(content, target)` | `HX-Reswap` / `HX-Retarget` |
| `TriggerEvent(content, name, after, params=None)` | `HX-Trigger`, `HX-Trigger-After-Settle`, or `HX-Trigger-After-Swap` |
| `HXLocation(redirect_to, source=None, event=None, target=None, select=None, swap=None, hx_headers=None, values=None)` | Status `200`; JSON `HX-Location`, drops `Location` |
| `HTMXTemplate(push_url=None, re_swap=None, re_target=None, trigger_event=None, params=None, after=None)` | `Template` subclass emitting combined `HX-*` headers |

Also exported from `litestar_htmx`: `HTMXHeaders` (9 request and 10 response header constants), `EventAfterType`, `PushUrlType`, `ReSwapMethod`, `LocationType`, `TriggerEventType`, and `HtmxHeaderType`.

## Example

```python
from litestar import Controller, Litestar, get
from litestar.response import Template
from litestar_htmx import HTMXPlugin, HTMXRequest, HTMXTemplate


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


app = Litestar(route_handlers=[ItemController], plugins=[HTMXPlugin()])
```

Test status codes (`200`/`286`), fragment bodies (`"<html" not in response.text`), and exact `HX-*` headers. For general routing and Jinja templates, see `litestar`. For Vite asset bundling and client helpers, see `litestar-vite`.

## References

| File | Read when |
| --- | --- |
| [Litestar Vite integration](references/litestar_vite.md) | Pairing `HTMXPlugin` with `VitePlugin(mode="template")`, `registerHtmxExtension()`, CSRF injection, or `hx-ext="ignore:litestar"` |
