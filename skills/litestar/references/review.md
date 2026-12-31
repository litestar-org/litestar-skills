# Stack-Aware Litestar Code Review

Contents:

- [Stack Detection](#stack-detection)
- [Automated Pre-Review](#automated-pre-review)
- [Review Criteria](#review-criteria)
- [Severity and Output Contract](#severity-and-output-contract)

Evaluate Litestar code strictly against the project's active stack rather than imposing a different ecosystem library. Flag cross-stack imports and mixed serialization or settings patterns inside the same request path.

## Stack Detection

Before flagging any violation, inspect `pyproject.toml`, `litestar.toml`, and imports to identify:

1. **Data access**: `advanced-alchemy` vs `sqlspec` vs raw SQLAlchemy.
2. **DI**: Dishka (`FromDishka`) vs Litestar `Provide()` + `NamedDependency[T]`.
3. **Settings**: `@dataclass(frozen=True)` / `@dataclass(slots=True)` + `get_env()` vs `pydantic_settings.BaseSettings`.
4. **Serialization**: `msgspec.Struct` vs `pydantic.BaseModel`.
5. **Background work, auth, and routing**: `litestar-queues` vs `litestar-saq`, `litestar-security` vs native `Guard`, `litestar-autowire` vs explicit `Router`.

Do not flag `SQLSpecAsyncService` in a `sqlspec` repo or `BaseModel` in a Pydantic repo. After detecting the stack, consult matching sibling skills (`sqlspec`, `advanced-alchemy`, `msgspec`, `litestar-security`, `litestar-queues`, `litestar-saq`, `litestar-vite`, `litestar-htmx`, `litestar-mcp`, `litestar-email`, `litestar-granian`, `litestar-autowire`, `pytest-databases`, `polyfactory`).

## Automated Pre-Review

When read-only shell access is available:

1. Scope to explicitly requested files or changed source and test files from `git diff main...HEAD --name-only` / `git status`.
2. Run available read-only linters or health checks (`ruff check`, `mypy`, `pyright`, workspace pack scanners) without mutating files, and merge findings into one deduplicated report.
3. If shell execution or scanners are unavailable, run the static checklist below directly.

## Review Criteria

1. **DTOs & Serialization**: `msgspec.Struct` with `rename="camel"` on msgspec stacks, or `pydantic.BaseModel` with `alias_generator=to_camel` + `ConfigDict(populate_by_name=True)` on Pydantic stacks. Flag `msgspec.Struct(..., gc=False)` holding mutable container fields (`dict`, `list`, `set`), untyped multi-key `dict` payloads replacing structured types, raw ORM models exposed without `exclude`/`include`, and scattered `json.dumps`/`json.loads` bypassing centralized serializer helpers.
2. **Guards & Security**: Auth enforced via `AbstractAuthenticationMiddleware` / `Guard` callables at `Controller`/`Router` level or via `litestar-security` (`SecureController` with `auth: ClassVar[AuthenticationPolicy] = required(...)` / `any_of(...)`, `PublicController` vs `exclude()`, multi-IAP `SecurityConfig(iap=[...])` + `GoogleIAPRequestAudience`, `APIKeyConfig(accept_authorization_bearer=True)`, `OAuthConfig(response_mode=..., callback_redirect=..., failure_redirect=...)`, `AppleOAuthProvider` with `jwks=`, `allow_missing_token_type=True` paired with `access_token_profile=True`, `httpx2` transports, and `requires_role` / `requires_scope` / `requires_tenant`). Verify `SecurityPlugin` is registered last so it compiles routes from other plugins. Flag inline `if not request.user:` checks inside handlers, DB I/O inside guards, and guards reading `connection.user` on `exclude_from_auth=True` routes without checking `route_handler.opt` or `connection.scope.get("user")`.
3. **DI**: Services injected via `Provide()` + `NamedDependency[T]` / `NamedDependency[SkipValidation[T]]` or Dishka `FromDishka[T]`. Flag direct service instantiation inside handlers, `Provide(ServiceClass)` exposing optional `__init__` defaults as HTTP query params, `FromDishka[T] | None = None` breaking Dishka `Annotated` detection, `use_cache=True` on request-scoped resources, unmarked `data: T`, untyped reserved kwargs, and deprecated `litestar.params.Dependency` / implicit dependencies.
4. **Data Access**: `SQLAlchemyAsyncRepositoryService` / `SQLAlchemyAsyncRepositoryReadService` / `SQLAlchemyAsyncQueryService` on `advanced-alchemy` stacks (`get_many`/`get_many_and_count`, not deprecated `list`/`list_and_count`), `SQLSpecAsyncService` on `sqlspec` stacks, or thin services over `async_sessionmaker` on raw SQLAlchemy stacks. Flag raw CRUD SQL inside Controllers, correlated scalar subqueries in SQL `SELECT` lists, unqualified `SearchFilter` columns on joined queries, and missing `verify_checksums` / `down_checksum` handling on SQLSpec migrations.
5. **Pagination**: `OffsetPagination[T]` / `CursorPagination[T]` + `create_service_dependencies` / `create_filter_dependencies` (`FilterSet` / `CursorFilter` / `*Filter`) on `advanced-alchemy` stacks, or `LimitOffsetFilter` / `CursorFilter` + `OrderByFilter` + `OffsetPagination[T]` / `CursorPagination[T]` on `sqlspec` stacks. Flag manual `limit` / `offset` math inside handlers and un-wrapped `list[FilterTypes]` (must use `SkipValidation`).
6. **Exceptions**: Custom hierarchy registered via `exception_handlers` (or `ProblemDetailsConfig(enable_for_all_http_exceptions=True)`). When pairing `ProblemDetailsPlugin` with `VitePlugin`, verify `NotFoundException` is in `exception_to_problem_detail_map`. Flag ad-hoc `try/except` blocks translating domain errors into `HTTPException` inside handlers, silent `except Exception: pass`, bare `except:`, fragile `str(exc).lower()` error branching, and integer status-code keys with `advanced-alchemy` omitting `RepositoryError: exception_to_http_response`.
7. **Settings**: Single consistent pattern (`@dataclass` + `get_env()` + `@lru_cache` or `pydantic_settings.BaseSettings`). Flag `msgspec.Struct` used as an env loader, `os.getenv()` inside handlers/services, and global `get_settings()` calls leaking outside composition roots.
8. **Async & Background Work**: All I/O handlers are `async def` (explicit `sync_to_thread=True|False` on sync handlers/providers). Flag `asyncio.create_task()` used for fire-and-forget work inside handlers; require `litestar-queues` (`heartbeat_pool_config` when enabling `threaded_heartbeat=True` on async SQLSpec adapters, `maintenance_coordination="advisory_lock"` only on PostgreSQL adapters, `TaskPayloadProtector` for sensitive kwargs) or `litestar-saq` matching the project's queue choice. Verify external dispatch calls never hold DB transactions open.
9. **Controllers & Protocols**: Domain-clustered controllers (`/api/accounts`, `/api/teams`), not HTTP-method-clustered. On `litestar-autowire` stacks, filter features pre-import (`include_features`/`exclude_features`/`feature_filter`). On `litestar-mcp` stacks, verify `litestar_mcp.mcp.auth` (`OAuthAuthConfig`) or `litestar-security`, `OutboundURLPolicy`, `FileUriPolicy`, and `validate_mcp_readiness`.
10. **Plugins**: First-party plugins (`InitPlugin`/`CLIPlugin` over deprecated `*PluginProtocol`, `litestar-granian`, `litestar-queues` / `litestar-saq`, `litestar-vite` direct `ASGIMiddleware` instances, `litestar-htmx`, `litestar-security`, `litestar-autowire`, `litestar-mcp`, `litestar-email`, `ChannelsPlugin`). Flag `litestar.contrib.*`, `litestar.plugins.sqlalchemy`, `StaticFilesConfig`, and `history > 0` on Channels backends that lack history.
11. **Module Depth, Layout & Typing**: Explicit return type annotations on route handlers; PEP 604 unions (`T | None`) and PEP 585 generics (`list[T]`); deep modules over shallow pass-through wrappers; no dead compatibility shims, no single-class module `_helper` sprawl, and no inline `#` comment noise in Python (use Google-style docstrings).
12. **`from __future__ import annotations`**: Absent from modules whose runtime registries inspect annotations without resolving postponed types (`msgspec.Struct` bases, SQLAlchemy `Mapped[...]`, Dishka `@provide` / `FromDishka`, `litestar-queues` `@task`, `litestar-saq` `QueueConfig`, Google ADK `FunctionTool`, Litestar `Provide()` factories and DTOs), or paired with `# noqa: TC001, TC002` / `per-file-ignores` on controllers so runtime imports are never moved into `if TYPE_CHECKING:`.
13. **Tests**: `@pytest.mark.anyio` with session-scoped `anyio_backend`, `@pytest.mark.parametrize` over loops, public-seam assertions over private internals, official test doubles (`AsyncTestClient`, `RequestFactory`, `MemoryChannelsBackend`, `MemoryStore`, `InMemorySecurityBackend`, `FakeOAuthHTTPTransport`, `InMemoryQueueBackend`, `ImmediateExecutionBackend`, `MockModelClient`, `StaticTokenVerifier`, `SQLAlchemyAsyncMockRepository`, `pytest-databases` fixtures) over ad-hoc mocks or mock-echo tests, and proper `AsyncTestClient` lifespan / Dishka isolation.

## Severity and Output Contract

Classify each finding as:

- **error**: runtime bug, security hole, or stack contract violation.
- **warning**: suboptimal pattern, deprecation, or maintenance risk.
- **info**: stylistic note.

Report line-anchored findings per file, then a summary block:

```text
### path/to/file.py

- **error** [criterion 2: Guards] line 45: Inline `if not request.user:` check inside handler body.
  -> Move to a Guard function and apply at Controller class level.
- **warning** [criterion 4: Data access] line 78: Hand-written SELECT query for simple get-by-id.
  -> Use the repository service method (`self.service.get(id)`) matching this project's data layer.

## Summary

Detected stack: data-access=<branch>, DI=<branch>, settings=<branch>, serialization=<branch>
Static checks: <ran (summary) | skipped>
Files reviewed: N
Errors: N | Warnings: N | Info: N
```

Read-only review constraint: never mutate files, never invent findings outside the diff/scope, and cite exact line numbers.
