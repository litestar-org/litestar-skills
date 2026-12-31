# litestar-vite — Inertia Deferred, Partial & Merge Props

- [Partial Reloads & Prop Filters](#partial-reloads--prop-filters)
- [Prop Wrapper Helpers](#prop-wrapper-helpers)
- [Structured Prop Bags with DeferredProp](#structured-prop-bags-with-deferredprop)
- [Pagination & Infinite Scroll](#pagination--infinite-scroll)

See [inertia.md](inertia.md) for core setup and [inertia-advanced-patterns.md](inertia-advanced-patterns.md) for Precognition, error handling, and `InertiaRequest`.

## Partial Reloads & Prop Filters

```tsx
import { router } from "@inertiajs/react"

router.reload({ only: ["users"] })
router.reload({ except: ["stats"] })
router.reload({ reset: ["items"] })
router.reload({ preserveScroll: true, preserveState: true })
```

- `X-Inertia-Partial-Data` and `X-Inertia-Partial-Except` apply only when `X-Inertia-Partial-Component` matches the route component.
- `X-Inertia-Partial-Data` includes keys; `X-Inertia-Partial-Except` excludes keys and wins on overlap.
- Initial responses emit `deferredProps`; partial responses omit `deferredProps` entirely (including unrequested groups).
- Server-side `only(...)` and `except_(...)` pass via `InertiaResponse(..., prop_filter=...)`.

## Prop Wrapper Helpers

Async callbacks inside `defer`, `optional`, `lazy`, and `once` (including shared props) resolve via `resolve_async_props()` inside Litestar's DI `AsyncExitStack` while request-scoped DB sessions stay open. Prop evaluation caches are scoped to the active request.

| Helper | Protocol Role |
| --- | --- |
| `always("key", value)` | Always included, bypassing `only` and `except` |
| `once("key", value_or_fn)` | Evaluated on initial visit, cached via `onceProps`; omitted when in `X-Inertia-Except-Once-Props` unless forced by `only` or `X-Inertia-Reset` |
| `defer("key", fn, group="default")` | Excluded on initial visit, advertised in `deferredProps[group]`, fetched after mount; chain `.once()` to cache across visits |
| `optional("key", fn)` | Excluded unless explicitly listed in `X-Inertia-Partial-Data` (e.g. `<WhenVisible>`) |
| `lazy("key", value_or_fn)` | Excluded on initial visit; evaluated only when requested in `X-Inertia-Partial-Data` |
| `merge("key", value, strategy="append"\|"prepend"\|"deep", match_on=None)` | Advertised in `mergeProps`, `prependProps`, or `deepMergeProps` (plus `matchPropsOn`) |

```python
from litestar import get
from litestar_vite.inertia import (
    InertiaResponse,
    always,
    defer,
    except_,
    lazy,
    merge,
    once,
    only,
    optional,
    scroll_props,
)


@get("/reports", component="reports/Index")
async def reports_page(reports_service) -> InertiaResponse:
    return InertiaResponse(
        content={
            "summary": await reports_service.summary(),
            "auth": always("auth", {"canEdit": True}),
            "settings": once("settings", reports_service.get_settings),
            "comments": optional("comments", reports_service.get_comments),
            "export": lazy("export", reports_service.export),
            "stats": defer("stats", reports_service.fetch_stats, group="analytics").once(),
            "items": merge("items", await reports_service.list_items(), strategy="append", match_on="id"),
        },
        prop_filter=only("summary", "auth", "settings", "comments", "export", "stats", "items"),
    )


@get("/users", component="Users/Index")
async def users_page(user_service) -> InertiaResponse:
    return InertiaResponse(
        content={"users": await user_service.list_users()},
        scroll_props=scroll_props(page_name="page", current_page=1, next_page=2),
        prop_filter=except_("internalDebug"),
    )
```

- **Pass uninvoked callables** to `lazy`, `defer`, `optional`, and `once` (`defer("stats", fetch_stats)`, never `defer("stats", fetch_stats())`).
- **Do not stage async special props in `share()` before a redirect**; session handoff on `InertiaRedirect`/`InertiaBack` is synchronous and drops unawaited callables.

## Structured Prop Bags with DeferredProp

Top-level fields of `msgspec.Struct`, dataclasses, and Pydantic models extract shallowly so nested `DeferredProp`/`StaticProp` wrappers stay intact while preserving `rename="camel"`:

```python
import msgspec
from litestar import get
from litestar_vite.inertia import defer
from litestar_vite.inertia.helpers import DeferredProp


class ProjectSummary(msgspec.Struct, rename="camel"):
    project_id: int
    display_name: str


class ProjectsPageProps(msgspec.Struct, rename="camel"):
    projects: list[ProjectSummary]
    analytics: DeferredProp[dict[str, int]]


@get("/projects", component="Projects/Index")
async def list_projects(project_service) -> ProjectsPageProps:
    return ProjectsPageProps(
        projects=await project_service.list_summaries(),
        analytics=defer("analytics", project_service.compute_analytics),
    )
```

## Pagination & Infinite Scroll

Return any structural `PaginationContainer` (`items: Sequence[Any]`, e.g. a `msgspec.Struct` container compatible with both Litestar 2.25+ and 3.0). `InertiaResponse` extracts `items` into `props[key]` (default `"items"`), flattens pagination metadata as camelCase siblings, and emits `scrollProps[key]` when `infinite_scroll=True` is set on the route.

```python
import msgspec
from litestar import get


class OffsetPage(msgspec.Struct):
    items: list[ProjectSummary]
    limit: int
    offset: int
    total: int


@get("/feed", component="Feed/Index", infinite_scroll=True, key="posts")
async def feed_page(feed_service, page: int = 1, limit: int = 20) -> OffsetPage:
    return await feed_service.paginate(page=page, limit=limit)
```

Client types from `litestar-vite-plugin/inertia-helpers`: `OffsetPaginationProps<T>`, `ClassicPaginationProps<T>`, `CursorPaginationProps<T>`, and `ScrollProps` (`{ pageName, currentPage, previousPage, nextPage }`).
