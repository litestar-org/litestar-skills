"""Upstream API contract tests for the msgspec skill."""

import dataclasses
import enum
import inspect as stdlib_inspect
import types
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, TypedDict, cast

import msgspec
import pytest
from litestar import Litestar, post
from litestar.dto import DTOConfig, MsgspecDTO, dto_field
from litestar.params import JSONBody
from litestar.testing import TestClient


def test_msgspec_public_api_and_exceptions() -> None:
    """Verify top-level exports and exception hierarchy claimed by the skill."""
    expected_exports = {
        "NODEFAULT",
        "UNSET",
        "DecodeError",
        "EncodeError",
        "Meta",
        "MsgspecError",
        "Raw",
        "Struct",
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
    assert issubclass(msgspec.EncodeError, msgspec.MsgspecError)
    assert issubclass(msgspec.DecodeError, msgspec.MsgspecError)
    assert issubclass(msgspec.ValidationError, msgspec.DecodeError)
    assert isinstance(msgspec.UNSET, msgspec.UnsetType)
    assert bool(msgspec.UNSET) is False


def test_msgspec_struct_options_and_helpers() -> None:
    """Verify gc=False guards, Struct options, force_setattr, fields, and replace hooks."""
    with pytest.raises(ValueError, match="Cannot set gc=False and dict=True"):
        msgspec.defstruct("InvalidDictStruct", [("x", int)], gc=False, dict=True)

    with pytest.raises(ValueError, match="Cannot set gc=False and weakref=True"):
        msgspec.defstruct("InvalidWeakrefStruct", [("x", int)], gc=False, weakref=True)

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
        kw_only=True,
    ):
        first_name: str
        nickname: str | msgspec.UnsetType = msgspec.UNSET
        role: str = msgspec.field(default="member", name="userRole")

    u = User(first_name="Ada")
    assert msgspec.to_builtins(u) == {"kind": "user", "firstName": "Ada"}
    assert msgspec.structs.asdict(u) == {"first_name": "Ada", "nickname": msgspec.UNSET, "role": "member"}
    assert msgspec.structs.astuple(u) == ("Ada", msgspec.UNSET, "member")

    msgspec.structs.force_setattr(u, "first_name", "Grace")
    assert u.first_name == "Grace"

    field_infos = msgspec.structs.fields(User)
    assert [f.encode_name for f in field_infos] == ["firstName", "nickname", "userRole"]
    assert [f.required for f in field_infos] == [True, False, False]
    assert msgspec.inspect.is_struct(u) is True
    assert msgspec.inspect.is_struct_type(User) is True

    class PostInitStruct(msgspec.Struct):
        count: int
        initialized: bool = False

        def __post_init__(self) -> None:
            self.initialized = True

    assert msgspec.structs.replace(PostInitStruct(count=1), count=2).initialized is True
    assert PostInitStruct(count=1).__replace__(count=3).initialized is True


def test_msgspec_meta_schema_codecs_and_dto() -> None:
    """Verify Meta rules, ref_template, codecs, Raw, dec_hook, and MsgspecDTO."""
    with pytest.raises(TypeError):
        cast("Any", msgspec.Meta)(rename="camel")

    with pytest.raises(ValueError, match="Cannot specify both `gt` and `ge`"):
        cast("Any", msgspec.Meta)(gt=0, ge=0)

    with pytest.raises(ValueError, match="Cannot specify both `lt` and `le`"):
        cast("Any", msgspec.Meta)(lt=10, le=10)

    with pytest.raises(TypeError):
        msgspec.json.Decoder(Annotated[Decimal, msgspec.Meta(gt=0)])

    with pytest.raises(TypeError):
        msgspec.json.Decoder(Annotated[tuple[int, str], msgspec.Meta(min_length=1)])

    class Item(msgspec.Struct):
        tags: set[Annotated[str, msgspec.Meta(min_length=1)]]
        counts: dict[Annotated[str, msgspec.Meta(pattern=r"^[a-z0-9-]+$", title="Slug")], int]

    assert "ref_template" in stdlib_inspect.signature(msgspec.json.schema).parameters
    item_schema = msgspec.json.schema(Item, ref_template="#/components/schemas/{name}")
    defs = item_schema["$defs"]["Item"]
    assert defs["properties"]["tags"]["uniqueItems"] is True
    assert defs["properties"]["counts"]["propertyNames"] == {"title": "Slug", "pattern": "^[a-z0-9-]+$"}

    class Color(enum.Enum):
        RED = "red"

    assert msgspec.json.encode({Color.RED: 1}) == b'{"red":1}'
    assert msgspec.json.Encoder(decimal_format=float).encode(Decimal("1.25")) == b"1.25"
    ext = msgspec.msgpack.decode(msgspec.msgpack.encode(msgspec.msgpack.Ext(1, b"payload")))
    assert isinstance(ext, msgspec.msgpack.Ext) and ext.code == 1
    assert msgspec.yaml.decode(msgspec.yaml.encode({"x": 1}), type=dict[str, int]) == {"x": 1}
    assert msgspec.toml.decode(b"x = 1", type=dict[str, int]) == {"x": 1}

    raw = msgspec.Raw(b'{"tags":["a"],"counts":{"ok-1":3}}')
    assert msgspec.convert(raw.copy(), msgspec.Raw) == raw
    assert msgspec.json.decode(raw.copy(), type=Item) == Item(tags={"a"}, counts={"ok-1": 3})

    def raising_dec_hook(tp: type, obj: object) -> object:
        if tp is complex:
            raise msgspec.DecodeError("custom decode failure")
        raise NotImplementedError

    with pytest.raises(msgspec.DecodeError) as exc_info:
        msgspec.json.decode(b'"bad"', type=complex, dec_hook=raising_dec_hook)
    assert type(exc_info.value) is msgspec.DecodeError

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

    assert msgspec.json.decode(b"true", type=Literal[True]) is True


def test_msgspec_convert_utc_and_dataclass_defaults() -> None:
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

    with pytest.raises(msgspec.ValidationError):
        msgspec.convert(SubDataclass(1, 2), BaseDataclass, from_attributes=False)
    assert msgspec.convert(SubDataclass(1, 2), BaseDataclass, from_attributes=True) == BaseDataclass(1)
