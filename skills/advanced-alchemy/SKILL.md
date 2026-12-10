---
name: advanced-alchemy
description: "Use when working with advanced_alchemy, alembic/, SQLAlchemyAsyncRepositoryService, SQLAlchemyAsyncConfig, ServiceGroup, FilterSet, CursorFilter, RelationshipFilter, filters, or storage. Not for raw SQLAlchemy — use sqlspec."
---

# Advanced Alchemy

Advanced Alchemy (`1.13.0b5`) is an opinionated **service/repository layer** on SQLAlchemy 2.0+ with base models, lifecycle hooks, filters, caching, storage, and framework plugins.

## Code Style Rules

- Use `Mapped[...]` for columns, `T | None` for optional fields, and `advanced_alchemy.*` imports.
- Keep business transformations in service lifecycle hooks (`to_model_on_create`, `to_model_on_update`, `to_model_on_upsert`, `to_model_on_delete`).
- Prefer `SQLAlchemyAsyncRepositoryService[Model]` (default repo) or `SQLAlchemyAsyncRepositoryService[Model, CustomRepo]`.
- `from __future__ import annotations` is supported in model modules in `1.12+`.

## Match-Your-Framework — read first

If your project uses one of these frameworks, **jump to its guide and skip the others**:

- **Litestar** — `SQLAlchemyPlugin` (DI, session store, `litestar database` CLI). See [`references/litestar_plugin.md`](references/litestar_plugin.md).
- **FastAPI** → [`references/fastapi-integration.md`](references/fastapi-integration.md) — `AdvancedAlchemy(config=..., app=app)`, `Depends(alchemy.provide_session())`, `provide_service()`/`provide_filters()`.
- **Flask** → [`references/flask-integration.md`](references/flask-integration.md) — `init_app()` factory, `alchemy.get_sync_session()`, async-via-portal.
- **Sanic** → [`references/sanic-integration.md`](references/sanic-integration.md) — `AdvancedAlchemy(sqlalchemy_config=..., sanic_app=app)`, sanic-ext DI, `request.ctx`.
- **Starlette** → [`references/starlette-integration.md`](references/starlette-integration.md) — `request.state` sessions, lifespan wrapping.

Commit configuration is framework-specific (`before_send_handler` in Litestar; `commit_mode` in FastAPI/Flask/Starlette/Sanic). See [`references/commit-modes.md`](references/commit-modes.md) and [`references/multi-database.md`](references/multi-database.md).

## Quick Reference

### Base Classes & Mixins

| Class / Mixin | PK / Fields | When to Use |
| --- | --- | --- |
| `UUIDAuditBase` / `UUIDBase` | UUIDv4 (+ timestamps) | Default model base (`UUIDBase` for lookups) |
| `UUIDv7AuditBase` / `UUIDv6AuditBase` | Time-ordered UUID (+ `*Base`) | Time-sortable primary keys |
| `BigIntAuditBase` / `IdentityAuditBase` | BigInt / DB IDENTITY (+ `*Base`) | Integer PKs or native identity columns |
| `NanoIDAuditBase` / `DefaultBase` / `SQLQuery` | NanoID / custom PK / read-only SQL | Short URL IDs, composite PKs, mapped projections |
| `AuditColumns`, `AuditColumnsIndexed`, `SlugKey`, `UniqueMixin`, `SentinelMixin` | Timestamps (optional indexes), `slug`, `as_unique_*()`, sentinel | Add-on mixins for custom bases (see [`references/bases.md`](references/bases.md)) |

### Repositories & Services

| Layer | Classes | Purpose |
| --- | --- | --- |
| Repositories | `SQLAlchemyAsyncRepository`, `SQLAlchemyAsyncSlugRepository`, `SQLAlchemyAsyncQueryRepository` (+ `*Sync*`, `*Mock*`) | CRUD, slug generation, read-only SQL, in-memory unit mocks |
| Services | `SQLAlchemyAsyncRepositoryService`, `SQLAlchemyAsyncRepositoryReadService`, `SQLAlchemyAsyncQueryService` (+ `*Sync*`) | Business hooks, read-only queries, arbitrary SQL |
| Composition | `ServiceGroup` | Coordinates multiple services on one shared session |

