---
name: msgspec
description: "Model, validate, and serialize typed payloads with msgspec Struct, Meta, codecs, and tagged unions. Use when editing msgspec schemas, hooks, convert(), or MsgspecDTO. Don't use for Pydantic or ORM models."
license: MIT
user-invocable: false
disable-slash-command: true
---

# msgspec

Typed serialization, validation, and schema modeling with `msgspec` (`Struct`, `Meta`, `json`, `msgpack`, `yaml`, `toml`, `convert()`, and tagged unions).

## Rules

- Use PEP 604 unions (`T | None`), annotate every serialized field, and set `kw_only=True` on Structs with more than two fields.
- Omit `from __future__ import annotations` in modules defining runtime-introspected Structs unless every consumer resolves postponed annotations; consumer modules may use it.
- Configure wire names with `msgspec.field(name=...)` or Struct `rename=`. Never pass a `rename` argument to `msgspec.Meta` — `Meta` holds constraints and JSON Schema metadata only.
- Apply `Annotated[T, Meta(...)]` for bounds, lengths, regex patterns, and timezone checks; direct `Struct(...)` construction skips `Meta`, while `decode()` and `convert()` enforce them. Do not mix `gt`/`ge` or `lt`/`le`, and avoid non-integral float `multiple_of`.
- Restrict `gc=False` and `array_like=True` to strictly acyclic scalar/tuple Structs — mutable containers (`dict`, `list`, `set`, `bytearray`) or object references risk uncollected reference cycles. Never combine `gc=False` with `weakref=True` or `dict=True`.
- Use `msgspec.field(default_factory=...)` for empty mutable defaults (non-empty mutable defaults raise `TypeError`).
- Reuse module-level `Encoder` / `Decoder` singletons via centralized `utils/serialization.py` (re-export `sqlspec.utils.serializers` when `sqlspec` is installed). Add `enc_hook` / `dec_hook` only for types msgspec does not encode natively.
- Catch `ValidationError` before `DecodeError` (`ValidationError -> DecodeError -> MsgspecError`).
- Normalize UTC timestamp comparisons: `msgspec.to_builtins()` and `msgspec.json` emit trailing `"Z"`, while `datetime.isoformat()` emits `"+00:00"`.
- Pass `from_attributes=True` (or the exact runtime class, or `SkipValidation` in Litestar DI) when converting `@dataclass` subclasses, because default `convert()` checks exact dataclass identity.
- Tag every Struct variant in a multi-Struct union with one shared `tag_field`, unique tag values, and one tag type (`str` or `int`).

## Minimal Tagged-Union Example

```python
from datetime import UTC, datetime
from typing import Annotated
import uuid

import msgspec
from msgspec import Meta

NonEmptyStr = Annotated[str, Meta(min_length=1, max_length=255)]
PositiveInt = Annotated[int, Meta(gt=0)]


class UserCreatedEvent(msgspec.Struct, tag="user.created", tag_field="event_type", kw_only=True, gc=False):
    event_id: uuid.UUID
    user_id: PositiveInt
    email: NonEmptyStr
    occurred_at: datetime


class UserDeletedEvent(msgspec.Struct, tag="user.deleted", tag_field="event_type", kw_only=True, gc=False):
    event_id: uuid.UUID
    user_id: PositiveInt
    occurred_at: datetime
    reason: str | None = None


UserEvent = UserCreatedEvent | UserDeletedEvent
_encoder = msgspec.json.Encoder()
_decoder = msgspec.json.Decoder(UserEvent)

event = UserCreatedEvent(
    event_id=uuid.uuid4(),
    user_id=42,
    email="alice@example.com",
    occurred_at=datetime.now(UTC),
)
recovered = _decoder.decode(_encoder.encode(event))
assert isinstance(recovered, UserCreatedEvent)
```

## References

| File | Read when |
| --- | --- |
| [references/codecs-and-converters.md](references/codecs-and-converters.md) | Configuring `json`, `msgpack`, `yaml`, `toml`, `Raw`, `enc_hook`/`dec_hook`, `convert()`, `to_builtins()`, `structs`, `inspect`, `defstruct`, or `gc=False` safety |
| [references/constraints.md](references/constraints.md) | Applying numeric, string, binary, datetime, collection, or JSON Schema `Meta` constraints and `ref_template` |
| [references/tagged-unions.md](references/tagged-unions.md) | Building discriminated unions with default/custom/integer/callable tags, `tag=False`, nested unions, or versioned payloads |
| [references/litestar-patterns.md](references/litestar-patterns.md) | Using `CamelizedBaseStruct`, `PatchBaseStruct` (`UNSET`), centralized `utils/serialization.py`, `MsgspecDTO`, or `SkipValidation` |
