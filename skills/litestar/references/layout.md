# Domain-Clustered Layout and Vertical Slice

Contents:

- [Canonical Layout](#canonical-layout)
- [Shared `lib/` and Boundary Enforcement](#shared-lib-and-boundary-enforcement)
- [Multi-Tenant Workspaces](#multi-tenant-workspaces)
- [Compact Vertical Slice (`advanced-alchemy` + `msgspec`)](#compact-vertical-slice-advanced-alchemy--msgspec)

Cluster code by business domain so each domain owns its schemas, services, controllers, guards, and jobs in one folder, and shared infrastructure lives in `lib/`.

## Canonical Layout

```text
src/app/
├── domain/
│   ├── accounts/
│   │   ├── __init__.py
│   │   ├── controllers.py
│   │   ├── services.py
│   │   ├── schemas.py
│   │   ├── guards.py
│   │   ├── deps.py
│   │   └── jobs.py
│   └── tasks/
├── db/
│   ├── models/
│   └── migrations/
├── lib/
│   ├── exceptions.py
│   ├── schema.py
│   ├── settings.py
│   ├── deps.py
│   └── serialization.py
└── server/
    ├── app.py
    ├── plugins.py
    └── routers.py
```

Tests mirror source layout (`tests/domain/accounts/test_users.py`). For package auto-discovery over `domain/`, use sibling skill `litestar-autowire`.

## Shared `lib/` and Boundary Enforcement

Keep only cross-domain code in `lib/`: `exceptions.py` ([exceptions.md](exceptions.md)), `schema.py` ([dtos.md](dtos.md)), `settings.py` ([settings.md](settings.md)), and shared filter deps. Move code into its domain folder once it becomes domain-specific.

Enforce layer boundaries with Ruff `banned-api` in `pyproject.toml`:

```toml
[tool.ruff.lint.flake8-tidy-imports.banned-api]
"sqlalchemy.ext.asyncio.AsyncSession".msg = "Access persistence through domain services/repositories, not raw AsyncSession in controllers."
"app.db.models".msg = "Do not import ORM models directly into HTTP controllers; map via DTOs/schemas."
```

## Multi-Tenant Workspaces

Keep tenant isolation in guards and channel names, not folder nesting:

```python
from litestar import Controller


class WorkspaceController(Controller):
    path = "/api/workspaces/{workspace_id:uuid}"
    guards = [requires_active_user, requires_workspace_membership]
```

Scope channels the same way (`workspace:{id}:events`). See [auth-and-guards.md](auth-and-guards.md), [websockets.md](websockets.md), and [channels-and-sse.md](channels-and-sse.md).

## Compact Vertical Slice (`advanced-alchemy` + `msgspec`)

A minimal task slice combining `UUIDAuditBase`, camelized `msgspec.Struct`, `SQLAlchemyAsyncRepositoryService`, `create_service_dependencies`, `OffsetPagination`, and `ChannelsPlugin`:

```python
from __future__ import annotations

from uuid import UUID

import msgspec
from advanced_alchemy.base import UUIDAuditBase
from advanced_alchemy.extensions.litestar.providers import create_service_dependencies
from advanced_alchemy.filters import FilterTypes
from advanced_alchemy.repository import SQLAlchemyAsyncRepository
from advanced_alchemy.service import OffsetPagination, SQLAlchemyAsyncRepositoryService
from litestar import Controller, Request, get, post
from litestar.di import NamedDependency
from litestar.params import FromPath, JSONBody, SkipValidation
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column


class TaskModel(UUIDAuditBase):
    __tablename__ = "tasks"
    title: Mapped[str] = mapped_column(String(200))
    owner_id: Mapped[UUID]


class TaskSchema(msgspec.Struct, rename="camel"):
    id: UUID
    title: str


class TaskCreate(msgspec.Struct, rename="camel"):
    title: str


class TaskRepository(SQLAlchemyAsyncRepository[TaskModel]):
    model_type = TaskModel


class TaskService(SQLAlchemyAsyncRepositoryService[TaskModel]):
    repository_type = TaskRepository


class TaskController(Controller):
    path = "/api/tasks"
    tags = ["Tasks"]
    dependencies = create_service_dependencies(
        TaskService,
        key="tasks_service",
        filters={
            "id_filter": UUID,
            "pagination_type": "limit_offset",
            "pagination_size": 20,
            "search": "title",
        },
    )

    @get("/")
    async def list_tasks(
        self,
        tasks_service: NamedDependency[TaskService],
        request: Request,
        filters: NamedDependency[SkipValidation[list[FilterTypes]]],
    ) -> OffsetPagination[TaskSchema]:
        rows, total = await tasks_service.get_many_and_count(*filters, owner_id=request.user.id)
        return tasks_service.to_schema(rows, total, filters=filters, schema_type=TaskSchema)

    @get("/{task_id:uuid}")
    async def get_task(
        self,
        task_id: FromPath[UUID],
        tasks_service: NamedDependency[TaskService],
        request: Request,
    ) -> TaskSchema:
        row = await tasks_service.get_one(id=task_id, owner_id=request.user.id)
        return tasks_service.to_schema(row, schema_type=TaskSchema)

    @post("/")
    async def create_task(
        self,
        data: JSONBody[TaskCreate],
        tasks_service: NamedDependency[TaskService],
        request: Request,
    ) -> TaskSchema:
        row = await tasks_service.create({**msgspec.to_builtins(data), "owner_id": request.user.id})
        return tasks_service.to_schema(row, schema_type=TaskSchema)
```

For `sqlspec` stacks, swap `SQLAlchemyAsyncRepositoryService` for `SQLSpecAsyncService` and `sqlspec.extensions.litestar.providers.create_filter_dependencies`. See [services-and-repos.md](services-and-repos.md), [filters-and-pagination.md](filters-and-pagination.md), and [plugins.md](plugins.md).