- **Single-query `update()`, `delete_*()`, & bulk ops**: `Service.update(data, item_id=...)` skips a duplicate `SELECT`; `delete_where()` / `delete_many()` use `DELETE ... RETURNING` (detaching rows) when supported and no eager loaders apply; `prefer_any_dialects` defaults to `("postgresql", "cockroachdb", "duckdb")`; `upsert_many(..., match_fields=..., no_merge=False, chunk_size=None)` dispatches to native `ON CONFLICT`/`MERGE`/`ON DUPLICATE KEY UPDATE` via `resolve_upsert_strategy()`; `to_schema()` accepts stdlib and Pydantic dataclasses. See [`references/services.md`](references/services.md) and [`references/operations.md`](references/operations.md).
- **Provider support**: `create_service_provider()`, `create_service_dependencies()`, and `provide_service()` support CRUD, `*RepositoryReadService`, `*QueryService`, and `ServiceGroup` (passing repository-only kwargs like `statement` or `load` to a `QueryService` raises `ImproperConfigurationError`).

### Custom Types

| Type | Purpose | Key Detail |
| --- | --- | --- |
| `FileObject` / `StoredObject` / `FileObjectList` | Object storage (`obstore` / `fsspec`) | Session-tracked save/delete lifecycle on commit/rollback |
| `PasswordHash` (`HashedPassword`) | Argon2 / Bcrypt / Passlib / Pwdlib | `.verify()` and `.verify_and_update()` |
| `EncryptedString` / `EncryptedText` | `FernetBackend` / `PGCryptoBackend` | Pass `key=`, `key_env=`, `SQLAlchemy*Config(encryption_key=...)`, or `ADVANCED_ALCHEMY_ENCRYPTION_KEY` (omitted from `repr()`) |
| `DateTimeUTC` / `GUID` / `Bool` | UTC datetime / cross-DB UUID / bool | Pass `fsp=0..6` on MySQL/MariaDB & Oracle |
| `JsonB` / `ORA_JSONB` / `Vector` | JSON/JSONB & vector columns | Oracle `ORA_JSONB(use_blob=True)`, `pgvector` / Oracle 23ai / DuckDB `FLOAT[dim]` or `FLOAT[]` (`dim=None`) |
| `TOTPSecret` / `OneTimeCode` | MFA & hashed single-use codes | Returns `TOTPProvider` / `HashedOneTimeCode` |

### Litestar Integration

`SQLAlchemyPlugin` combines `SQLAlchemyInitPlugin` + `SQLAlchemySerializationPlugin` (DI, `before_send` hook, type encoders, `SQLAlchemyDTO`, `SQLAlchemyStore`). `set_default_exception_handler=True` registers `RepositoryError: exception_to_http_response` even when integer status handlers like `500` exist; engines resolve lazily so `SQLAlchemyInstrumentor().instrument()` works before startup. Annotate injected Litestar filters with `NamedDependency[SkipValidation[list[FilterTypes]]]`. See [`references/litestar_plugin.md`](references/litestar_plugin.md).

<workflow>

## Workflow

### Step 1: Define the Model

Inherit `UUIDAuditBase` (or another base from Quick Reference) and type columns with `Mapped[...]`.

### Step 2: Create Repository & Service

Subclass `SQLAlchemyAsyncRepositoryService[Model]` with an inner `Repo(SQLAlchemyAsyncRepository[Model])` (`model_type = Model`), set `match_fields` for `upsert()`, and put transformations in `to_model_on_*` hooks. Use `SQLAlchemyAsyncSlugRepository` with `SlugKey`.

### Step 3: Wire Framework & Filters

