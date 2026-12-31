# Exceptions, Problem Details, and Data-Layer Error Mapping

Contents:

- [Built-in Exception Hierarchy](#built-in-exception-hierarchy)
- [Native Exception Responses](#native-exception-responses)
- [Custom Domain Hierarchy and `exception_handlers`](#custom-domain-hierarchy-and-exception_handlers)
- [RFC 9457 `ProblemDetailsPlugin`](#rfc-9457-problemdetailsplugin)
- [Data-Layer Error Mapping (`advanced-alchemy` vs `sqlspec`)](#data-layer-error-mapping-advanced-alchemy-vs-sqlspec)

## Built-in Exception Hierarchy

Import from `litestar.exceptions`:

```text
LitestarException
├── MissingDependencyException (also ImportError)
├── SerializationException
├── DTOFactoryException -> InvalidAnnotationException
├── WebSocketException (code=4500) -> WebSocketDisconnect (code=1000)
└── HTTPException (status_code=500)
    ├── ImproperlyConfiguredException (500, also ValueError)
    ├── ClientException (400)
    │   ├── ValidationException (400, also ValueError)
    │   ├── NotAuthorizedException (401)
    │   ├── PermissionDeniedException (403)
    │   ├── NotFoundException (404, also ValueError)
    │   ├── MethodNotAllowedException (405)
    │   ├── RequestEntityTooLarge (413, litestar.exceptions.http_exceptions)
    │   └── TooManyRequestsException (429)
    └── InternalServerException (500)
        ├── ServiceUnavailableException (503)
        ├── NoRouteMatchFoundException (500)
        └── TemplateNotFoundException (500)
```

`HTTPException(detail=..., status_code=..., headers=..., extra=...)` accepts `dict | list | None` for `extra`.

## Native Exception Responses

Default envelope (`{"status_code": ..., "detail": ..., "extra": ...}` when `extra` is set) is built with `ExceptionResponseContent`, `create_exception_response`, and `create_debug_response` from `litestar.exceptions.responses`.

- `create_exception_response(request, exc)` negotiates JSON/HTML/text via `Accept` and masks `detail` as `"Internal Server Error"` for non-`LitestarException` or status `500` so internals never leak.
- `create_debug_response(request, exc)` renders tracebacks when `request.app.debug` is `True`.

## Custom Domain Hierarchy and `exception_handlers`

Raise pure Python exceptions in services and translate them in `exception_handlers` instead of wrapping every handler in `try/except`:

```python
from litestar import Litestar, Request, Response
from litestar.enums import MediaType
from litestar.exceptions.responses import ExceptionResponseContent, create_debug_response
from litestar.status_codes import (
    HTTP_400_BAD_REQUEST,
    HTTP_404_NOT_FOUND,
    HTTP_409_CONFLICT,
    HTTP_500_INTERNAL_SERVER_ERROR,
)


class ApplicationError(Exception):
    code: str = "application_error"

    def __init__(self, detail: str, *, code: str | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        if code is not None:
            self.code = code


class ResourceNotFoundError(ApplicationError):
    code = "resource_not_found"


class ResourceConflictError(ApplicationError):
    code = "resource_conflict"


class DomainValidationError(ApplicationError):
    code = "domain_validation_error"


_STATUS_MAP: dict[type[ApplicationError], int] = {
    DomainValidationError: HTTP_400_BAD_REQUEST,
    ResourceNotFoundError: HTTP_404_NOT_FOUND,
    ResourceConflictError: HTTP_409_CONFLICT,
}


def application_error_handler(request: Request, exc: ApplicationError) -> Response:
    status_code = _STATUS_MAP.get(type(exc), HTTP_500_INTERNAL_SERVER_ERROR)
    if status_code == HTTP_500_INTERNAL_SERVER_ERROR and request.app.debug:
        return create_debug_response(request, exc)
    return ExceptionResponseContent(
        status_code=status_code,
        detail=exc.detail,
        media_type=MediaType.JSON,
        extra={"code": exc.code},
    ).to_response(request=request)


app = Litestar(route_handlers=[], exception_handlers={ApplicationError: application_error_handler})
```

Keys may be exception classes (dispatched via `__mro__`) or HTTP status `int`s. Inner layers (`Handler -> Controller -> Router -> Litestar`) override outer layers.

## RFC 9457 `ProblemDetailsPlugin`

Native `HTTPException` responses are not RFC 9457. Register `ProblemDetailsPlugin` (`litestar.plugins.problem_details`) when `application/problem+json` is required:

```python
from litestar import Litestar, get
from litestar.params import FromPath
from litestar.plugins.problem_details import (
    ProblemDetailsConfig,
    ProblemDetailsException,
    ProblemDetailsPlugin,
)


class InsufficientFundsError(Exception):
    pass


def funds_to_problem(exc: InsufficientFundsError) -> ProblemDetailsException:
    return ProblemDetailsException(
        status_code=422,
        type_="https://api.example.com/problems/insufficient-funds",
        title="Insufficient funds",
        detail=str(exc),
    )


@get("/orders/{order_id:int}")
async def get_order(order_id: FromPath[int]) -> dict[str, int]:
    if order_id < 0:
        raise ProblemDetailsException(status_code=404, title="Order not found", detail=f"Missing {order_id}")
    return {"id": order_id}


app = Litestar(
    route_handlers=[get_order],
    plugins=[
        ProblemDetailsPlugin(
            ProblemDetailsConfig(
                enable_for_all_http_exceptions=True,
                exception_to_problem_detail_map={InsufficientFundsError: funds_to_problem},
            )
        )
    ],
)
```

Mapping `extra` merges top-level RFC 9457 extension members; list `extra` serializes under `"extra"`. Set `enable_for_all_http_exceptions=True` so responses stay uniform. When pairing with `VitePlugin`, register `ProblemDetailsPlugin` **after** `VitePlugin` and map both `HTTPException` and `NotFoundException` explicitly (see [plugins.md](plugins.md)).

## Data-Layer Error Mapping (`advanced-alchemy` vs `sqlspec`)

- **`advanced-alchemy`** (`advanced_alchemy.exceptions` -> `exception_to_http_response`): `NotFoundError` -> `404`; `DuplicateKeyError`, `ForeignKeyError`, `IntegrityError` -> `409` (`ConflictError` in `advanced_alchemy.extensions.litestar.exception_handler`, useful in `raises=[ConflictError]`); `MultipleResultsFoundError`, `InvalidRequestError`, fallback `RepositoryError` -> `500`.
  - **Gotcha**: `SQLAlchemyPlugin` skips auto-registering `RepositoryError: exception_to_http_response` if `exception_handlers` contains **any** `int` status-code key (e.g. `500:`) or `RepositoryError` subclass. Register it explicitly alongside integer handlers:

```python
from advanced_alchemy.exceptions import RepositoryError
from advanced_alchemy.extensions.litestar.exception_handler import exception_to_http_response
from litestar import Litestar
from litestar.exceptions.responses import create_exception_response

app = Litestar(
    route_handlers=[],
    exception_handlers={
        500: create_exception_response,
        RepositoryError: exception_to_http_response,
    },
)
```

- **`sqlspec`** (`sqlspec.exceptions`): `SQLSpecPlugin` registers default handlers via `setdefault` mapping `NotFoundError` -> `404` and `IntegrityError` (`UniqueViolationError`, `ForeignKeyViolationError`, `CheckViolationError`, `NotNullViolationError`) -> `409`. Override in `Litestar(exception_handlers={...})`.

Avoid silent `except Exception: pass`, bare `except:`, `str(exc).lower()` branching, and returning raw `str(exc)` on `500` responses. See [openapi.md](openapi.md) and [services-and-repos.md](services-and-repos.md).
