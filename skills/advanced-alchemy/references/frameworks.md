# Framework Integrations Overview

Comparison across the five built-in extensions. The service and repository layers are framework-agnostic; only plugin wiring and session injection change.

| Capability | Litestar | FastAPI | Flask | Starlette | Sanic |
| --- | --- | --- | --- | --- | --- |
| Module | `extensions.litestar` | `extensions.fastapi` | `extensions.flask` | `extensions.starlette` | `extensions.sanic` |
| Entry point | `SQLAlchemyPlugin(config=...)` | `AdvancedAlchemy(config=..., app=app)` | `AdvancedAlchemy(config=..., app=app)` | `AdvancedAlchemy(config=..., app=app)` | `AdvancedAlchemy(sqlalchemy_config=..., sanic_app=app)` |
| Session access | DI (`db_session`) | `Depends(alchemy.provide_session())` | `alchemy.get_sync_session()` (`g`) | `alchemy.get_async_session(request)` (`request.state`) | `alchemy.get_async_session(request)` (`request.ctx`) or `sanic-ext` DI |
| Transaction option | `before_send_handler` | `commit_mode` | `commit_mode` | `commit_mode` | `commit_mode` |
| Async / Sync | Yes / Yes | Yes / Yes | Portal / Yes | Yes / Yes | Yes / Yes |
| DTOs | `SQLAlchemyDTO` | No | No | No | No |
| Filter / Service DI | `create_filter_dependencies`, `create_service_provider`, `create_service_dependencies` | `provide_filters`, `provide_service` | Manual (`FlaskServiceMixin.jsonify`) | Manual | Manual (`sanic-ext`) |
| CLI migrations | `litestar database` / `db` | `assign_cli_group(app)` (`database` / `db`) | `flask database` | Standalone `alchemy` | Standalone `alchemy` |
| Detailed guide | [litestar_plugin.md](litestar_plugin.md) | [fastapi-integration.md](fastapi-integration.md) | [flask-integration.md](flask-integration.md) | [starlette-integration.md](starlette-integration.md) | [sanic-integration.md](sanic-integration.md) |

Common rules:

- Multi-database configs use `bind_key` (see [multi-database.md](multi-database.md)); read replicas use `RoutingConfig` (see [replicas.md](replicas.md)).
- Commit/rollback semantics live in [commit-modes.md](commit-modes.md).
- **Sanic gotcha**: constructor keywords are `sqlalchemy_config=` and `sanic_app=` (not `config=` / `app=`).
- **Litestar gotcha**: uses `before_send_handler` (plural `"autocommit_include_redirects"`), not `commit_mode`.