Register `SQLAlchemyPlugin` (or framework integration), use `create_service_dependencies()` / `provide_service()`, and query with `get_many()` / `get_many_and_count()` + canonical `*Filter` classes.

### Step 4: Generate Migrations

With Litestar, run `litestar database make-migrations -m "description"`, `litestar database upgrade`, or `litestar database shell`. Standalone: set `[tool.advanced-alchemy] config = "path.to:config"` (or `ALCHEMY_CONFIG`), opt in to env/TOML config loading with `SQLAlchemyAsyncConfig.from_env()` / `from_pyproject()`, and run `alchemy -c path.to:config make-migrations -m "description"` or `alchemy shell`.

</workflow>

<guardrails>

## Guardrails

- **Service layer owns business logic**: never put validation, hashing, or mutations in handlers or repositories, and never bypass services from route handlers.
- **Set `match_fields`** on services using `upsert()` / `upsert_many()`; pass `schema_dump_config` or `schema_dump()` for custom dump behavior.
- **Use `advanced_alchemy.*` imports**, `get_many()` / `get_many_and_count()` (not deprecated `list()` / `list_and_count()`), and canonical `*Filter` names (`LimitOffsetFilter`, `OrderByFilter`, `BeforeAfterFilter`, `OnBeforeAfterFilter`, `InCollectionFilter`) instead of deprecated short aliases.
- **Configure stable keys for `EncryptedString` / `EncryptedText` / `TOTPSecret`** via `key=`, `key_env=`, `SQLAlchemy*Config(encryption_key=...)`, `set_default_encryption_key()`, or `ADVANCED_ALCHEMY_ENCRYPTION_KEY` (empty/missing explicit keys raise `ImproperConfigurationError`), and specify `fsp` on `DateTimeUTC` for MySQL/MariaDB and Oracle.
- **Exception classification (`1.13.0b5` breaking)**: non-integrity `StatementError` subclasses (`OperationalError`, `ProgrammingError`, `DataError`, `InterfaceError`) raise `RepositoryError` (HTTP 500), not `IntegrityError` (HTTP 409).
- **Routing config**: configure `RoutingConfig(engines={...})` instead of deprecated `primary_connection_string` / `read_replicas`; use `RoutingSyncSessionMaker.session_maker` as the sole public property.
- **Cursor pagination**: set `pagination_cursor_secret` (`ADVANCED_ALCHEMY_PAGINATION_CURSOR_SECRET` or `SECRET_KEY`), and install `advanced-alchemy[cryptography]` for `encrypted=True`.
- **Caching without `dogpile.cache`**: `CacheConfig(region_factory=...)` works without `dogpile.cache`; import `SyncCacheRegionProtocol`, `AsyncCacheRegionProtocol`, `NO_VALUE`, and `NullRegion` from `advanced_alchemy.cache` (not `.cache.manager`).

</guardrails>

<validation>

### Validation Checkpoint

- [ ] Model inherits an `advanced_alchemy.base` class with `Mapped[]` annotations and imports from `advanced_alchemy.*`
- [ ] Service defines inner `Repo` (`model_type` set), `match_fields` for upserts, and business logic in `to_model_on_*` hooks
- [ ] Encrypted columns resolve a stable key (`key=`, `key_env=`, `encryption_key=`, or `ADVANCED_ALCHEMY_ENCRYPTION_KEY`); MySQL/Oracle `DateTimeUTC` columns specify `fsp`
- [ ] Queries use `get_many()` / `get_many_and_count()` and `*Filter` names (no deprecated 1.x aliases)
- [ ] Litestar filter parameters use `NamedDependency[SkipValidation[list[FilterTypes]]]` (not `Dependency(skip_validation=True)`)

</validation>

<example>

## Example

