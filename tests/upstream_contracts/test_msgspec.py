"""Upstream contract verification for msgspec."""

import dataclasses
import enum
import inspect as stdlib_inspect
import types
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Generic, Literal, TypedDict, TypeVar, cast

import msgspec
import pytest
from litestar import Litestar, post
from litestar.dto import DTOConfig, MsgspecDTO, dto_field
from litestar.params import JSONBody
from litestar.testing import TestClient


def test_public_api_and_exceptions() -> None:
    """Verify top-level exports, inspect types, and exception hierarchy."""
    expected_exports = {
        "NODEFAULT",
        "UNSET",
        "DecodeError",
        "EncodeError",
        "Meta",
        "MsgspecError",
        "Raw",
        "Struct",
        "StructMeta",
        "UnsetType",
        "ValidationError",
        "convert",
        "defstruct",
        "field",
        "inspect",
        "json",
        "msgpack",
        "structs",
        "to_builtins",
        "toml",
        "yaml",
    }
    assert expected_exports <= set(dir(msgspec))
    assert "FrozenDictType" in set(dir(msgspec.inspect))
    assert issubclass(msgspec.EncodeError, msgspec.MsgspecError)
    assert issubclass(msgspec.DecodeError, msgspec.MsgspecError)
    assert issubclass(msgspec.ValidationError, msgspec.DecodeError)
    assert isinstance(msgspec.UNSET, msgspec.UnsetType)
    assert bool(msgspec.UNSET) is False


def test_struct_options_and_helpers() -> None:
    """Verify gc=False guards (direct and inherited), StructConfig, alias reset, and replace hooks."""
    with pytest.raises(ValueError, match="Cannot set gc=False and dict=True"):
        msgspec.defstruct("InvalidDictStruct", [("x", int)], gc=False, dict=True)
    with pytest.raises(ValueError, match="Cannot set gc=False and weakref=True"):
        msgspec.defstruct("InvalidWeakrefStruct", [("x", int)], gc=False, weakref=True)

    class WeakBase(msgspec.Struct, weakref=True):
        x: int

    with pytest.raises(ValueError, match="Cannot set gc=False and weakref=True"):
        msgspec.defstruct("InvalidInheritedWeakref", [("y", int)], bases=(WeakBase,), gc=False)
    with pytest.raises(TypeError, match="non-empty mutable collection"):
        msgspec.defstruct("InvalidMutableDefault", [("items", list[int], [1])])

    class User(
        msgspec.Struct,
        tag="user",
        tag_field="kind",
        rename="camel",
        omit_defaults=True,
        forbid_unknown_fields=True,
        frozen=True,
        eq=True,
        order=True,
        kw_only=True,
        repr_omit_defaults=True,
        array_like=False,
        gc=True,
        weakref=True,
        dict=True,
        cache_hash=True,
    ):
        first_name: str
        nickname: str | msgspec.UnsetType = msgspec.UNSET
        role: str = msgspec.field(default="member", name="userRole")

    cfg = User.__struct_config__
    assert isinstance(cfg, msgspec.structs.StructConfig)
    assert (
        cfg.tag,
        cfg.tag_field,
        cfg.omit_defaults,
        cfg.forbid_unknown_fields,
        cfg.frozen,
        cfg.eq,
        cfg.order,
        cfg.repr_omit_defaults,
        cfg.array_like,
        cfg.gc,
        cfg.weakref,
        cfg.dict,
        cfg.cache_hash,
    ) == ("user", "kind", True, True, True, True, True, True, False, True, True, True, True)

    u = User(first_name="Ada")
    assert msgspec.to_builtins(u) == {"kind": "user", "firstName": "Ada"}
    assert msgspec.structs.asdict(u) == {"first_name": "Ada", "nickname": msgspec.UNSET, "role": "member"}
    assert msgspec.structs.astuple(u) == ("Ada", msgspec.UNSET, "member")
    msgspec.structs.force_setattr(u, "first_name", "Grace")
    assert u.first_name == "Grace"

    field_infos = msgspec.structs.fields(User)
    assert [f.name for f in field_infos] == ["first_name", "nickname", "role"]
    assert [f.encode_name for f in field_infos] == ["firstName", "nickname", "userRole"]
    assert [f.required for f in field_infos] == [True, False, False]
    assert field_infos[0].default is msgspec.NODEFAULT
    assert msgspec.inspect.is_struct(u) is True
    assert msgspec.inspect.is_struct_type(User) is True
    assert isinstance(User, msgspec.StructMeta)

    class AliasBase(msgspec.Struct):
        first_name: str = msgspec.field(name="firstName")

    class AliasResetChild(AliasBase):
        first_name: str = msgspec.field(name="first_name")

    assert msgspec.json.encode(AliasResetChild(first_name="Ada")) == b'{"first_name":"Ada"}'

    class PostInitStruct(msgspec.Struct):
        count: int
        initialized: bool = False

        def __post_init__(self) -> None:
            self.initialized = True

    replaced = msgspec.structs.replace(PostInitStruct(count=1), count=2)
    assert (replaced.count, replaced.initialized) == (2, True)
    copied = PostInitStruct(count=1).__replace__(count=3)
    assert (copied.count, copied.initialized) == (3, True)


