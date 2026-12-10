# Complete Types Catalog

## Overview

Advanced Alchemy provides custom SQLAlchemy column types that handle cross-database compatibility, encryption, file storage, and specialized data formats. All types are importable from `advanced_alchemy.types` unless noted otherwise.

```python
from advanced_alchemy.types import (
    DateTimeUTC,
    EncryptedString,
    EncryptedText,
    GUID,
    JsonB,
    BigIntIdentity,
    ORA_JSONB,
    PasswordHash,
    Bool,
    Vector,
    TOTPSecret,
    OneTimeCode,
)
from advanced_alchemy.types.file_object import FileObject, StoredObject
```

---

## DateTimeUTC

Timezone-aware datetime that always stores and returns UTC. On databases that support timezone-aware timestamps (PostgreSQL `TIMESTAMP WITH TIME ZONE`), it uses the native type. On others, it stores as naive UTC and re-attaches `timezone.utc` on load.

```python
from advanced_alchemy.types import DateTimeUTC


class Event(UUIDAuditBase):
    __tablename__ = "event"

    name: Mapped[str] = mapped_column()
    scheduled_at: Mapped[datetime] = mapped_column(DateTimeUTC)
```

- Always pass timezone-aware datetimes when writing; naive datetimes raise `TypeError`
- Reads always return `datetime` with `tzinfo=timezone.utc`, including backends that store naive UTC internally
- On MySQL/MariaDB and Oracle, pass `fsp=0..6` (or `precision=0..6`) explicitly (for example `DateTimeUTC(fsp=6)`): omitting `fsp` emits a 1.13 deprecation warning and defaults to whole seconds in 1.x (scheduled to default to `6` in 2.0)

---

## GUID

Cross-database UUID type. Uses native UUID columns where the dialect supports them, Oracle `RAW(16)`, and binary or hex storage on backends without native UUID support.

```python
from advanced_alchemy.types import GUID


class Token(UUIDAuditBase):
    __tablename__ = "token"

    external_id: Mapped[UUID] = mapped_column(GUID)
```

- Transparent round-trip: you always work with Python `uuid.UUID` objects
- Oracle stores UUIDs as `RAW(16)`; do not document or migrate new Oracle schemas as `CHAR(32)`
- The AA base classes (`UUIDBase`, `UUIDAuditBase`, etc.) already use `GUID` for their `id` column

---

## JsonB

Cross-database JSONB type. Uses native `JSONB` on PostgreSQL/CockroachDB (with indexing support). On Oracle, it routes through `ORA_JSONB`; other databases use standard `JSON`.

```python
from advanced_alchemy.types import JsonB


class Config(UUIDAuditBase):
    __tablename__ = "config"

    settings: Mapped[dict] = mapped_column(JsonB, default=dict)
    tags: Mapped[list] = mapped_column(JsonB, default=list)
```

- On PostgreSQL/CockroachDB, supports native JSONB indexing for fast key/value lookups.
- On Oracle with SQLAlchemy 2.1+ and Oracle 21c+, stores as native `oracle.JSON`; otherwise uses BLOB binary JSON with an `IS JSON` check constraint.
- On SQLite/MySQL, stores as standard `JSON`.

---

## ORA_JSONB

Oracle-compatible JSONB type. Uses native `sqlalchemy.dialects.oracle.JSON` on SQLAlchemy 2.1+ when the Oracle server is 21c or newer. Falls back to BLOB binary JSON with an `IS JSON` check constraint when native Oracle JSON is unavailable.

```python
from advanced_alchemy.types import ORA_JSONB


class OracleModel(UUIDAuditBase):
    __tablename__ = "oracle_model"

    metadata_: Mapped[dict] = mapped_column(ORA_JSONB, default=dict)
```

- Use when targeting Oracle as a primary or secondary database.
- Pass `ORA_JSONB(use_blob=True)` when mapping an existing BLOB column on Oracle 21c+ / SQLAlchemy 2.1+.
- Keep the fallback path in mind for SQLAlchemy 2.0.x, Oracle 19c, offline DDL, or first-connect flows without server version information.

---

## BigIntIdentity

Auto-incrementing `BigInteger` primary key type. Used internally by `BigIntBase` and `BigIntAuditBase` for their `id` columns.

```python
from advanced_alchemy.types import BigIntIdentity


class LegacyRecord(UUIDAuditBase):
    __tablename__ = "legacy_record"

    legacy_id: Mapped[int] = mapped_column(BigIntIdentity, unique=True)
```

- Produces `BIGSERIAL` on PostgreSQL, `BIGINT AUTO_INCREMENT` on MySQL, `INTEGER` on SQLite
- Typically not used directly — prefer `BigIntBase` / `BigIntAuditBase` for integer-PK models