```python
"""Tag domain: model, repository, and service."""

from advanced_alchemy.base import UUIDAuditBase
from advanced_alchemy.repository import SQLAlchemyAsyncRepository
from advanced_alchemy.service import ModelDictT, SQLAlchemyAsyncRepositoryService
from sqlalchemy.orm import Mapped, mapped_column


class Tag(UUIDAuditBase):
    """Tag model with audit trail."""

    __tablename__ = "tag"

    name: Mapped[str] = mapped_column(unique=True)
    description: Mapped[str | None] = mapped_column(default=None)


class TagService(SQLAlchemyAsyncRepositoryService[Tag]):
    """Business logic for tags."""

    class Repo(SQLAlchemyAsyncRepository[Tag]):
        model_type = Tag

    repository_type = Repo
    match_fields = ["name"]

    async def to_model_on_create(self, data: ModelDictT[Tag]) -> ModelDictT[Tag]:
        """Normalize tag name before creation."""
        if isinstance(data, dict) and "name" in data:
            data["name"] = data["name"].strip().lower()
        return data
```

</example>

## References Index

> **Choosing `advanced-alchemy` vs `sqlspec`:** Pick `advanced-alchemy` for an ORM service/repository layer (`UUIDAuditBase`, lifecycle hooks, Alembic). Pick `sqlspec` (`../sqlspec/SKILL.md`) for explicit SQL, multi-engine adapters, and Arrow pipelines.

- **[Models](references/models.md)** — Base classes, mixins, relationships, PII tracking, and deferred loading.
- **[Repositories](references/repositories.md)** — Async/sync/slug/query repos, in-memory mocks (`MultipleResultsFoundError`), `upsert_many` dispatch.
- **[Services](references/services.md)** — Lifecycle hooks, `ServiceGroup`, empty-page window-count fallback, JSONL/sharded fixtures (`open_fixture_*`, `iter_fixture_*`, `write_fixture_*`).
- **[Litestar Plugin](references/litestar_plugin.md)** — `SQLAlchemyPlugin`, DTOs, `create_service_provider` (`QueryService`/`ReadService`), `NamedDependency`, `SQLAlchemyStore`.
- **[Migrations](references/migrations.md)** — Alembic integration, `ALCHEMY_CONFIG` CLI discovery, `alchemy shell`, `from_env()`/`from_pyproject()`, `alembic_postgresql_enum`, multi-DB.
- **[Types](references/types.md)** — `EncryptedString` (lazy/engine-scoped keys), `FileObject`, `DateTimeUTC`, `GUID`, `PasswordHash`, `Bool`, `ORA_JSONB`, `Vector` (DuckDB native arrays), MFA types.
- **[Base Classes](references/bases.md)** — UUID/BigInt/NanoID/Identity bases, `AuditColumns` / `AuditColumnsIndexed`, `UniqueMixin`, `metadata_registry`.
- **[Filters](references/filters.md)** — `CursorFilter`, `FilterSet`, `RelationshipFilter`, `SearchFilter`, pagination providers.
- **[Framework Integrations](references/frameworks.md)** — FastAPI, Flask, Starlette, and Sanic setup and commit-mode comparison.
- **[Caching](references/caching.md)** — `CacheConfig`, `region_factory`, `advanced_alchemy.cache` protocols, `msgspec.msgpack` serializers, invalidation.
- **[Read Replicas](references/replicas.md)** — `RoutingConfig`, `RoundRobinSelector`/`RandomSelector`, sticky-after-write, routing contexts.
- **[Storage (obstore)](references/storage.md)** — `FileObject`/`StoredObject`, `ObstoreBackend`/`FSSpecBackend`, presigned URLs, session lifecycle.
- **[Operations & Serialization](references/operations.md)** — `OnConflictUpsert`, `MergeStatement`, `resolve_upsert_strategy`, `encode_json`/`decode_json`.

## Official References

- <https://advanced-alchemy.litestar.dev/latest/>
- <https://pypi.org/project/advanced-alchemy/1.13.0b5/>
- <https://github.com/litestar-org/advanced-alchemy/blob/main/docs/changelog.rst>
- <https://docs.sqlalchemy.org/en/20/orm/quickstart.html>

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
