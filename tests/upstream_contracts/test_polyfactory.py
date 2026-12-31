"""Upstream contract verification for polyfactory."""

import ast
import asyncio
import importlib.util
import inspect
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, NotRequired, Required, TypedDict, cast

import attrs
import msgspec
import polyfactory
import polyfactory.factories
import pydantic
import pytest
from advanced_alchemy.base import UUIDBase
from litestar import Litestar, post
from litestar.params import JSONBody
from litestar.testing import TestClient
from polyfactory import (
    AsyncPersistenceProtocol,
    BaseFactory,
    ConfigurationException,
    Ignore,
    PostGenerated,
    Require,
    SyncPersistenceProtocol,
    Use,
)
from polyfactory.decorators import post_generated
from polyfactory.exceptions import MissingBuildKwargException, ParameterException
from polyfactory.factories.attrs_factory import AttrsFactory
from polyfactory.factories.beanie_odm_factory import BeanieDocumentFactory
from polyfactory.factories.dataclass_factory import DataclassFactory
from polyfactory.factories.msgspec_factory import MsgspecFactory
from polyfactory.factories.pydantic_factory import ModelFactory
from polyfactory.factories.sqlalchemy_factory import SQLAlchemyFactory, SQLAlchemyPersistenceMethod
from polyfactory.factories.typed_dict_factory import TypedDictFactory
from polyfactory.pytest_plugin import register_fixture
from sqlalchemy import Computed, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, MappedAsDataclass, mapped_column
from typing_extensions import ReadOnly


def test_public_exports_and_defaults() -> None:
    """Verify export boundaries, BaseFactory defaults, and optional odmantic factory class name.

    Uses ast.parse solely for polyfactory.factories.odmantic_odm_factory because the optional
    odmantic dependency is not installed in the validation environment.
    """
    assert hasattr(BaseFactory, "__forward_references__")
    assert hasattr(BaseFactory, "__base_factory_overrides__")
    assert hasattr(ModelFactory, "__forward_ref_resolution_type_mapping__")
    assert polyfactory.factories.__all__ == ("BaseFactory", "DataclassFactory", "TypedDictFactory")
    assert not hasattr(polyfactory.factories, "ModelFactory")
    assert not hasattr(polyfactory.factories, "MsgspecFactory")
    assert not hasattr(polyfactory.factories, "SQLAlchemyFactory")
    assert not hasattr(polyfactory, "register_fixture")
    assert not hasattr(polyfactory, "post_generated")
    assert not hasattr(BaseFactory, "build_async")
    assert BaseFactory.__allow_none_optionals__ is True
    assert BaseFactory.__check_model__ is True
    assert BaseFactory.__use_defaults__ is False
    assert BaseFactory.__set_as_default_factory_for_type__ is False
    assert BaseFactory.__randomize_collection_length__ is False
    assert BaseFactory.__min_collection_length__ == 0
    assert BaseFactory.__max_collection_length__ == 5

    odmantic_spec = importlib.util.find_spec("polyfactory.factories.odmantic_odm_factory")
    assert odmantic_spec is not None and odmantic_spec.origin is not None
    class_names = {
        node.name
        for node in ast.walk(ast.parse(Path(odmantic_spec.origin).read_text(encoding="utf-8")))
        if isinstance(node, ast.ClassDef)
    }
    assert "OdmanticModelFactory" in class_names


@pytest.mark.parametrize(
    ("factory_cls", "base_cls"),
    [
        (ModelFactory, BaseFactory),
        (DataclassFactory, BaseFactory),
        (MsgspecFactory, BaseFactory),
        (AttrsFactory, BaseFactory),
        (TypedDictFactory, BaseFactory),
        (SQLAlchemyFactory, BaseFactory),
        (BeanieDocumentFactory, ModelFactory),
    ],
)
def test_factory_base_subclasses(factory_cls: type[Any], base_cls: type[Any]) -> None:
    """Verify inheritance hierarchy for importable factory base classes."""
    assert issubclass(factory_cls, base_cls)


