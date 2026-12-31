# msgspec Litestar Patterns

- [CamelizedBaseStruct and Partial Updates](#camelizedbasestruct-and-partial-updates)
- [Centralized JSON Serialization](#centralized-json-serialization)
- [Exact Dataclass Identity in DI](#exact-dataclass-identity-in-di)
- [Hybrid msgspec and Pydantic](#hybrid-msgspec-and-pydantic)
- [__post_init__ Validation](#__post_init__-validation)
- [DTO vs Response Schema](#dto-vs-response-schema)

Litestar-specific patterns for `msgspec` wire schemas, centralized JSON helpers, DI identity checks, and `MsgspecDTO`.

## `CamelizedBaseStruct` and Partial Updates

```python
from typing import Any
from uuid import UUID

import msgspec


class BaseStruct(msgspec.Struct):
    def to_dict(self) -> dict[str, Any]:
        return msgspec.to_builtins(self)


class CamelizedBaseStruct(BaseStruct, rename="camel"):
    """Camelized base Struct for API wire payloads."""


class Tag(CamelizedBaseStruct):
    id: UUID
    slug: str
    name: str


class PatchBaseStruct(CamelizedBaseStruct, kw_only=True, forbid_unknown_fields=True):
    def to_update_dict(self) -> dict[str, Any]:
        """Return set fields keyed by Python attribute name for updates."""
        return {f: val for f in self.__struct_fields__ if (val := getattr(self, f)) is not msgspec.UNSET}


class TagUpdate(PatchBaseStruct):
    name: str | msgspec.UnsetType = msgspec.UNSET
    description: str | None | msgspec.UnsetType = msgspec.UNSET
```

- `msgspec.to_builtins(self)` emits wire names (`camelCase`) and omits `msgspec.UNSET`.
- `msgspec.structs.asdict(self)` emits Python attribute names (`snake_case`) and retains `msgspec.UNSET` unless filtered.
- Avoid `from __future__ import annotations` in modules defining runtime-introspected Structs; consumer modules may use it.

## Centralized JSON Serialization

Put JSON helpers in `myapp/utils/serialization.py` rather than scattering raw `msgspec.json.encode` / `json.dumps` calls:

- __`sqlspec` in-stack__: re-export `from sqlspec.utils.serializers import from_json, to_json` (already handles UUID, datetime, Enum, Decimal, Pydantic, dataclasses, attrs, and Structs).
- __No `sqlspec`__: wrap module-level `msgspec.json.Encoder` / `Decoder` singletons:

```python
from typing import Any, overload

import msgspec

_encoder = msgspec.json.Encoder()
_decoder = msgspec.json.Decoder()


@overload
def to_json(value: Any, *, as_bytes: bool = False) -> str: ...


@overload
def to_json(value: Any, *, as_bytes: bool = True) -> bytes: ...


def to_json(value: Any, *, as_bytes: bool = False) -> str | bytes:
    encoded = value if isinstance(value, bytes) else _encoder.encode(value)
    return encoded if as_bytes else encoded.decode("utf-8")


def from_json(data: str | bytes, *, type_: type[Any] | None = None) -> Any:
    if type_ is None:
        return _decoder.decode(data)
    return msgspec.json.decode(data, type=type_)
```

Only add an `enc_hook` for unsupported custom types (never duplicate UUID, `datetime`, `Decimal`, `Enum`, `dataclass`, `attrs`, or `Struct`, and never return a JSON string from an `enc_hook`).

## Exact Dataclass Identity in DI

With `from_attributes=False` (default), `msgspec.convert(sub_dc, BaseDC)` raises `ValidationError` on subclass instances. In Litestar DI receiving dependency subclasses, wrap the parameter annotation with `NamedDependency[SkipValidation[...]]` or annotate the exact concrete class.

## Hybrid `msgspec` and Pydantic

Use `CamelizedBaseStruct` alone by default. Pair with Pydantic only when request bodies require `validate_assignment` or Pydantic validators:

```python
from advanced_alchemy.utils.text import camelize
from pydantic import BaseModel, ConfigDict


class BaseSchema(BaseModel):
    model_config = ConfigDict(
        validate_assignment=True,
        from_attributes=True,
        use_enum_values=True,
        arbitrary_types_allowed=True,
    )


class CamelizedBaseSchema(BaseSchema):
    model_config = ConfigDict(populate_by_name=True, alias_generator=camelize)
```

## `__post_init__` Validation

```python
from typing import Literal
from uuid import UUID

import msgspec


class Order(CamelizedBaseStruct, kw_only=True):
    id: UUID
    status: Literal["draft", "placed", "shipped"]
    shipping_address: str | None = None

    def __post_init__(self) -> None:
        if self.status in {"placed", "shipped"} and self.shipping_address is None:
            msg = "shipping_address is required once the order leaves draft"
            raise ValueError(msg)
```

`__post_init__` runs on `__init__`, typed decode, `convert()`, `msgspec.structs.replace()`, and `copy.replace()`. Use `msgspec.structs.force_setattr(self, ...)` to normalize fields on `frozen=True` Structs inside `__post_init__`.

## DTO vs Response Schema

Use `MsgspecDTO[StructType]` when one Struct backs multiple route projections (`dto_field("read-only")` / `DTOConfig(exclude=...)`):

```python
from typing import Annotated

import msgspec
from litestar import post
from litestar.dto import DTOConfig, MsgspecDTO, dto_field
from litestar.params import JSONBody


class User(msgspec.Struct, kw_only=True):
    id: Annotated[int, msgspec.Meta(extra=dto_field("read-only"))] = 1
    name: str
    internal_note: str = ""


class UserCreateDTO(MsgspecDTO[User]):
    config = DTOConfig(exclude={"internal_note"})


class UserReadDTO(MsgspecDTO[User]):
    config = DTOConfig(exclude={"internal_note"})


@post("/users", dto=UserCreateDTO, return_dto=UserReadDTO)
async def create_user(data: JSONBody[User]) -> User:
    return data
```

Default to JSON (`msgspec.json`); use `msgspec.msgpack` only when your wire protocol explicitly requires binary MessagePack.