---

## EncryptedString / EncryptedText

Transparent encryption at rest for sensitive data. Values are encrypted before writing and decrypted on read. `EncryptedString` is for short values (API keys, tokens). `EncryptedText` is for longer payloads (notes, documents).

Configure a stable key via `key=`, `key_env=`, `SQLAlchemy*Config(encryption_key=...)`, `set_default_encryption_key()`, or `ADVANCED_ALCHEMY_ENCRYPTION_KEY` (`DEFAULT_ENCRYPTION_KEY_ENV`). Empty or missing explicit keys, default keys, environment variables, or `key_env` targets raise `ImproperConfigurationError` instead of falling back to a process-random key. `repr()` omits `key` (displaying `key_env` when customized) so secrets never appear in logs or Alembic migrations.

```python
from advanced_alchemy.types import EncryptedString, EncryptedText
from advanced_alchemy.types.encrypted_string import FernetBackend, PGCryptoBackend
```

### Backends

| Backend | Import | Notes |
| --- | --- | --- |
| `FernetBackend` | `advanced_alchemy.types.encrypted_string` | Fernet symmetric encryption (recommended default) |
| `PGCryptoBackend` | `advanced_alchemy.types.encrypted_string` | PostgreSQL pgcrypto extension (server-side) |

### Usage

Generate a key: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`

```python
from advanced_alchemy.base import UUIDAuditBase
from advanced_alchemy.types import EncryptedString, EncryptedText
from advanced_alchemy.types.encrypted_string import FernetBackend
from sqlalchemy.orm import Mapped, mapped_column

ENCRYPTION_KEY = "your-fernet-key-here"


class UserSecret(UUIDAuditBase):
    """Model storing encrypted API key and private notes."""

    __tablename__ = "user_secret"

    api_key: Mapped[str] = mapped_column(
        EncryptedString(key=ENCRYPTION_KEY, backend=FernetBackend),
    )
    notes: Mapped[str | None] = mapped_column(
        EncryptedText(key=ENCRYPTION_KEY, backend=FernetBackend),
        default=None,
    )
```

### PGCrypto Backend (PostgreSQL Only)

```python
from advanced_alchemy.base import UUIDAuditBase
from advanced_alchemy.types import EncryptedString
from advanced_alchemy.types.encrypted_string import PGCryptoBackend
from sqlalchemy.orm import Mapped, mapped_column


class SecureRecord(UUIDAuditBase):
    """Secure record using server-side PGCrypto encryption."""

    __tablename__ = "secure_record"

    secret: Mapped[str] = mapped_column(
        EncryptedString(key="your-encryption-key", backend=PGCryptoBackend),
    )
```

- `PGCryptoBackend` requires the PostgreSQL `pgcrypto` extension, performs encryption server-side, and resolves passphrases per execution and dialect without leaking keys into SQL or statement cache keys.
- Encrypted columns cannot be used in WHERE clauses or indexes (the ciphertext changes each write).
- Store the encryption key in environment variables or a secrets manager, never in code.
- Resolution order: explicit `key=` (string, bytes, or callable) → `key_env=` → engine-scoped `SQLAlchemy*Config(encryption_key=...)` (stored per dialect via `WeakKeyDictionary`, including routing engines) → `set_default_encryption_key()` (read with `get_default_encryption_key()`) → `ADVANCED_ALCHEMY_ENCRYPTION_KEY` (`DEFAULT_ENCRYPTION_KEY_ENV`).
- `EncryptedString.mount_vault()` is guarded by a lock and skips re-mounting when the resolved key is unchanged.

---

## PasswordHash

Automatic password hashing on write with verification support. The column stores a hashed value; plain-text is never persisted.

```python
from advanced_alchemy.types import PasswordHash
from advanced_alchemy.types.password_hash.argon2 import Argon2Hasher
from advanced_alchemy.types.password_hash.bcrypt import BcryptHasher
from advanced_alchemy.types.password_hash.passlib import PasslibHasher
from advanced_alchemy.types.password_hash.pwdlib import PwdlibHasher
```

### Backends

| Backend | Library | Import path | Notes |
| --- | --- | --- | --- |
| `Argon2Hasher` | `argon2-cffi` | `advanced_alchemy.types.password_hash.argon2` | Recommended — memory-hard, resistant to GPU attacks |
| `BcryptHasher` | `bcrypt` (`[bcrypt]` extra) | `advanced_alchemy.types.password_hash.bcrypt` | Standard bcrypt hashing (`rounds=12`, `prefix=b"2b"`) |
| `PwdlibHasher` | `pwdlib` | `advanced_alchemy.types.password_hash.pwdlib` | Modern wrapper supporting argon2 / bcrypt |
| `PasslibHasher` | `passlib` | `advanced_alchemy.types.password_hash.passlib` | Legacy support, many algorithms |

Each backend lives in its own submodule and pulls in its hashing dependency only when imported — install the matching extra (e.g., `pip install argon2-cffi`).

### Usage

```python
from advanced_alchemy.base import UUIDAuditBase
from advanced_alchemy.types import PasswordHash
from advanced_alchemy.types.password_hash.argon2 import Argon2Hasher
from sqlalchemy.orm import Mapped, mapped_column


