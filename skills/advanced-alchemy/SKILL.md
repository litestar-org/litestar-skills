---
name: advanced-alchemy
description: "Service, repository, model, filter, migration, cache, routing, and storage patterns for Advanced Alchemy (1.12; 1.13.0rc1 prerelease). Use when building SQLAlchemy 2.0+ ORM apps. Don't use for raw SQL pipelines; use sqlspec."
license: MIT
user-invocable: false
disable-slash-command: true
---

# Advanced Alchemy

Opinionated service and repository layer on SQLAlchemy 2.0+ with base models, filters, migrations, caching, read-replica routing, object storage, and framework plugins. Latest final release is `1.12.0`; APIs marked `1.13+` target prerelease `1.13.0rc1`.

## Core Rules

- Import from `advanced_alchemy.*` and type ORM columns with SQLAlchemy 2.0 `Mapped[...]` annotations.
- Put validation, hashing, slugging, and payload transformations in service lifecycle hooks (`to_model_on_create`, `to_model_on_update`, `to_model_on_upsert`, `to_model_on_delete`); keep handlers and repositories thin.
- Use `get_many()` / `get_many_and_count()` and canonical `*Filter` names (`LimitOffsetFilter`, `OrderByFilter`, `BeforeAfterFilter`, `OnBeforeAfterFilter`, `InCollectionFilter`) instead of deprecated 1.x aliases (`list()`, `list_and_count()`, `OrderBy`, `CollectionFilter`).
- Set `match_fields` on services calling `upsert()` / `upsert_many()`.
- Use `before_send_handler` in Litestar (`"autocommit"`, `"autocommit_include_redirects"`); use `commit_mode` in FastAPI, Flask, Starlette, and Sanic (`"manual"`, `"autocommit"`, `"autocommit_include_redirect"`). In Sanic, pass `sqlalchemy_config=` and `sanic_app=` (not `config=` / `app=`).
- Configure stable encryption keys via `key=`, `key_env=`, `SQLAlchemy*Config(encryption_key=...)` (`1.13+`), `set_default_encryption_key()` (`1.13+`), or `ADVANCED_ALCHEMY_ENCRYPTION_KEY`. On MySQL/MariaDB and Oracle, pass `fsp=0..6` to `DateTimeUTC` (`1.13+` warns when omitted and validates `0 <= fsp <= 6`).
- Catch `IntegrityError` / `DuplicateKeyError` / `ForeignKeyError` for constraint violations; non-integrity `StatementError` subclasses (`OperationalError`, `ProgrammingError`, `DataError`, `InterfaceError`) raise `RepositoryError` (HTTP 500 in Litestar, not 409) in `1.13+`.
- In Litestar (`1.13+`), annotate injected filter dependencies with `NamedDependency[SkipValidation[list[FilterTypes]]]`.
- Configure routing with `RoutingConfig(engines={...})` instead of deprecated `primary_connection_string` / `read_replicas`; use `RoutingSyncSessionMaker.session_maker` as the sole public property, and do not combine `AsyncSessionConfig.sync_session_class` with `routing_config` (`1.13+`).
- On CockroachDB, use `OnConflictUpsert.create_upsert()` / `create_upsert_many()`; `create_merge_upsert()` / `create_merge_many()` raise `NotImplementedError` (`1.13+`).
- Use `SQLAlchemyAsyncMockRepository` / `SQLAlchemySyncMockRepository` for unit tests and `pytest-databases` or `aiosqlite` for SQL integration tests instead of mocking `AsyncSession` or repositories.
- Generate migrations with `litestar database make-migrations -m "..."` / `litestar database upgrade` (or standalone `alchemy -c path.to:config make-migrations -m "..."`). `shell` (`1.13+`) requires the `shell` or `cli` extra.
- When you need raw SQL, multi-engine Arrow pipelines, or explicit SQL-first adapters instead of ORM models, use the `sqlspec` skill.

## Minimal Example