def test_meta_schema_and_codecs() -> None:
    """Verify Meta guards, JSON Schema options, codecs (including pyyaml integration), Raw, and dec_hook."""
    with pytest.raises(TypeError, match=r"(?:'rename' is an invalid|unexpected) keyword argument"):
        cast("Any", msgspec.Meta)(rename="camel")
    with pytest.raises(ValueError, match="Cannot specify both `gt` and `ge`"):
        cast("Any", msgspec.Meta)(gt=0, ge=0)
    with pytest.raises(ValueError, match="Cannot specify both `lt` and `le`"):
        cast("Any", msgspec.Meta)(lt=10, le=10)
    with pytest.raises(TypeError, match="Can only set `gt` on a numeric type"):
        msgspec.json.Decoder(Annotated[Decimal, msgspec.Meta(gt=0)])
    with pytest.raises(TypeError, match="Can only set `min_length` on a str, bytes, or collection type"):
        msgspec.json.Decoder(Annotated[tuple[int, str], msgspec.Meta(min_length=1)])

    class Item(msgspec.Struct):
        tags: set[Annotated[str, msgspec.Meta(min_length=1)]]
        scores: Annotated[tuple[int, ...], msgspec.Meta(min_length=1)]
        counts: dict[Annotated[str, msgspec.Meta(pattern=r"^[a-z0-9-]+$", title="Slug")], int]
        buf: bytearray = msgspec.field(default_factory=bytearray)
        note: str | None = None

    schema_params = stdlib_inspect.signature(msgspec.json.schema).parameters
    assert "ref_template" in schema_params
    assert "schema_hook" in schema_params
    item_schema = msgspec.json.schema(Item, ref_template="#/components/schemas/{name}")
    assert item_schema["$ref"] == "#/components/schemas/Item"
    defs = item_schema["$defs"]["Item"]
    assert defs["properties"]["tags"]["uniqueItems"] is True
    assert defs["properties"]["buf"]["default"] == ""
    assert defs["properties"]["note"]["anyOf"][-1] == {"type": "null"}
    assert defs["properties"]["counts"]["propertyNames"] == {"title": "Slug", "pattern": "^[a-z0-9-]+$"}

    assert msgspec.json.decode(b"true", type=Literal[True]) is True
    assert msgspec.json.schema(Literal[1, None]) == {"enum": [None, 1]}

    class Color(enum.Enum):
        RED = "red"

    assert msgspec.json.encode({Color.RED: 1}) == b'{"red":1}'
    assert msgspec.json.Encoder(decimal_format=float).encode(Decimal("1.25")) == b"1.25"
    mp_dec_encoder = msgspec.msgpack.Encoder(decimal_format=float)
    assert msgspec.msgpack.decode(mp_dec_encoder.encode(Decimal("1.25"))) == 1.25
    ext = msgspec.msgpack.decode(msgspec.msgpack.encode(msgspec.msgpack.Ext(1, b"payload")))
    assert isinstance(ext, msgspec.msgpack.Ext)
    assert (ext.code, bytes(ext.data)) == (1, b"payload")

    item_t = TypeVar("item_t")

    class Box(msgspec.Struct, Generic[item_t]):
        value: item_t

    assert msgspec.json.decode(b'{"value":42}', type=Box[int]) == Box(value=42)
    assert msgspec.yaml.decode(msgspec.yaml.encode({"x": 1}), type=dict[str, int]) == {"x": 1}
    assert msgspec.toml.decode(b"x = 1", type=dict[str, int]) == {"x": 1}

    raw = msgspec.Raw(b'{"tags":["a"],"scores":[1,2],"counts":{"ok-1":3}}')
    assert msgspec.convert(raw.copy(), msgspec.Raw) == raw
    assert msgspec.json.decode(raw.copy(), type=Item) == Item(tags={"a"}, scores=(1, 2), counts={"ok-1": 3})

    def raising_dec_hook(tp: type, obj: object) -> object:
        if tp is complex:
            raise msgspec.DecodeError("custom decode failure")
        raise NotImplementedError

    with pytest.raises(msgspec.DecodeError, match="custom decode failure") as exc_info:
        msgspec.json.decode(b'"bad"', type=complex, dec_hook=raising_dec_hook)
    assert type(exc_info.value) is msgspec.DecodeError

    assert {"Encoder", "Decoder", "encode", "decode", "format", "schema", "schema_components"} <= set(dir(msgspec.json))
    assert {"Encoder", "Decoder", "Ext", "encode", "decode"} <= set(dir(msgspec.msgpack))
    assert set(msgspec.yaml.__all__) == {"encode", "decode"}
    assert set(msgspec.toml.__all__) == {"encode", "decode"}


