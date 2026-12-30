# DTOs (`msgspec`, `DataclassDTO`, `PydanticDTO`, `SQLAlchemyDTO`)

Contents:

- [Stack Selection and `CamelizedBaseStruct`](#stack-selection-and-camelizedbasestruct)
- [`MsgspecDTO` and `DataclassDTO`](#msgspecdto-and-dataclassdto)
- [`DTOConfig` Options](#dtoconfig-options)
- [Field Marking (`DTOField`, `dto_field`, `Mark`)](#field-marking-dtofield-dto_field-mark)
- [`DTOData[T]`](#dtodatat)
- [`SQLAlchemyDTO` and `PydanticDTO`](#sqlalchemydto-and-pydanticdto)
- [OpenAPI Required vs Nullable and Body Markers](#openapi-required-vs-nullable-and-body-markers)

## Stack Selection and `CamelizedBaseStruct`

| Scenario | Choice | Import |
| --- | --- | --- |
| Greenfield API schemas & hot paths | `msgspec.Struct(..., rename="camel")` | `import msgspec` |
| Subset an existing `msgspec.Struct` | `MsgspecDTO[T]` | `from litestar.dto import DTOConfig, MsgspecDTO` |
| Subset a stdlib `@dataclass` | `DataclassDTO[T]` | `from litestar.dto import DataclassDTO, DTOConfig` |
| Pydantic-led project | `PydanticDTO[T]` + `PydanticPlugin` | `from litestar.plugins.pydantic import PydanticDTO, PydanticPlugin` |
| Subset a SQLAlchemy ORM model | `SQLAlchemyDTO[T]` + `SQLAlchemyDTOConfig` | `from advanced_alchemy.extensions.litestar import SQLAlchemyDTO, SQLAlchemyDTOConfig` |

Always import `SQLAlchemyDTO` / `SQLAlchemyDTOConfig` from `advanced_alchemy.extensions.litestar` (`litestar.plugins.sqlalchemy` is deprecated since 2.18 and removed in 3.0). For deep `msgspec.Struct` features, see sibling skill `msgspec`.

```python
import msgspec


class CamelizedBaseStruct(msgspec.Struct, rename="camel"):
    """snake_case in Python, camelCase on the wire."""

    def to_dict(self) -> dict[str, object]:
        return msgspec.to_builtins(self)
```

## `MsgspecDTO` and `DataclassDTO`

```python
from dataclasses import dataclass
from typing import Annotated, ClassVar

from litestar import get
from litestar.dto import DataclassDTO, DTOConfig, MsgspecDTO
from litestar.params import FromPath


@dataclass
class User:
    id: int
    name: str
    password_hash: str

    @property
    def display_label(self) -> str:
        return f"{self.name} (#{self.id})"


class UserReadDTO(DataclassDTO[User]):
    __schema_name__: ClassVar[str | None] = "PublicUser"
    config = DTOConfig(
        exclude={"password_hash"},
        rename_fields={"name": "full_name"},
        rename_strategy="camel",
    )


UserSummaryDTO = MsgspecDTO[Annotated[User, DTOConfig(include={"id", "name"}, rename_strategy="camel")]]


@get("/users/{user_id:int}", return_dto=UserReadDTO)
async def get_user(user_id: FromPath[int]) -> User:
    return User(id=user_id, name="Ada", password_hash="secret")
```

Public `@property` getters are included automatically as `Mark.READ_ONLY` (`_` properties are private). Declare `dto` (request) and `return_dto` (response) on `Litestar`, `Router`, `Controller`, or handler. Unset `return_dto` falls back to `dto`; set `dto=None` or `return_dto=None` on a handler to disable an inherited DTO. Avoid `from __future__ import annotations` when passing forward refs into `AbstractDTO[...]`.

## `DTOConfig` Options

| Knob | Default | Purpose |
| --- | --- | --- |
| `exclude` | `set()` | Drop fields (supports dot paths `"address.street"`). Mutually exclusive with `include`. |
| `include` | `set()` | Whitelist fields (supports dot paths). Mutually exclusive with `exclude`. |
| `rename_fields` | `{}` | Explicit rename map (bypasses `rename_strategy`). |
| `rename_strategy` | `None` | `"camel"`, `"pascal"`, `"upper"`, `"lower"`, or `Callable[[str], str]`. |
| `max_nested_depth` | `1` | Max recursion depth for nested models. |
| `partial` | `False` | Marks all fields optional (`UNSET`) for `PATCH`. |
| `underscore_fields_private` | `True` | Marks `_` fields as `Mark.PRIVATE`. |
| `forbid_unknown_fields` | `False` | Raises `ValidationException` on unknown payload keys. |
| `experimental_codegen_backend` | `None` | `DTOCodegenBackend` runs unless `False`. |

## Field Marking (`DTOField`, `dto_field`, `Mark`)

| Mark | Inbound (`dto`) | Outbound (`return_dto`) | Typical Use |
| --- | --- | --- | --- |
| `Mark.READ_ONLY` (`"read-only"`) | Excluded | Included | `id`, `created_at`, computed properties |
| `Mark.WRITE_ONLY` (`"write-only"`) | Included | Excluded | `password`, one-time tokens |
| `Mark.PRIVATE` (`"private"`) | Excluded | Excluded | `password_hash`, internal state |

Use `Annotated[T, DTOField(mark=Mark.READ_ONLY)]` everywhere (`msgspec.Struct`, `@dataclass`, Pydantic `BaseModel`, SQLAlchemy `Mapped[...]`). Use `dto_field("read-only")` only for `@dataclass` `field(metadata=...)` or SQLAlchemy `mapped_column(info=...)` / `relationship(info=...)` (metadata takes precedence over `Annotated`). Avoid Pydantic `Field(extra=dto_field(...))` or `json_schema_extra` (deprecated, removed in 3.0).

```python
from typing import Annotated

import msgspec
from litestar.dto import DTOField, Mark


class Account(msgspec.Struct):
    id: Annotated[int, DTOField(mark=Mark.READ_ONLY)]
    email: str
    password: Annotated[str, DTOField(mark=Mark.WRITE_ONLY)]
    password_hash: Annotated[str, DTOField(mark=Mark.PRIVATE)] = ""
```

## `DTOData[T]`

When required fields are excluded or `partial=True` is set, annotate `data: JSONBody[DTOData[T]]` (or `RequestBody[DTOData[T]]`):

```python
from uuid import UUID, uuid4

from litestar import patch, post
from litestar.dto import DTOConfig, DTOData, MsgspecDTO
from litestar.params import FromPath, JSONBody


class Item(msgspec.Struct):
    id: UUID
    name: str
    country: str = "US"


class ItemWriteDTO(MsgspecDTO[Item]):
    config = DTOConfig(exclude={"id"}, forbid_unknown_fields=True)


class ItemPatchDTO(MsgspecDTO[Item]):
    config = DTOConfig(exclude={"id"}, partial=True, forbid_unknown_fields=True)


@post("/items", dto=ItemWriteDTO)
async def create_item(data: JSONBody[DTOData[Item]]) -> Item:
    return data.create_instance(id=uuid4())


@patch("/items/{item_id:uuid}", dto=ItemPatchDTO)
async def patch_item(item_id: FromPath[UUID], data: JSONBody[DTOData[Item]]) -> Item:
    existing = Item(id=item_id, name="old")
    return data.update_instance(existing)
```

- `data.create_instance(**kwargs)` — builds `T` (kwargs override payload; supports `nested__field=`).
- `data.update_instance(instance, **kwargs)` — mutates present fields in place via `setattr`.
- `data.as_builtins()` — returns validated plain Python dict/builtins for service calls.

## `SQLAlchemyDTO` and `PydanticDTO`

- **`SQLAlchemyDTO` / `SQLAlchemyDTOConfig`** (`advanced_alchemy.extensions.litestar`): `exclude`, `include`, and `rename_fields` accept strings or `InstrumentedAttribute` descriptors (e.g., `exclude={UserModel.created_at}`). `include_implicit_fields` defaults to `True` (set `False` or `"hybrid-only"` to restrict unannotated descriptors). Nullable `MANYTOONE` and inverse one-to-one relationships become optional automatically.
- **`PydanticDTO` / `PydanticPlugin`** (`litestar.plugins.pydantic`): maps `ValidationError` to HTTP `400` `ValidationException` with structured `extra` details. `ConfigDict(extra="forbid")` auto-enables `forbid_unknown_fields=True`. `PydanticPlugin` configures app-wide flags (`prefer_alias`, `validate_strict`, `round_trip`, `exclude_none`, `exclude_unset`, `exclude_defaults`).

```python
from litestar.dto import DTOConfig
from litestar.plugins.pydantic import PydanticDTO, PydanticPlugin
from pydantic import BaseModel, ConfigDict


class CustomerModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    email: str


class CustomerDTO(PydanticDTO[CustomerModel]):
    config = DTOConfig(rename_strategy="camel")


pydantic_plugin = PydanticPlugin(prefer_alias=True, validate_strict=False)
```

## OpenAPI Required vs Nullable and Body Markers

OpenAPI requiredness follows the Python default, not `| None`:

- `display_name: str | None` -> **required and nullable** (must be present, may be `null`).
- `biography: str | None = None` -> **optional and nullable** (may be omitted).

Use `JSONBody[T]` / `RequestBody[T]` (`application/json`), `MsgPackBody[T]` (`application/x-msgpack`), `MultipartBody[T]` (`multipart/form-data`), or `URLEncodedBody[T]` (`application/x-www-form-urlencoded`). Use `Annotated[T, Body(...)]` for `multipart_form_part_limit`, `schema_extra`, `examples`, or `schema_component_key`.

See [openapi.md](openapi.md), [services-and-repos.md](services-and-repos.md), and [filters-and-pagination.md](filters-and-pagination.md).