class Account(UUIDAuditBase):
    """Account model with hashed password."""

    __tablename__ = "account"

    email: Mapped[str] = mapped_column(unique=True)
    password: Mapped[str] = mapped_column(
        PasswordHash(backend=Argon2Hasher()),
    )
```

### Verification

```python
account = Account(email="user@example.com", password="my-secret-password")

is_valid = account.password.verify("my-secret-password")

is_valid, new_hash = account.password.verify_and_update("my-secret-password")
if is_valid and new_hash is not None:
    account.password = new_hash
```

`PasswordHash.process_bind_param()` passes existing `HashedPassword` instances and upgraded hashes from `verify_and_update()` through without double-hashing them.

---

## FileObject / StoredObject

Cloud and local file storage integrated into SQLAlchemy columns. Files are stored in a configured backend (S3, GCS, Azure, local filesystem) and referenced by a JSON metadata object in the database.

```python
from advanced_alchemy.types.file_object import FileObject, StoredObject
```

### Column Definition

```python
from advanced_alchemy.base import UUIDAuditBase
from advanced_alchemy.types.file_object import FileObject, StoredObject
from sqlalchemy.orm import Mapped, mapped_column


class Document(UUIDAuditBase):
    """Document model with stored file attachment."""

    __tablename__ = "document"

    title: Mapped[str] = mapped_column()
    file: Mapped[FileObject | None] = mapped_column(StoredObject, default=None)
```

### Backend Configuration

Register storage backends at application startup. `ObstoreBackend` is the preferred backend when `advanced-alchemy[obstore]` is installed; use `FSSpecBackend` for protocols that need fsspec.

```python
from advanced_alchemy.types.file_object import storages
from advanced_alchemy.types.file_object.backends.obstore import ObstoreBackend
from obstore.store import LocalStore, S3Store

local_storage = ObstoreBackend(
    key="local",
    fs=LocalStore(prefix="/var/data/uploads"),
)
s3_storage = ObstoreBackend(
    key="documents",
    fs=S3Store(bucket="my-bucket", region="us-east-1"),
)
```

### Registering Backends

```python
from advanced_alchemy.types.file_object import storages

storages.register_backend(s3_storage)
storages.register_backend(local_storage)
```

### Storing Files

```python
file_obj = FileObject(
    filename="report.pdf",
    content_type="application/pdf",
    backend="documents",
    content=file_bytes,
)

document = Document(title="Q4 Report", file=file_obj)
await service.create(document)
```

### Reading Files

```python
document = await service.get(doc_id)
if document.file:
    content = await document.file.get_content_async()
    filename = document.file.filename
    content_type = document.file.content_type
```

`StoredObject.__repr__()`, `StoredObject.storage_key`, and `FileObject` `repr()`, equality, hashing, and `to_dict()` read the backend key the object was created with without a registry lookup, so Alembic autogenerate and printing work when no backend is registered.

---

## Bool (dialect-aware boolean)

`Bool` (renamed from `_OracleAwareBoolean`, alias kept; `repr(Bool())` returns `"Bool()"`) resolves to each dialect's stock boolean type, including Oracle 23c's real `BOOLEAN` when SQLAlchemy exposes `oracle.BOOLEAN`. Older Oracle versions and SQLAlchemy 2.0.x fall back to stock SQLAlchemy `Boolean`. Use it when a model must run on Oracle as well as PostgreSQL/SQLite/MySQL.

```python
from advanced_alchemy.base import UUIDBase
from advanced_alchemy.types import Bool
from sqlalchemy.orm import Mapped, mapped_column


class User(UUIDBase):
    """User model using dialect-aware Bool column."""

    __tablename__ = "user_account"

    is_active: Mapped[bool] = mapped_column(Bool, default=True)
```

## Vector (dialect-aware similarity search)

`Vector(dim=None, *, storage_format="FLOAT32")` resolves per dialect — Oracle 23ai `VECTOR`, PostgreSQL/CockroachDB `pgvector` (when installed), DuckDB native `FLOAT[dim]` fixed-size arrays (or `FLOAT[]` when `dim=None`), and a JSON-array fallback everywhere else. Passing `dim <= 0` or a `bool` raises `ValueError`. Importing `Vector` never requires `pgvector` or `oracledb`; the backend is chosen in `load_dialect_impl`.

```python
from advanced_alchemy.base import UUIDBase
from advanced_alchemy.types import Vector
from sqlalchemy.orm import Mapped, mapped_column


