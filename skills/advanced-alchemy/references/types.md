# Column Types Catalog

- [Core Cross-Dialect Types](#core-cross-dialect-types)
- [Encryption (`EncryptedString` / `EncryptedText`)](#encryption-encryptedstring--encryptedtext)
- [Password Hashing (`PasswordHash`)](#password-hashing-passwordhash)
- [Dialect Boolean and Vector Types](#dialect-boolean-and-vector-types)
- [MFA Types (`TOTPSecret` / `OneTimeCode`)](#mfa-types-totpsecret--onetimecode)
- [Storage Columns](#storage-columns)
- [Type Compatibility Matrix](#type-compatibility-matrix)

All types below are exported from `advanced_alchemy.types` unless a submodule is noted.

## Core Cross-Dialect Types

- **`DateTimeUTC(fsp=None, precision=None, timezone=True)`**: Stores UTC and always returns timezone-aware `datetime` (`tzinfo=timezone.utc`). Naive writes raise `TypeError`. On MySQL/MariaDB and Oracle, pass `fsp=0..6` (or `precision=0..6`) explicitly: `1.13+` validates `0 <= fsp <= 6` (non-bool `int`), emits a `DeprecationWarning` when omitted (whole seconds in 1.x; `6` becomes default in 2.0), and renders reconstructable `repr()`.
- **`GUID(binary=True)`**: Maps to native `UUID` where supported. On Oracle, default `GUID(binary=True)` uses `RAW(16)`; in `1.13+`, `GUID(binary=False)` uses `CHAR(32)` instead of `RAW(16)` (migrate stored values and referencing keys together if switching). `repr()` is reconstructable for Alembic autogenerate.
- **`JsonB`**: Native `JSONB` on PostgreSQL/CockroachDB, `ORA_JSONB` on Oracle, `JSON` elsewhere.
- **`ORA_JSONB(use_blob=False)`**: Native `oracle.JSON` on SQLAlchemy 2.1+ / Oracle 21c+; BLOB + `IS JSON` check constraint fallback otherwise. Pass `use_blob=True` for existing BLOB columns.
- **`BigIntIdentity`**: `BIGSERIAL` (PostgreSQL), `BIGINT AUTO_INCREMENT` (MySQL), `INTEGER` (SQLite), `NUMBER(19)` (Oracle). Prefer `BigIntBase` / `BigIntAuditBase` for PKs.

## Encryption (`EncryptedString` / `EncryptedText`)

Transparent encryption at rest (cannot be indexed or queried in `WHERE`). Backends in `advanced_alchemy.types.encrypted_string`:

- **`FernetBackend`** (default): symmetric Fernet encryption.
- **`PGCryptoBackend`**: PostgreSQL `pgcrypto` server-side encryption; resolves passphrases per execution and dialect without leaking keys into SQL or cache keys.

Key resolution order (`1.13+`):

1. Explicit `key=` (string, bytes, or callable)
2. Explicit `key_env=` (empty/missing target raises `ImproperConfigurationError`)
3. Engine-scoped `SQLAlchemy*Config(encryption_key=...)` (stored per dialect via `WeakKeyDictionary`, including routing engines)
4. Process default via `set_default_encryption_key()` (read with `get_default_encryption_key()`)
5. `ADVANCED_ALCHEMY_ENCRYPTION_KEY` (`DEFAULT_ENCRYPTION_KEY_ENV`)
6. HMAC-SHA256 key derived from non-empty `SECRET_KEY` (only when `key_env` is omitted; **not** used by `TOTPSecret`, which stays fail-closed)

Empty explicit/default keys raise `ImproperConfigurationError` instead of generating a process-random key. `repr()` omits `key` so secrets never leak into logs or migrations. `EncryptedString.mount_vault()` is lock-guarded and skips re-mounting when the key is unchanged.

```python
from advanced_alchemy.base import UUIDAuditBase
from advanced_alchemy.types import EncryptedString, EncryptedText
from advanced_alchemy.types.encrypted_string import FernetBackend, PGCryptoBackend
from sqlalchemy.orm import Mapped, mapped_column


class UserSecret(UUIDAuditBase):
    __tablename__ = "user_secret"

    api_key: Mapped[str] = mapped_column(EncryptedString(key_env="APP_API_KEY_SECRET", backend=FernetBackend))
    notes: Mapped[str | None] = mapped_column(EncryptedText(key_env="APP_NOTES_SECRET"), default=None)
    pg_secret: Mapped[str | None] = mapped_column(
        EncryptedString(key_env="PG_SECRET", backend=PGCryptoBackend),
        default=None,
    )
```

## Password Hashing (`PasswordHash`)

Automatically hashes on write and returns `HashedPassword` (`.verify()`, `.verify_and_update()`). `process_bind_param()` passes existing `HashedPassword` instances and upgraded hashes through without double-hashing.

| Backend | Submodule under `advanced_alchemy.types.password_hash` | Extra |
| --- | --- | --- |
| `Argon2Hasher` | `.argon2` (recommended) | `argon2-cffi` |
| `BcryptHasher` | `.bcrypt` (`rounds=12`, `prefix=b"2b"`) | `bcrypt` |
| `PwdlibHasher` | `.pwdlib` | `pwdlib` |
| `PasslibHasher` | `.passlib` | `passlib` |

In `1.13+`, `PasswordHash` and `OneTimeCode` use polymorphic `HashingBackend._cache_key()` for SQLAlchemy cache keys and return `NO_CACHE` for custom `pwdlib` hashers and stateful custom backends.

```python
from advanced_alchemy.base import UUIDAuditBase
from advanced_alchemy.types import PasswordHash
from advanced_alchemy.types.password_hash.argon2 import Argon2Hasher
from sqlalchemy.orm import Mapped, mapped_column


class Account(UUIDAuditBase):
    __tablename__ = "account"

    email: Mapped[str] = mapped_column(unique=True)
    password: Mapped[str] = mapped_column(PasswordHash(backend=Argon2Hasher()))
```

## Dialect Boolean and Vector Types

- **`Bool`**: Dialect-aware boolean (`repr(Bool()) == "Bool()"`), using Oracle 23c native `BOOLEAN` on SQLAlchemy 2.1+ and falling back to stock `Boolean` elsewhere.
- **`Vector(dim=None, *, storage_format="FLOAT32")`**: Rejects `dim <= 0` or `bool` with `ValueError`. Resolves lazily in `load_dialect_impl`:
  - PostgreSQL / CockroachDB: `pgvector` when installed, else `JSON`.
  - Oracle 23ai: native `VECTOR`.
  - DuckDB (`1.13+`): native `FLOAT[dim]` (or `FLOAT[]` when `dim=None`); `cosine_distance`, `l2_distance`, and `max_inner_product` map to native `array_*` / `list_*` functions (`l1_distance` raises `NotImplementedError`). Existing `JSON` columns still read as `list[float]`, but distance queries require migrating to `FLOAT[dim]` / `FLOAT[]`.
  - Other dialects: `JSON` fallback (distance operators raise).

```python
from advanced_alchemy.base import UUIDBase
from advanced_alchemy.types import Bool, Vector
from sqlalchemy import select
from sqlalchemy.orm import Mapped, mapped_column


class Document(UUIDBase):
    __tablename__ = "document"

    is_public: Mapped[bool] = mapped_column(Bool, default=True)
    embedding: Mapped[list[float]] = mapped_column(Vector(dim=1536))


# stmt = select(Document).order_by(Document.embedding.cosine_distance(query_vec)).limit(10)
```

## MFA Types (`TOTPSecret` / `OneTimeCode`)

- **`TOTPSecret`**: `EncryptedString` subtype requiring `pyotp`. Accepts `key=` or `key_env=`, omits `key` from `repr()`, and fails closed without `SECRET_KEY` fallback. Pair with `TOTPProvider` and `generate_totp_secret`.
- **`OneTimeCode`**: Hashed single-use code requiring a `HashingBackend`; reads return `HashedOneTimeCode`. Pair with `generate_one_time_code`.

```python
from typing import Any
from advanced_alchemy.base import UUIDBase
from advanced_alchemy.types import OneTimeCode, TOTPSecret
from advanced_alchemy.types.password_hash.argon2 import Argon2Hasher
from sqlalchemy.orm import Mapped, mapped_column


class MFAAccount(UUIDBase):
    __tablename__ = "mfa_account"

    totp_secret: Mapped[str | None] = mapped_column(TOTPSecret(key_env="TOTP_KEY"), default=None)
    email_code: Mapped[Any | None] = mapped_column(
        OneTimeCode(backend=Argon2Hasher(), ttl_seconds=600, max_attempts=3),
        default=None,
    )
```

## Storage Columns

See [storage.md](storage.md) for `FileObject`, `FileObjectList`, `StoredObject`, `ObstoreBackend`, `FSSpecBackend`, and session-tracked file lifecycle.

## Type Compatibility Matrix

| Type | PostgreSQL | SQLite | MySQL | Oracle |
| --- | --- | --- | --- | --- |
| `DateTimeUTC` | `TIMESTAMP WITH TIME ZONE` | `DATETIME` | `DATETIME(fsp)` | `TIMESTAMP WITH TIME ZONE` / `DATE` |
| `GUID` | `UUID` | `CHAR(32)` / `BINARY(16)` | `CHAR(32)` / `BINARY(16)` | `RAW(16)` (`binary=True`) / `CHAR(32)` (`binary=False`, `1.13+`) |
| `JsonB` / `ORA_JSONB` | `JSONB` | `JSON` | `JSON` | `oracle.JSON` (SA 2.1+ / 21c+) or BLOB + `IS JSON` |
| `BigIntIdentity` | `BIGSERIAL` | `INTEGER` | `BIGINT AUTO_INCREMENT` | `NUMBER(19)` |
| `EncryptedString` / `EncryptedText` | `VARCHAR` / `TEXT` | `VARCHAR` / `TEXT` | `VARCHAR` / `TEXT` | `VARCHAR2` / `CLOB` |
| `PasswordHash` | `VARCHAR` | `VARCHAR` | `VARCHAR` | `VARCHAR2` |
| `StoredObject` | `JSONB` | `JSON` | `JSON` | `JSON` |
| `Bool` | `BOOLEAN` | `BOOLEAN` | `BOOL` | `BOOLEAN` (SA 2.1+ / 23c+) or `Boolean` fallback |
| `Vector` | `pgvector` / `JSON` | `JSON` | `JSON` | `VECTOR` |

On DuckDB, `Vector(dim=N)` compiles to `FLOAT[N]` and `Vector(dim=None)` compiles to `FLOAT[]` (`1.13+`).
