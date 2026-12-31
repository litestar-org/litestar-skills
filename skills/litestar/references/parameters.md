# Path Parameters, Request Parameters, Bodies, and Reserved Kwargs

## Path Parameter Types (`{param_name:type}`)

Every path placeholder must declare `:type` (`{id}` raises `ImproperlyConfiguredException`) and use a unique name per route:

| Token | Python Type | Example |
| --- | --- | --- |
| `str` / `int` / `float` | `str` / `int` / `float` | `/items/{item_id:int}` |
| `uuid` / `decimal` | `uuid.UUID` / `decimal.Decimal` | `/tasks/{task_id:uuid}` |
| `date` / `datetime` / `time` / `timedelta` | `datetime.*` | `/reports/{day:date}` |
| `path` | `pathlib.Path` | `/files/{file_path:path}` |

## Request Parameter Declarations (`litestar.params`)

| Need | Declaration |
| --- | --- |
| Unconstrained path / query / header / cookie | `FromPath[T]` / `FromQuery[T]` / `FromHeader[T]` / `FromCookie[T]` |
| Constraints, OpenAPI metadata, or alias (`name=`) | `Annotated[T, PathParameter(...)]` / `QueryParameter(...)` / `HeaderParameter(...)` / `CookieParameter(...)` |
| Default value | Assign `= value` on the function parameter |
| Layered parameter on `Controller`/`Router`/`Litestar` | `parameters={"org_id": PathParameter(annotation=UUID, description="Org ID")}` |

```python
from typing import Annotated
from uuid import UUID

from litestar import get
from litestar.params import FromCookie, HeaderParameter, PathParameter, QueryParameter


@get("/orgs/{org_id:uuid}/items")
async def list_items(
    org_id: Annotated[UUID, PathParameter(description="Organization UUID")],
    api_key: Annotated[str, HeaderParameter(name="X-API-Key", min_length=16)],
    limit: Annotated[int, QueryParameter(ge=1, le=100)] = 20,
    page_token: Annotated[str | None, QueryParameter(name="pageToken")] = None,
    session_id: FromCookie[str | None] = None,
) -> dict[str, object]:
    _ = (api_key, session_id)
    return {"org_id": str(org_id), "limit": limit, "page_token": page_token}
```

`*Parameter` classes accept `name`, `required`, `default`, `annotation` (for layered `parameters={...}`), numeric bounds (`gt`, `ge`, `lt`, `le`, `multiple_of`), string/bytes bounds (`min_length`, `max_length`, `pattern`, `lower_case`, `upper_case`, `format`, `content_encoding`), collection/value bounds (`min_items`, `max_items`, `const`, `enum`), and OpenAPI fields (`title`, `description`, `examples`, `external_docs`, `read_only`, `schema_extra`, `schema_component_key`, `include_in_schema`).

Deprecated forms (removed in 3.0): inferred parameters, `field: T = Parameter(...)`, `Annotated[T, Parameter(...)]`, and `Parameter(query=...|header=...|cookie=...)`.

## Request Body Declarations (`data` and `body: RawBody`)

| Encoding | Declaration |
| --- | --- |
| JSON (`application/json`, default) | `data: JSONBody[T]` or `data: RequestBody[T]` |
| MessagePack (`application/x-msgpack`) | `data: MsgPackBody[T]` |
| Multipart (`multipart/form-data`) | `data: MultipartBody[T]` |
| URL-encoded (`application/x-www-form-urlencoded`) | `data: URLEncodedBody[T]` |
| Custom `media_type`, `multipart_form_part_limit`, or OpenAPI metadata | `data: Annotated[T, Body(media_type=..., multipart_form_part_limit=10, ...)]` |
| Raw unparsed bytes | `body: RawBody` (`NewType("RawBody", bytes)`; `body: bytes` warns, non-`bytes` errors) |

`Body(...)` supports all `KwargDefinition` constraints and OpenAPI fields plus `media_type: str | RequestEncodingType` and `multipart_form_part_limit: int | None`.

## Reserved Kwargs and Disjoint Namespaces

Litestar reserves 9 names (`RESERVED_KWARGS`); untyped usage emits `LitestarDeprecationWarning` in 2.25:

| Kwarg | Required Type (2.25+) | Import | Route Alternative |
| --- | --- | --- | --- |
| `data` | `JSONBody[T]`, `RequestBody[T]`, `MsgPackBody[T]`, `MultipartBody[T]`, `URLEncodedBody[T]`, or `Annotated[T, Body(...)]` | `litestar.params` | Always annotate `data` even when `dto=` is set (`JSONBody[DTOData[T]]`). |
| `body` | `RawBody` | `litestar.params` | `await request.body()` |
| `request` | `Request` / `ASGIConnection` | `litestar` / `litestar.connection` | HTTP handlers and deps only. |
| `socket` | `WebSocket` / `ASGIConnection` | `litestar` / `litestar.connection` | WS handlers and deps only. |
| `state` | `State` or `ImmutableState` | `litestar.datastructures` | `request.app.state` |
| `headers` | `Headers` | `litestar.datastructures` | `request.headers` |
| `query` | `QueryParams` (`MultiDict[Any]`) | `litestar.params` | `request.query_params` / `FromQuery[T]` |
| `cookies` | `RequestCookies` (`dict[str, str]`) | `litestar.params` | `request.cookies` / `FromCookie[T]` |
| `scope` | `Scope` | `litestar.types` | `request.scope` |

`request`, `socket`, `scope`, `receive`, and `send` bypass `SignatureModel` validation. Path parameter names, aliased parameter names, dependency keys, and reserved kwargs must be mutually disjoint (`ImproperlyConfiguredException: Kwarg resolution ambiguity detected`).

See [handlers.md](handlers.md), [dtos.md](dtos.md), [openapi.md](openapi.md), and [di-and-dishka.md](di-and-dishka.md).