def test_msgspec_dto_roundtrip() -> None:
    """Verify MsgspecDTO respects read-only dto_field metadata and exclude rules."""

    class Account(msgspec.Struct, kw_only=True):
        id: Annotated[int, msgspec.Meta(extra=dto_field("read-only"))] = 1
        name: str
        internal_note: str = "audit-only"

    class AccountDTO(MsgspecDTO[Account]):
        config = DTOConfig(exclude={"internal_note"})

    @post("/accounts", dto=AccountDTO, return_dto=AccountDTO, sync_to_thread=False)
    def create_account(data: JSONBody[Account]) -> Account:
        return data

    with TestClient(app=Litestar(route_handlers=[create_account])) as client:
        response = client.post("/accounts", json={"name": "Ada", "id": 999})
        assert response.status_code == 201
        assert response.json() == {"id": 1, "name": "Ada"}


def test_convert_utc_and_dataclass_defaults() -> None:
    """Verify MappingProxyType conversion, default_factory schema, UTC Z suffix, and dataclass identity."""

    class UserTypedDict(TypedDict):
        id: int
        name: str

    assert msgspec.convert(types.MappingProxyType({"id": 7, "name": "Ada"}), UserTypedDict) == {"id": 7, "name": "Ada"}

    @dataclasses.dataclass
    class DefaultFactoryDataclass:
        items: list[int] = dataclasses.field(default_factory=cast("Callable[[], list[int]]", list))
        meta: dict[str, int] = dataclasses.field(default_factory=cast("Callable[[], dict[str, int]]", dict))

    props = msgspec.json.schema(DefaultFactoryDataclass)["$defs"]["DefaultFactoryDataclass"]["properties"]
    assert props["items"]["default"] == []
    assert props["meta"]["default"] == {}

    utc_dt = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    assert msgspec.to_builtins(utc_dt) == "2026-01-01T12:00:00Z"
    assert utc_dt.isoformat() == "2026-01-01T12:00:00+00:00"

    @dataclasses.dataclass
    class BaseDataclass:
        x: int

    @dataclasses.dataclass
    class SubDataclass(BaseDataclass):
        y: int

    with pytest.raises(msgspec.ValidationError, match="Expected `object`, got `SubDataclass`"):
        msgspec.convert(SubDataclass(1, 2), BaseDataclass, from_attributes=False)
    assert msgspec.convert(SubDataclass(1, 2), BaseDataclass, from_attributes=True) == BaseDataclass(1)