def test_fields_determinism_and_nested_defaults() -> None:
    """Verify Use, Ignore, Require, PostGenerated, @post_generated, bounds, and default nested factories."""
    assert list(inspect.signature(PostGenerated).parameters)[:2] == ["fn", "args"]

    class CustomToken(str):
        pass

    BaseFactory.add_provider(CustomToken, lambda: CustomToken("tok_fixed"))

    @dataclass
    class Order:
        order_id: int
        total_cents: int
        status: str
        tenant_id: str
        token: CustomToken
        reference: str
        summary: str
        internal_note: str = field(default="default-note")

    def build_reference(name: str, values: dict[str, object], prefix: str) -> str:
        return f"{prefix}-{values['order_id']}"

    class OrderFactory(DataclassFactory[Order]):
        __random_seed__ = 42
        status = "pending"
        total_cents = Use(lambda: 500)
        tenant_id = Require()
        internal_note = Ignore()
        reference = PostGenerated(build_reference, "ord")

        @post_generated
        @classmethod
        def summary(cls, order_id: int, status: str) -> str:
            return f"{status}:{order_id}"

    assert vars(OrderFactory)["__model__"] is Order
    with pytest.raises(MissingBuildKwargException, match="Require kwarg tenant_id is missing"):
        OrderFactory.build()

    OrderFactory.seed_random(42)
    built = OrderFactory.build(tenant_id="acme")
    OrderFactory.seed_random(42)
    assert built == OrderFactory.build(tenant_id="acme")
    assert (built.status, built.total_cents, built.tenant_id) == ("pending", 500, "acme")
    assert built.token == CustomToken("tok_fixed")
    assert built.internal_note == "default-note"
    assert built.reference == f"ord-{built.order_id}"
    assert built.summary == f"pending:{built.order_id}"
    assert len(OrderFactory.batch(2, tenant_id="acme")) == 2
    assert len(list(OrderFactory.coverage(tenant_id="acme"))) >= 1

    with pytest.raises(TypeError, match="post_generated decorator can only be used on classmethods"):
        post_generated(build_reference)

    @dataclass
    class Box:
        items: list[str]

    class DefaultBoxFactory(DataclassFactory[Box]):
        __min_collection_length__ = 3

    class RandBoxFactory(DataclassFactory[Box]):
        __randomize_collection_length__ = True
        __min_collection_length__ = 3
        __max_collection_length__ = 3

    assert len(DefaultBoxFactory.build().items) == 1
    assert len(RandBoxFactory.build().items) == 3
    with pytest.raises(ConfigurationException, match="Minimum collection length"):
        DataclassFactory.create_factory(Box, __min_collection_length__=6, __max_collection_length__=2)

    @dataclass
    class NestedCustomer:
        label: str

    class NestedCustomerFactory(DataclassFactory[NestedCustomer]):
        __set_as_default_factory_for_type__ = True
        label = "pinned-customer"

    @dataclass
    class NestedEnvelope:
        customer: NestedCustomer

    class NestedEnvelopeFactory(DataclassFactory[NestedEnvelope]):
        pass

    assert NestedCustomerFactory.__set_as_default_factory_for_type__ is True
    assert NestedEnvelopeFactory.build().customer.label == "pinned-customer"


def test_persistence_protocols() -> None:
    """Verify sync and async persistence protocol methods."""

    @dataclass
    class Item:
        sku: str

    sync_store: list[Item] = []
    async_store: list[Item] = []

    class ItemSyncPersistence(SyncPersistenceProtocol[Item]):
        def save(self, data: Item) -> Item:
            sync_store.append(data)
            return data

        def save_many(self, data: list[Item]) -> list[Item]:
            sync_store.extend(data)
            return data

    class ItemAsyncPersistence(AsyncPersistenceProtocol[Item]):
        async def save(self, data: Item) -> Item:
            async_store.append(data)
            return data

        async def save_many(self, data: list[Item]) -> list[Item]:
            async_store.extend(data)
            return data

    class PersistedItemFactory(DataclassFactory[Item]):
        __sync_persistence__ = ItemSyncPersistence
        __async_persistence__ = ItemAsyncPersistence

    PersistedItemFactory.create_sync()
    PersistedItemFactory.create_batch_sync(2)
    assert len(sync_store) == 3

    asyncio.run(PersistedItemFactory.create_async())
    asyncio.run(PersistedItemFactory.create_batch_async(2))
    assert len(async_store) == 3