class Document(UUIDBase):
    """Document model with embedding vector."""

    __tablename__ = "document"

    embedding: Mapped[list[float]] = mapped_column(Vector(dim=1536))
```

Similarity search uses the dialect-aware distance operators on the column's `.comparator` — `cosine_distance`, `l2_distance`, `l1_distance`, and `max_inner_product`. On DuckDB, `cosine_distance` maps to `array_cosine_distance` / `list_cosine_distance`, `l2_distance` to `array_distance` / `list_distance`, and `max_inner_product` to `array_negative_inner_product` / `list_negative_inner_product`; `l1_distance` raises `NotImplementedError`. Existing DuckDB `JSON` columns still read back as `list[float]`, while distance comparators require migrating to `FLOAT[dim]` / `FLOAT[]`. The JSON fallback raises because it has no distance operator.

```python
from sqlalchemy import select

stmt = select(Document).order_by(Document.embedding.cosine_distance(query_vector)).limit(10)
```

## TOTP and One-Time Codes

Added in 1.11 for authentication flows. `TOTPSecret` is an `EncryptedString` subtype that stores a TOTP shared secret encrypted at rest; it requires `pyotp`, accepts `key=` or `key_env=`, omits `key` from `repr()`, and requires a configured key (explicit, `SQLAlchemy*Config(encryption_key=...)`, `set_default_encryption_key()`, or `ADVANCED_ALCHEMY_ENCRYPTION_KEY`). Pair it with `TOTPProvider` / `generate_totp_secret` to issue and verify codes. `OneTimeCode` is the SQLAlchemy column type for single-use codes (email/SMS verification); it requires an explicit password-hashing backend and loaded values expose the `HashedOneTimeCode` verification wrapper.

```python
from typing import Any

from advanced_alchemy.base import UUIDBase
from advanced_alchemy.types import (
    OneTimeCode,
    TOTPSecret,
    generate_one_time_code,
    generate_totp_secret,
)
from advanced_alchemy.types.password_hash.argon2 import Argon2Hasher
from sqlalchemy.orm import Mapped, mapped_column


class Account(UUIDBase):
    """Account model with TOTP and one-time verification codes."""

    __tablename__ = "account"

    totp_secret: Mapped[str | None] = mapped_column(TOTPSecret(key=ENCRYPTION_KEY), default=None)
    email_code: Mapped[Any | None] = mapped_column(
        OneTimeCode(backend=Argon2Hasher(), ttl_seconds=600, max_attempts=3),
        default=None,
    )
```

## Type Compatibility Matrix

| Type | PostgreSQL | SQLite | MySQL | Oracle |
| --- | --- | --- | --- | --- |
| `DateTimeUTC` | `TIMESTAMP WITH TIME ZONE` | `DATETIME` | `DATETIME` | `TIMESTAMP WITH TIME ZONE` |
| `GUID` | `UUID` (native) | `CHAR(32)` / `BINARY(16)` | `CHAR(32)` / `BINARY(16)` | `RAW(16)` |
| `JsonB` | `JSONB` (native) | `JSON` | `JSON` | `oracle.JSON` on SQLAlchemy 2.1+ / Oracle 21c+; BLOB + check constraint fallback |
| `ORA_JSONB` | `JSONB` | `JSON` | `JSON` | `oracle.JSON` on SQLAlchemy 2.1+ / Oracle 21c+; BLOB + check constraint fallback |
| `BigIntIdentity` | `BIGSERIAL` | `INTEGER` | `BIGINT AUTO_INCREMENT` | `NUMBER(19)` |
| `EncryptedString` | `VARCHAR` | `VARCHAR` | `VARCHAR` | `VARCHAR2` |
| `EncryptedText` | `TEXT` | `TEXT` | `TEXT` | `CLOB` |
| `PasswordHash` | `VARCHAR` | `VARCHAR` | `VARCHAR` | `VARCHAR2` |
| `StoredObject` | `JSONB` | `JSON` | `JSON` | `JSON` |
| `Bool` | `BOOLEAN` | `BOOLEAN` | `BOOL` | `BOOLEAN` on SQLAlchemy 2.1+ / Oracle 23c+; stock SQLAlchemy `Boolean` fallback |
| `Vector` | `pgvector` / JSON | `JSON` | `JSON` | `VECTOR` |

On DuckDB, `Vector(dim=N)` compiles to `FLOAT[N]` and `Vector(dim=None)` compiles to `FLOAT[]`.
