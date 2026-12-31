# Declarative Base Classes and Mixins

- [Base Class Selection](#base-class-selection)
- [PK Base Behavior Notes](#pk-base-behavior-notes)
- [Mixins](#mixins)
- [Table Naming and Constraints](#table-naming-and-constraints)
- [Metadata Registry and Multi-Database](#metadata-registry-and-multi-database)
- [Custom Abstract Bases](#custom-abstract-bases)
- [Custom Type Annotation Registry](#custom-type-annotation-registry)

## Base Class Selection

All bases live in `advanced_alchemy.base` and register with `orm_registry`. Audit bases add `created_at` and `updated_at` (`DateTimeUTC`).

| Base Class | PK Type | Audit Fields | Use Case |
| --- | --- | --- | --- |
| `DefaultBase` | None | None | Custom or composite PKs with AA table naming |
| `SQLQuery` | None | None | Read-only mapped SQL query projections |
| `UUIDBase` / `UUIDAuditBase` | UUID v4 | No / Yes | Default lookup or general-purpose models |
| `UUIDv6Base` / `UUIDv6AuditBase` | UUID v6 | No / Yes | Time-sortable append tables |
| `UUIDv7Base` / `UUIDv7AuditBase` | UUID v7 | No / Yes | Preferred time-ordered UUID PKs |
| `BigIntBase` / `BigIntAuditBase` | `BigInteger` | No / Yes | High-volume or legacy integer PKs |
| `IdentityBase` / `IdentityAuditBase` | `BigIntIdentity` | No / Yes | DB-native `IDENTITY` PKs |
| `NanoIDBase` / `NanoIDAuditBase` | NanoID `String` | No / Yes | Short URL-friendly string PKs |

## PK Base Behavior Notes

- **`UUIDv6*` / `UUIDv7*`**: Encode timestamps in high bits when `uuid-utils` (`advanced-alchemy[uuid]`) is installed or on Python 3.14+; earlier Python without `uuid-utils` logs a warning and falls back to UUID v4.
- **`NanoID*`**: Requires `fastnanoid` (`advanced-alchemy[nanoid]`); without it, logs a warning and falls back to UUID v4.
- **`BigInt*`**: Maps to `BIGSERIAL` (PostgreSQL), `BIGINT AUTO_INCREMENT` (MySQL), `INTEGER` (SQLite). On Spanner (`1.13+`), `BigIntBase` sequence defaults and `IdentityBase` identity DDL/DML are supported with `sqlalchemy-spanner>=1.11.0`.
- **`DefaultBase`**: Inherit directly when defining your own primary key:

```python
from advanced_alchemy.base import DefaultBase
from sqlalchemy.orm import Mapped, mapped_column


class CustomModel(DefaultBase):
    __tablename__ = "custom_model"

    my_pk: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column()
```

## Mixins

Import from `advanced_alchemy.mixins` (`AuditColumns`, `AuditColumnsIndexed`, `SlugKey`, `UniqueMixin`, `SentinelMixin`, and PK mixins `UUIDPrimaryKey`, `UUIDv6PrimaryKey`, `UUIDv7PrimaryKey`, `BigIntPrimaryKey`, `IdentityPrimaryKey`, `NanoIDPrimaryKey`).

### `AuditColumns` and `AuditColumnsIndexed` (`1.13+`)

- `AuditColumns` adds `created_at` and `updated_at` without a PK.
- `AuditColumnsIndexed` (`1.13+` prerelease; also exported from `advanced_alchemy.extensions.litestar.mixins`) subclasses `AuditColumns` with `index=True` on both timestamps.
- `SentinelKwargs` in `advanced_alchemy.mixins.sentinel` is deprecated in `1.13+` (removed in 2.0).

```python
# pragma: prerelease-example
from advanced_alchemy.base import UUIDBase
from advanced_alchemy.mixins import AuditColumnsIndexed
from sqlalchemy.orm import Mapped, mapped_column


class AuditEvent(UUIDBase, AuditColumnsIndexed):
    __tablename__ = "audit_event"

    action: Mapped[str] = mapped_column()
```

### `SlugKey`

Adds a unique, indexed `slug: Mapped[str]`. The mixin does not compute slugs automatically; pair with `SQLAlchemyAsyncSlugRepository.get_available_slug()` (or sync equivalent).

### `UniqueMixin`

Provides session-scoped select-or-create deduplication via `await Model.as_unique_async(session, ...)` and `Model.as_unique_sync(session, ...)`. Independent of repository `get_or_upsert()`.

```python
from advanced_alchemy.base import UUIDAuditBase
from advanced_alchemy.mixins import UniqueMixin
from sqlalchemy.orm import Mapped, mapped_column


class Tag(UUIDAuditBase, UniqueMixin):
    __tablename__ = "tag"

    name: Mapped[str] = mapped_column(unique=True)

    @classmethod
    def unique_hash(cls, name: str) -> str:
        return name

    @classmethod
    def unique_filter(cls, name: str):
        return cls.name == name
```

## Table Naming and Constraints

Omitting `__tablename__` converts CamelCase class names to snake_case (`UserAccount` -> `user_account`, `HTTPRequest` -> `http_request`). Setting `__tablename__` explicitly is safer when refactoring class names.

```python
from advanced_alchemy.base import UUIDAuditBase
from sqlalchemy import UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class User(UUIDAuditBase):
    __tablename__ = "user_account"
    __table_args__ = (
        UniqueConstraint("email", "tenant_id", name="uq_user_email_tenant"),
        {"comment": "Multi-tenant user accounts"},
    )

    email: Mapped[str] = mapped_column()
    tenant_id: Mapped[str] = mapped_column()
```

## Metadata Registry and Multi-Database

- `orm_registry.metadata` holds default-bind models.
- `metadata_registry.get(bind_key)` returns separate `MetaData` per `__bind_key__`.
- Models without `__bind_key__` bind to the default database. Match each `__bind_key__` to a `SQLAlchemy*Config(bind_key=...)` and configure distinct `Alembic*Config(script_location=...)` paths when binds need independent migration histories.

```python
from advanced_alchemy.base import UUIDAuditBase
from advanced_alchemy.types import JsonB
from sqlalchemy.orm import Mapped, mapped_column


class AnalyticsEvent(UUIDAuditBase):
    __tablename__ = "analytics_event"
    __bind_key__ = "analytics"

    event_type: Mapped[str] = mapped_column()
    payload: Mapped[dict] = mapped_column(JsonB, default=dict)
```

## Custom Abstract Bases

Set `__abstract__ = True` and place the PK base first so mixins apply left-to-right without creating a table for the base:

```python
from advanced_alchemy.base import UUIDv7Base
from advanced_alchemy.mixins import AuditColumns, SlugKey
from sqlalchemy.orm import Mapped, mapped_column


class ContentBase(UUIDv7Base, AuditColumns, SlugKey):
    __abstract__ = True


class BlogPost(ContentBase):
    __tablename__ = "blog_post"

    title: Mapped[str] = mapped_column()
    body: Mapped[str] = mapped_column()
```

## Custom Type Annotation Registry

`create_registry()` maps `UUID -> GUID`, `datetime.datetime -> DateTimeUTC`, `datetime.date -> Date`, `dict` / `dict[str, Any]` / `dict[str, str] -> JsonB`, `FileObject -> StoredObject`, `FileObjectList -> StoredObject` (plus optional Pydantic URL/EmailStr/IP/Json types).

SQLAlchemy resolves `type_annotation_map` by exact type, so concrete `msgspec.Struct` or `@dataclass` types are not matched automatically. Pass `mapped_column(JsonB)` or register them via `create_registry(custom_annotation_map=...)`:

```python
import msgspec
from advanced_alchemy.base import UUIDAuditBase, create_registry
from advanced_alchemy.types import JsonB
from sqlalchemy.orm import Mapped, mapped_column


class MetadataPayload(msgspec.Struct):
    version: int
    tags: list[str]


custom_registry = create_registry(custom_annotation_map={MetadataPayload: JsonB})


class CustomAuditBase(UUIDAuditBase):
    __abstract__ = True
    registry = custom_registry


class Document(CustomAuditBase):
    __tablename__ = "document"

    payload: Mapped[MetadataPayload] = mapped_column()
```