def test_pydantic_msgspec_attrs_and_typeddict() -> None:
    """Verify ModelFactory __by_name__ (alias and validation_alias), MsgspecFactory, AttrsFactory, and TypedDict."""

    class PayloadModel(pydantic.BaseModel):
        item_name: str = pydantic.Field(validation_alias="itemName", examples=["widget"])
        item_code: str = pydantic.Field(alias="itemCode")
        count: int

    class PayloadFactory(ModelFactory[PayloadModel]):
        __by_name__ = True
        __use_examples__ = True

    model_instance = PayloadFactory.build(item_code="ABC")
    assert model_instance.item_name == "widget"
    assert model_instance.item_code == "ABC"
    constructed = PayloadFactory.build(factory_use_construct=True, count="not-an-int")
    assert cast("object", constructed.count) == "not-an-int"

    class EventStruct(msgspec.Struct):
        name: Annotated[str, msgspec.Meta(min_length=4, max_length=8)]
        score: Annotated[int, msgspec.Meta(ge=10, le=20)]
        ext: msgspec.msgpack.Ext
        optional_tag: str | msgspec.UnsetType = msgspec.UNSET

    class EventFactory(MsgspecFactory[EventStruct]):
        pass

    event_instance = EventFactory.build()
    assert 4 <= len(event_instance.name) <= 8
    assert 10 <= event_instance.score <= 20
    assert isinstance(event_instance.ext, msgspec.msgpack.Ext)

    class RetailLine(msgspec.Struct, tag="retail"):
        sku: str

    class WholesaleLine(msgspec.Struct, tag="wholesale"):
        bulk_sku: str

    class CreateOrderPayload(msgspec.Struct):
        line: RetailLine | WholesaleLine

    class CreateOrderPayloadFactory(MsgspecFactory[CreateOrderPayload]):
        pass

    variants = list(CreateOrderPayloadFactory.coverage())
    assert {type(v.line) for v in variants} == {RetailLine, WholesaleLine}

    @post("/orders")
    async def create_order_handler(data: JSONBody[CreateOrderPayload]) -> dict[str, str]:
        return {"variant": type(data.line).__name__}

    with TestClient(Litestar([create_order_handler])) as client:
        for payload in variants:
            response = client.post("/orders", json=msgspec.to_builtins(payload))
            assert response.status_code == 201
            assert response.json()["variant"] == type(payload.line).__name__

    @attrs.define
    class ItemAttrs:
        sku: str
        qty: int

    class ItemAttrsFactory(AttrsFactory[ItemAttrs]):
        pass

    assert isinstance(ItemAttrsFactory.build(), ItemAttrs)

    class ConfigDict(TypedDict):
        host: Required[str]
        port: NotRequired[int]
        region: ReadOnly[str]

    class ConfigDictFactory(TypedDictFactory[ConfigDict]):
        pass

    td_instance = ConfigDictFactory.build()
    assert "host" in td_instance and "region" in td_instance

    with pytest.raises(ConfigurationException, match="MsgspecFactory"):
        ModelFactory.create_factory(cast("Any", EventStruct))


def test_sqlalchemy_and_pytest_plugin() -> None:
    """Verify SQLAlchemyFactory flags, persistence enum, MappedAsDataclass, and register_fixture."""
    assert hasattr(SQLAlchemyPersistenceMethod, "FLUSH")
    assert hasattr(SQLAlchemyPersistenceMethod, "COMMIT")
    assert SQLAlchemyFactory.__set_primary_key__ is True
    assert SQLAlchemyFactory.__set_foreign_keys__ is True
    assert SQLAlchemyFactory.__set_relationships__ is True
    assert SQLAlchemyFactory.__set_association_proxy__ is True
    assert SQLAlchemyFactory.__persistence_method__ == SQLAlchemyPersistenceMethod.COMMIT

    class Base(MappedAsDataclass, DeclarativeBase):
        pass

    class InvoiceModel(Base):
        __tablename__ = "invoices_contract_test"

        id: Mapped[int] = mapped_column(Integer, primary_key=True, init=False)
        code: Mapped[str] = mapped_column(String(32))
        computed_tag: Mapped[str] = mapped_column(String(64), Computed("code || '-tag'"), init=False)

    class InvoiceModelFactory(SQLAlchemyFactory[InvoiceModel]):
        pass

    assert isinstance(InvoiceModelFactory.build().code, str)

    class LedgerEntryModel(UUIDBase):
        __tablename__ = "ledger_entries_contract_test"

        description: Mapped[str] = mapped_column(String(48))

    class LedgerEntryModelFactory(SQLAlchemyFactory[LedgerEntryModel]):
        __set_primary_key__ = False
        __set_relationships__ = False
        __set_association_proxy__ = False

    assert len(LedgerEntryModelFactory.build().description) <= 48
    assert list(inspect.signature(register_fixture).parameters) == ["factory", "scope", "autouse", "name"]
    assert register_fixture(InvoiceModelFactory, name="custom_invoice_factory") is InvoiceModelFactory
    assert "custom_invoice_factory" in globals()

    with pytest.raises(ParameterException, match="is not a BaseFactory subclass"):
        register_fixture(cast("Any", InvoiceModel))
