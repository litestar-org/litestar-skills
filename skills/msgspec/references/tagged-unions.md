# msgspec Tagged Union Patterns

- [Default and Custom Tags](#default-and-custom-tags)
- [Custom Tag Field and Integer Tags](#custom-tag-field-and-integer-tags)
- [Callable Tags, Inheritance, and array_like](#callable-tags-inheritance-and-array_like)
- [Nested Unions, Versioning, and Dispatch](#nested-unions-versioning-and-dispatch)
- [Common Mistakes](#common-mistakes)

Tagged (discriminated) unions dispatch to the matching `Struct` type during decoding by reading one discriminator field before validating body fields.

## Default and Custom Tags

`tag=True` uses the class name as the tag value and `"type"` as `tag_field`. Custom strings override the tag value:

```python
import msgspec


class Dog(msgspec.Struct, tag=True):
    name: str
    breed: str


class Cat(msgspec.Struct, tag=True):
    name: str
    indoor: bool


Animal = Dog | Cat
animal = msgspec.json.decode(b'{"type":"Dog","name":"Rex","breed":"Lab"}', type=Animal)
assert isinstance(animal, Dog)


class CreateEvent(msgspec.Struct, tag="create"):
    resource_id: int
    created_by: str


class DeleteEvent(msgspec.Struct, tag="delete"):
    resource_id: int
    deleted_by: str
    soft: bool = True


Event = CreateEvent | DeleteEvent
```

## Custom Tag Field and Integer Tags

Every variant in one union must share the same `tag_field` and tag value type (`str` or signed 64-bit `int`; never mix them):

```python
class V1Request(msgspec.Struct, tag="v1", tag_field="version", kw_only=True):
    payload: str


class V2Request(msgspec.Struct, tag="v2", tag_field="version", kw_only=True):
    payload: str
    metadata: dict[str, str] = msgspec.field(default_factory=dict)


Request = V1Request | V2Request


class PingMessage(msgspec.Struct, tag=1):
    seq: int


class PongMessage(msgspec.Struct, tag=2):
    seq: int


Message = PingMessage | PongMessage
```

## Callable Tags, Inheritance, and `array_like`

Set a shared tag policy on a base `Struct` (callable receives the subclass's qualified name), and pass `tag=False` to opt a helper subclass out:

```python
class TaggedMessage(msgspec.Struct, tag_field="kind", tag=str.lower):
    pass


class Started(TaggedMessage):
    job_id: int


class Stopped(TaggedMessage):
    job_id: int


class InternalHelper(TaggedMessage, tag=False):
    note: str


LifecycleMessage = Started | Stopped
```

With `array_like=True`, the tag occupies element `0` (`[tag, field1, ...]`). Object-like tagged unions emit `anyOf` + `discriminator` (`propertyName` and `mapping` formatted with `ref_template`) in `msgspec.json.schema()`.

## Nested Unions, Versioning, and Dispatch

```python
class CreateUserV1(msgspec.Struct, tag="v1", tag_field="api_version", kw_only=True):
    username: str
    email: str


class CreateUserV2(msgspec.Struct, tag="v2", tag_field="api_version", kw_only=True):
    username: str
    email: str
    display_name: str | None = None
    locale: str = "en"


CreateUserRequest = CreateUserV1 | CreateUserV2
_decoder = msgspec.json.Decoder(CreateUserRequest)


async def handle_create_user(body: bytes) -> dict[str, object]:
    request = _decoder.decode(body)
    match request:
        case CreateUserV1(username=u, email=e):
            return {"version": 1, "username": u, "email": e}
        case CreateUserV2(username=u, email=e, display_name=d, locale=loc):
            return {"version": 2, "username": u, "email": e, "display_name": d, "locale": loc}
```

Unions can also be nested directly as fields (`content: TextContent | ImageContent`) on parent Structs.

## Common Mistakes

- **Mixed `tag_field`**: all variants must declare the same `tag_field` (e.g. `"kind"`).
- **Duplicate tag values**: every variant needs a unique tag value.
- **Multiple untagged Structs**: a union may contain at most one untagged `Struct`; tag every Struct when two or more appear in the same union.