```python
from advanced_alchemy.base import UUIDAuditBase
from advanced_alchemy.repository import SQLAlchemyAsyncRepository
from advanced_alchemy.service import ModelDictT, SQLAlchemyAsyncRepositoryService
from sqlalchemy.orm import Mapped, mapped_column


class Tag(UUIDAuditBase):
    __tablename__ = "tag"

    name: Mapped[str] = mapped_column(unique=True)
    description: Mapped[str | None] = mapped_column(default=None)


class TagService(SQLAlchemyAsyncRepositoryService[Tag]):
    class Repo(SQLAlchemyAsyncRepository[Tag]):
        model_type = Tag

    repository_type = Repo
    match_fields = ["name"]

    async def to_model_on_create(self, data: ModelDictT[Tag]) -> ModelDictT[Tag]:
        if isinstance(data, dict) and "name" in data:
            data["name"] = data["name"].strip().lower()
        return data
```

## References

Read only the file matching the task.

| Task | Reference |
| --- | --- |
| Primary-key bases, mixins (`AuditColumnsIndexed`, `SlugKey`, `UniqueMixin`), `create_registry` | [references/bases.md](references/bases.md) |
| Relationships, deferred loading, `SQLQuery`, polymorphism, SQLModel compatibility | [references/models.md](references/models.md) |
| Async/sync/slug/query repos, mock repos, `exists()`, `upsert_many`, `DELETE ... RETURNING` | [references/repositories.md](references/repositories.md) |
| Service hooks, `ServiceGroup`, `to_schema()`, locking, `QueryService`, JSONL fixtures | [references/services.md](references/services.md) |
| Filter classes, `RelationshipFilter`, `FilterSet`, `CursorFilter`, `FilterConfig` | [references/filters.md](references/filters.md) |
| Litestar `SQLAlchemyPlugin`, DTOs, provider helpers, exception handler, Dishka, stores | [references/litestar_plugin.md](references/litestar_plugin.md) |
| Compare Litestar, FastAPI, Flask, Starlette, and Sanic extensions | [references/frameworks.md](references/frameworks.md) |
| FastAPI `AdvancedAlchemy`, `provide_service`, `provide_filters`, `assign_cli_group` | [references/fastapi-integration.md](references/fastapi-integration.md) |
| Flask factory pattern, `g` sessions, `FlaskServiceMixin`, portal async bridge | [references/flask-integration.md](references/flask-integration.md) |
| Starlette pure-ASGI `SessionMiddleware` and `request.state` sessions | [references/starlette-integration.md](references/starlette-integration.md) |
| Sanic `sanic-ext` registration (`sqlalchemy_config=`), `request.ctx`, lifecycle | [references/sanic-integration.md](references/sanic-integration.md) |
| `commit_mode` vs Litestar `before_send_handler` and rollback pitfalls | [references/commit-modes.md](references/commit-modes.md) |
| Multiple configs, `bind_key`, async+sync mixes, per-bind pools and migrations | [references/multi-database.md](references/multi-database.md) |
| Alembic `env.py`, `alchemy` CLI, `from_env()` / `from_pyproject()`, `shell`, enums | [references/migrations.md](references/migrations.md) |
| Column types (`DateTimeUTC`, `GUID`, `JsonB`, `ORA_JSONB`, encryption, hashes, `Vector`, MFA) | [references/types.md](references/types.md) |
| `FileObject`, `StoredObject`, `ObstoreBackend`, `FSSpecBackend`, presigned URLs | [references/storage.md](references/storage.md) |
| `CacheConfig`, `region_factory`, `advanced_alchemy.cache` protocols, invalidation | [references/caching.md](references/caching.md) |
| `RoutingConfig`, read/write stickiness, `bind_group`, selectors, pending-write guard | [references/replicas.md](references/replicas.md) |
| `OnConflictUpsert`, `MergeStatement`, `resolve_upsert_strategy`, listeners, JSON encoding | [references/operations.md](references/operations.md) |
