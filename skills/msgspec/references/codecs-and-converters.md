# msgspec Codecs, Converters & Inspection Reference

Deep reference for `msgspec.json`, `msgspec.msgpack`, `msgspec.yaml`, `msgspec.toml`, `msgspec.Raw`, `msgspec.convert()`, `msgspec.to_builtins()`, `msgspec.structs`, `msgspec.inspect`, and `msgspec.defstruct()` (`0.23.0`).

## Serialization Codecs (`json`, `msgpack`, `yaml`, `toml`) and `Raw`

```python
import msgspec


class User(msgspec.Struct):
    id: int
    name: str
    email: str | None = None


# JSON -- singleton encoder/decoder (cache at module level)
# Encoder kwargs: enc_hook=None, decimal_format="string"|"number"|Callable[[Decimal], Any], uuid_format="canonical"|"hex", order=None|"deterministic"|"sorted"
# Decoder kwargs: type=Any, *, strict=True, dec_hook=None, float_hook=None
encoder = msgspec.json.Encoder()
decoder = msgspec.json.Decoder(User)

data = encoder.encode(User(id=1, name="Alice"))
user = decoder.decode(data)

# Newline-delimited JSON (NDJSON) and zero-allocation buffer writes
ndjson = encoder.encode_lines([user])
users = decoder.decode_lines(ndjson)
buf = bytearray()
encoder.encode_into(user, buf, 0)
pretty = msgspec.json.format(data, indent=2)

# MessagePack (binary; uuid_format also accepts "bytes"; Decoder accepts ext_hook and msgspec.msgpack.Ext)
mp_data = msgspec.msgpack.encode(user)
user_from_mp = msgspec.msgpack.decode(mp_data, type=User)

# YAML (msgspec[yaml]) and TOML (msgspec[toml])
yaml_bytes = msgspec.yaml.encode(user)
user_from_yaml = msgspec.yaml.decode(yaml_bytes, type=User)
toml_bytes = msgspec.toml.encode(user)
user_from_toml = msgspec.toml.decode(toml_bytes, type=User)


# Deferred decoding / zero-copy payload slicing with msgspec.Raw
class Envelope(msgspec.Struct):
    kind: str
    payload: msgspec.Raw


env = msgspec.json.decode(b'{"kind":"user","payload":{"id":1,"name":"Alice"}}', type=Envelope)
detached_raw = env.payload.copy()
inner_user = msgspec.json.decode(detached_raw, type=User)
```

### Custom `enc_hook` and `dec_hook`

`datetime`, `date`, `time`, `timedelta`, `UUID`, `Decimal`, and `Enum` are handled natively — only write hooks for unsupported custom types:

```python
import msgspec


def enc_hook(obj: object) -> object:
    if isinstance(obj, complex):
        return (obj.real, obj.imag)
    raise NotImplementedError(f"Unsupported type: {type(obj)}")


def dec_hook(target_type: type, obj: object) -> object:
    if target_type is complex:
        real, imag = obj  # type: ignore[misc]
        return complex(real, imag)
    raise NotImplementedError(f"Unsupported type: {target_type}")


custom_encoder = msgspec.json.Encoder(enc_hook=enc_hook)
custom_decoder = msgspec.json.Decoder(complex, dec_hook=dec_hook)
```

`TypeError` and `ValueError` raised inside `dec_hook` become path-aware `ValidationError`s; `ValidationError` and `DecodeError` propagate unchanged. Catch `ValidationError` before `DecodeError` (`ValidationError -> DecodeError -> MsgspecError`).

---

## Type Coercion (`convert`) and `to_builtins`

```python
import dataclasses
from datetime import UTC, datetime
from types import MappingProxyType
from typing import TypedDict

import msgspec


class User(msgspec.Struct):
    id: int
    name: str


class UserMap(TypedDict):
    id: int
    name: str


raw = {"id": "42", "name": "Alice"}
user_lax = msgspec.convert(raw, User, strict=False)
typed_keys = msgspec.convert({"1": "Alice"}, dict[int, str], str_keys=True)

# 0.23.0+: TypedDict conversion accepts any Mapping (e.g. MappingProxyType)
proxy_user = msgspec.convert(MappingProxyType({"id": 1, "name": "Ada"}), UserMap)


# Convert attribute objects (dataclasses, attrs, ORM models) with from_attributes=True
@dataclasses.dataclass
class LegacyUser:
    id: int
    name: str


user_from_dc = msgspec.convert(LegacyUser(id=1, name="Alice"), User, from_attributes=True)
```

### Key Behavioral Details

- **UTC `Z` vs `+00:00`**: `msgspec.to_builtins()` and `msgspec.json` encode UTC-aware `datetime` objects with a trailing `"Z"` (`"2026-01-01T12:00:00Z"`), whereas Python's `datetime.isoformat()` emits `"+00:00"`. Normalize test assertions or string comparisons accordingly.
- **Exact `@dataclass` identity check**: With `from_attributes=False` (default), `msgspec.convert(sub_dc, BaseDC)` checks exact `@dataclass` type identity and raises `ValidationError` on subclass instances (`Expected 'object', got 'SubDC'`). Pass `from_attributes=True` or annotate the exact type (or `SkipValidation` in Litestar DI).
- **`dataclass` / `attrs` `default_factory` JSON Schema (`0.23.0+`)**: `msgspec.json.schema()` emits `"default"` for `dataclass` and `attrs` fields using `default_factory` for built-in constructors (`list`, `dict`, `set`, `bytearray`).
- **`msgspec.Raw` passthrough**: `msgspec.Raw` instances pass through `convert()` when the target type is `msgspec.Raw`; decode them into a Struct with `msgspec.json.decode(raw, type=Struct)`.

---

## Struct Helpers (`msgspec.structs`), Inspection & `defstruct`

```python
import copy
from typing import Annotated

import msgspec
from msgspec import Meta


class Account(msgspec.Struct, frozen=True, kw_only=True):
    id: int
    name: str


acct = Account(id=1, name="Ada")
field_map = msgspec.structs.asdict(acct)
field_tuple = msgspec.structs.astuple(acct)

# Copy-and-replace (both invoke __post_init__)
updated = msgspec.structs.replace(acct, name="Grace")
updated_std = copy.replace(acct, name="Grace")

# Mutate a frozen=True Struct inside __post_init__
msgspec.structs.force_setattr(acct, "name", "Ada Lovelace")

# Runtime introspection
for field_info in msgspec.structs.fields(Account):
    assert field_info.required is (
        field_info.default is msgspec.NODEFAULT and field_info.default_factory is msgspec.NODEFAULT
    )

assert msgspec.inspect.is_struct(acct)
assert msgspec.inspect.is_struct_type(Account)
struct_info = msgspec.inspect.type_info(Account)

# Dynamic Struct creation
DynamicModel = msgspec.defstruct(
    "DynamicModel",
    [("id", int), ("score", Annotated[float, Meta(ge=0.0)]), ("active", bool, True)],
    kw_only=True,
)
```

---

## `gc=False` and `array_like=True` Reference-Cycle Guardrail

Only set `gc=False` or `array_like=True` on strictly acyclic scalar/tuple hot-path Structs (`int`, `str`, `float`, `bool`, `bytes`, `UUID`, `datetime`, or nested `gc=False` scalar Structs). Avoid setting `gc=False` on Structs holding mutable containers (`dict`, `list`, `set`, `bytearray`, or arbitrary object references), because omitting the cyclic GC header prevents CPython's cycle collector from reclaiming reference cycles if a container refers back to the Struct. `gc=False` also cannot be combined with `dict=True` or `weakref=True` (including inherited `__weakref__`).
