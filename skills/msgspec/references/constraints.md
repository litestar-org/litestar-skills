# msgspec Meta Constraints Reference

- [Numeric Constraints](#numeric-constraints)
- [String Constraints](#string-constraints)
- [Binary Constraints](#binary-constraints)
- [Datetime Constraints](#datetime-constraints)
- [Collection Constraints](#collection-constraints)
- [OpenAPI and JSON Schema Metadata](#openapi-and-json-schema-metadata)
- [Validation Errors and Reusable Aliases](#validation-errors-and-reusable-aliases)

Apply `Meta` via `Annotated[Type, Meta(...)]`. Typed decoding and `msgspec.convert()` validate constraints and report failing paths; direct Struct construction skips them. `Meta` has no `rename` argument — use `msgspec.field(name=...)` or Struct `rename=`.

## Numeric Constraints

Applies to `int` and `float` only (`Decimal` raises `TypeError`; validate `Decimal` bounds in `__post_init__`). Mixing `gt`/`ge` or `lt`/`le` raises `ValueError`. Avoid non-integral float `multiple_of`; prefer integer minor units such as cents.

| Parameter | Description | Example |
| --- | --- | --- |
| `gt` / `ge` | Exclusive / inclusive lower bound | `Meta(gt=0)`, `Meta(ge=0)` |
| `lt` / `le` | Exclusive / inclusive upper bound | `Meta(lt=100)`, `Meta(le=100)` |
| `multiple_of` | Value must be a multiple of N | `Meta(multiple_of=5)` |

```python
from typing import Annotated

import msgspec
from msgspec import Meta

PositiveInt = Annotated[int, Meta(gt=0)]
NonNegInt = Annotated[int, Meta(ge=0)]
Probability = Annotated[float, Meta(ge=0.0, le=1.0)]
PriceCents = Annotated[int, Meta(ge=0, multiple_of=1)]


class Product(msgspec.Struct, kw_only=True):
    id: PositiveInt
    price_cents: PriceCents
    stock: NonNegInt
    rating: Annotated[int, Meta(ge=1, le=5)] = 3
```

## String Constraints

| Parameter | Description | Example |
| --- | --- | --- |
| `min_length` / `max_length` | Character count bounds | `Meta(min_length=1, max_length=255)` |
| `pattern` | Regex pattern (search semantics; anchor with `^` / `$`) | `Meta(pattern=r"^\d{4}$")` |

String constraints and metadata on `dict` keys (e.g. `dict[Slug, int]`) are validated during decoding and emitted under `propertyNames` in JSON Schema.

```python
ShortStr = Annotated[str, Meta(min_length=1, max_length=100)]
EmailStr = Annotated[str, Meta(pattern=r"^[^@]+@[^@]+\.[^@]+$")]
Slug = Annotated[str, Meta(pattern=r"^[a-z0-9-]+$", min_length=1, max_length=64)]


class Article(msgspec.Struct, kw_only=True):
    slug: Slug
    title: ShortStr
    author_email: EmailStr
```

## Binary Constraints

Applies to `bytes`, `bytearray`, and `memoryview`. JSON Schema emits `"type": "string", "contentEncoding": "base64"` with scaled `minLength`/`maxLength` (`4 * ((n + 2) // 3)`).

```python
Token = Annotated[bytes, Meta(min_length=32, max_length=32)]
ZeroCopyChunk = Annotated[memoryview, Meta(min_length=1, max_length=4096)]


class SecurePayload(msgspec.Struct):
    token: Token
    data: Annotated[bytes, Meta(max_length=65536)]
```

## Datetime Constraints

Applies to `datetime.datetime` and `datetime.time`: `tz=True` requires aware values, `tz=False` requires naive values, `tz=None` (default) accepts either.

```python
from datetime import datetime

AwareDatetime = Annotated[datetime, Meta(tz=True)]


class ScheduledTask(msgspec.Struct):
    run_at: AwareDatetime
```

## Collection Constraints

`min_length` and `max_length` apply to `list`, variadic `tuple` (`tuple[T, ...]`), `set`, `frozenset`, and `dict`. Fixed-length tuples (`tuple[int, str]`) raise `TypeError`. `set` and `frozenset` emit `"uniqueItems": True` in JSON Schema.

```python
NonEmptyList = Annotated[list[str], Meta(min_length=1)]
VariadicTuple = Annotated[tuple[int, ...], Meta(min_length=1, max_length=10)]
UniqueTags = Annotated[set[str], Meta(min_length=1, max_length=20)]
```

## OpenAPI and JSON Schema Metadata

| Parameter | Description |
| --- | --- |
| `title` / `description` / `examples` | Field documentation metadata |
| `extra_json_schema` | Dict merged into JSON Schema output |
| `extra` | User metadata retained for `msgspec.inspect.type_info` |

```python
UserId = Annotated[
    int,
    Meta(gt=0, title="User ID", description="Unique identifier", examples=[1, 42], extra={"pii": False}),
]
ISODate = Annotated[str, Meta(pattern=r"^\d{4}-\d{2}-\d{2}$", extra_json_schema={"format": "date"})]

schema = msgspec.json.schema(Article, ref_template="#/components/schemas/{name}")
schemas, components = msgspec.json.schema_components(
    [Article, Product],
    ref_template="#/components/schemas/{name}",
)
```

## Validation Errors and Reusable Aliases

```python
import msgspec

Price = Annotated[float, Meta(gt=0.0)]


class Item(msgspec.Struct):
    price: Price


try:
    msgspec.json.decode(b'{"price": -1.0}', type=Item)
except msgspec.ValidationError as exc:
    print(exc)
```

Define shared aliases once in `types.py` or `constraints.py` (`PositiveInt`, `NonNegInt`, `Port`, `Slug`, `NonEmptyStr`, `Probability`) instead of repeating `Annotated[..., Meta(...)]` across models.
