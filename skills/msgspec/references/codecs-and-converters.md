# msgspec Codecs, Converters, and Inspection

- [Serialization Codecs and Raw](#serialization-codecs-and-raw)
- [Custom enc_hook and dec_hook](#custom-enc_hook-and-dec_hook)
- [Type Coercion and to_builtins](#type-coercion-and-to_builtins)
- [Struct Helpers, Inspection, and defstruct](#struct-helpers-inspection-and-defstruct)
- [gc=False and array_like=True Safety](#gcfalse-and-array_liketrue-safety)

Reference for `msgspec.json`, `msgspec.msgpack`, `msgspec.yaml`, `msgspec.toml`, `msgspec.Raw`, `msgspec.convert()`, `msgspec.to_builtins()`, `msgspec.structs`, `msgspec.inspect`, and `msgspec.defstruct()`.

## Serialization Codecs and `Raw`

```python
import msgspec


class User(msgspec.Struct):
    id: int
    name: str
    email: str | None = None


encoder = msgspec.json.Encoder()
decoder = msgspec.json.Decoder(User)

data = encoder.encode(User(id=1, name="Alice"))
user = decoder.decode(data)

ndjson = encoder.encode_lines([user])
users = decoder.decode_lines(ndjson)
buf = bytearray()
encoder.encode_into(user, buf, 0)
pretty = msgspec.json.format(data, indent=2)

mp_data = msgspec.msgpack.encode(user)
user_from_mp = msgspec.msgpack.decode(mp_data, type=User)

yaml_bytes = msgspec.yaml.encode(user)
user_from_yaml = msgspec.yaml.decode(yaml_bytes, type=User)
toml_bytes = msgspec.toml.encode(user)
user_from_toml = msgspec.toml.decode(toml_bytes, type=User)


class Envelope(msgspec.Struct):
    kind: str
    payload: msgspec.Raw


env = msgspec.json.decode(b'{"kind":"user","payload":{"id":1,"name":"Alice"}}', type=Envelope)
inner_user = msgspec.json.decode(env.payload.copy(), type=User)
```

- `json.Encoder` accepts `enc_hook`, `decimal_format` (`"string"` | `"number"` | callable), `uuid_format` (`"canonical"` | `"hex"`), and `order` (`None` | `"deterministic"` | `"sorted"`).
- `json.Decoder` accepts `type`, `strict=True`, `dec_hook`, and `float_hook`.
- `msgpack` also supports `uuid_format="bytes"`, `ext_hook`, and `msgspec.msgpack.Ext`.

## Custom `enc_hook` and `dec_hook`

`datetime`, `date`, `time`, `timedelta`, `UUID`, `Decimal`, and `Enum` are built in. Only hook unsupported custom types:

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

`TypeError` and `ValueError` inside `dec_hook` become path-aware `ValidationError`s; `ValidationError` and `DecodeError` propagate unchanged. Catch `ValidationError` before `DecodeError`.

## Type Coercion and `to_builtins`

```python
import dataclasses
from types import MappingProxyType
from typing import TypedDict

import msgspec


class User(msgspec.Struct):
    id: int
    name: str


class UserMap(TypedDict):
    id: int
    name: str


user_lax = msgspec.convert({"id": "42", "name": "Alice"}, User, strict=False)
typed_keys = msgspec.convert({"1": "Alice"}, dict[int, str], str_keys=True)
proxy_user = msgspec.convert(MappingProxyType({"id": 1, "name": "Ada"}), UserMap)


@dataclasses.dataclass
class LegacyUser:
    id: int
    name: str


user_from_dc = msgspec.convert(LegacyUser(id=1, name="Alice"), User, from_attributes=True)
```

- **UTC `"Z"` vs `"+00:00"`**: `msgspec.to_builtins()` and `msgspec.json` encode UTC-aware `datetime` values with `"Z"`, whereas `datetime.isoformat()` emits `"+00:00"`.
- **Exact `@dataclass` identity**: with `from_attributes=False` (default), `msgspec.convert(sub_dc, BaseDC)` raises `ValidationError` on subclass instances; pass `from_attributes=True` or the exact type.
- **Mapping conversion**: `convert(mapping, MyTypedDict)` accepts non-dict `Mapping`s such as `MappingProxyType`.
- **`default_factory` JSON Schema**: `msgspec.json.schema()` emits `"default"` for `dataclass`/`attrs` fields using built-in constructors (`list`, `dict`, `set`, `bytearray`).
- **`Raw` passthrough**: `msgspec.Raw` passes through `convert()` when targeting `msgspec.Raw`.

## Struct Helpers, Inspection, and `defstruct`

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
updated = msgspec.structs.replace(acct, name="Grace")
updated_std = copy.replace(acct, name="Grace")
msgspec.structs.force_setattr(acct, "name", "Ada Lovelace")

for info in msgspec.structs.fields(Account):
    assert info.required is (info.default is msgspec.NODEFAULT and info.default_factory is msgspec.NODEFAULT)

assert msgspec.inspect.is_struct(acct)
assert msgspec.inspect.is_struct_type(Account)
struct_info = msgspec.inspect.type_info(Account)

DynamicModel = msgspec.defstruct(
    "DynamicModel",
    [("id", int), ("score", Annotated[float, Meta(ge=0.0)]), ("active", bool, True)],
    kw_only=True,
)
```

Both `msgspec.structs.replace()` and `copy.replace()` invoke `__post_init__`.

## `gc=False` and `array_like=True` Safety

Use `gc=False` or `array_like=True` only on strictly acyclic scalar/tuple Structs (`int`, `str`, `float`, `bool`, `bytes`, `UUID`, `datetime`, or nested `gc=False` scalar Structs). Mutable containers (`dict`, `list`, `set`, `bytearray`) or arbitrary object references can form uncollected reference cycles when the cyclic GC header is omitted. `gc=False` also raises `ValueError` when combined with `dict=True` or `weakref=True` (including inherited `__weakref__`).
