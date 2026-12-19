# Python Style Guide

Modern Python development standards with async-first patterns.

## Core Rules

### Type Annotations

```python
# Use PEP 604 union syntax
def get_user(user_id: int) -> User | None: ...


# Avoid typing.Optional - prefer PEP 604
# Bad: from typing import Optional

# `from __future__ import annotations` is a library-author guardrail, NOT a
# consumer rule. Application code MAY use it -- canonical Litestar apps use it
# in 100+ files. Avoid it only in modules that define runtime-introspected
# types (msgspec.Struct, SQLAlchemy 2.0 `Mapped[...]`, Dishka `@provide`,
# SAQ `@task`, ADK tool registries) -- those decorators/metaclasses read
# annotations at class-creation time and need the real types, not strings.
#
# In Litestar route/controller modules using `from __future__ import annotations`,
# keep runtime-inspected handler signature imports (`Request`, `NamedDependency`,
# `FromDishka`, `FromPath`, `FromQuery`, `JSONBody`, request/response DTOs) at
# module top-level with `# noqa: TC001, TC002` (never inside `if TYPE_CHECKING:`),
# or configure `"**/controllers.py" = ["TC001", "TC002", "TC003"]` under
# `[tool.ruff.lint.per-file-ignores]`.

# Use generic syntax for collections (PEP 585)
items: list[str] = []
mapping: dict[str, int] = {}
```

### Async by Default

```python
# All I/O operations should be async
async def fetch_data(url: str) -> dict[str, object]:
    async with httpx.AsyncClient() as client:
        response = await client.get(url)
        return response.json()


# Use AsyncIterable for generators with cleanup
async def provide_session() -> AsyncIterable[AsyncSession]:
    async with AsyncSession(engine) as session:
        yield session
        await session.rollback()
```

### Docstrings

```python
def calculate_total(items: list[Item], tax_rate: float) -> Decimal:
    """Calculate the total price including tax.

    Args:
        items: List of items to calculate.
        tax_rate: Tax rate as a decimal (e.g., 0.08 for 8%).

    Returns:
        Total price with tax applied.

    Raises:
        ValueError: If tax_rate is negative.
    """
```

## Naming Conventions

| Concept | Convention | Example |
| :--- | :--- | :--- |
| Modules | `snake_case` | `user_service.py` |
| Classes | `PascalCase` | `UserService` |
| Functions | `snake_case` | `get_user_by_id` |
| Variables | `snake_case` | `current_user` |
| Constants | `SCREAMING_SNAKE_CASE` | `MAX_RETRIES` |
| Private | `_leading_underscore` | `_internal_cache` |

## Schemas and Data Classes

Prefer `msgspec.Struct` for wire schemas / DTOs in Litestar applications (match the project's stack when dataclasses or Pydantic are already in use).

```python
from dataclasses import dataclass
from uuid import UUID

import msgspec


class UserCreate(msgspec.Struct):
    """Payload for creating a new user."""

    email: str
    name: str | None = None


@dataclass
class User:
    """User domain entity."""

    id: UUID
    email: str
    name: str | None
    is_active: bool = True
```

## Exception Handling

```python
# Create specific exceptions
class UserNotFoundError(Exception):
    """Raised when a user cannot be found."""

    def __init__(self, user_id: UUID) -> None:
        self.user_id = user_id
        super().__init__(f"User not found: {user_id}")


# Catch specific exceptions, never bare except; always chain with `from exc` or `from None` (Ruff B904)
try:
    user = await get_user(user_id)
except UserNotFoundError as exc:
    raise HTTPException(status_code=404, detail=str(exc)) from exc
```

## Dependency Injection Pattern

Match the application's DI stack: Litestar built-in `Provide` + `NamedDependency[T]` for small/medium apps, or Dishka `Provider` when explicit multi-scope management is required.

```python
# Option A: Litestar built-in DI
from litestar.di import NamedDependency, Provide


async def provide_user_service(
    db_session: NamedDependency[AsyncSession],
) -> UserService:
    return UserService(session=db_session)


dependencies = {"users_service": Provide(provide_user_service)}
```

```python
# Option B: Dishka Provider
from dishka import Provider, Scope, provide


class ServiceProvider(Provider):
    """Provider for domain services."""

    @provide(scope=Scope.REQUEST)
    def provide_user_service(
        self,
        driver: AsyncDriverAdapterBase,
    ) -> UserService:
        return UserService(driver)
```

## Service Pattern

```python
class UserService:
    """Service for user operations."""

    def __init__(self, driver: AsyncDriverAdapterBase) -> None:
        self.driver = driver

    async def get_by_id(self, user_id: UUID) -> User | None:
        """Get user by ID."""
        return await self.driver.select_one_or_none(
            "SELECT id, email, name, is_active FROM users WHERE id = :id",
            {"id": user_id},
            schema_type=User,
        )

    async def create(self, data: UserCreate) -> User:
        """Create a new user."""
        return await self.driver.select_one(
            "INSERT INTO users (id, email, name) VALUES (:id, :email, :name) RETURNING id, email, name, is_active",
            {"id": uuid4(), "email": data.email, "name": data.name},
            schema_type=User,
        )
```

## Import Organization

Group imports in standard library, third-party, and local application order. When `from __future__ import annotations` and Ruff `flake8-type-checking` (`TC`) are enabled in Litestar controller/handler modules, keep runtime-inspected route signature annotations (`Request`, `NamedDependency`, `FromDishka`, `FromPath`, `FromQuery`, `JSONBody`, request/response DTOs) at module top-level with `# noqa: TC001, TC002` — never inside `if TYPE_CHECKING:`:

```python
from __future__ import annotations

from collections.abc import AsyncIterable
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

import httpx
from litestar import Request  # noqa: TC002
from litestar.di import NamedDependency  # noqa: TC002
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.users.models import User  # noqa: TC001
from app.domain.users.service import UserService  # noqa: TC001

if TYPE_CHECKING:
    from app.config import AppSettings
```

## Testing

```python
import pytest
from litestar.testing import AsyncTestClient


# Function-based tests (not class-based)
def test_user_creation() -> None:
    user = User(id=uuid4(), email="test@example.com", name=None)
    assert user.is_active is True


# Parametrized tests
@pytest.mark.parametrize(
    "email,valid",
    [
        ("test@example.com", True),
        ("invalid", False),
        ("", False),
    ],
)
def test_email_validation(email: str, valid: bool) -> None:
    assert validate_email(email) == valid


# Async tests with Litestar AsyncTestClient
@pytest.mark.anyio
async def test_fetch_user(async_client: AsyncTestClient) -> None:
    response = await async_client.get("/api/users/1")
    assert response.status_code == 200
```

## Module & Class Layout

- **Module order**: module docstring -> grouped top-level imports (stdlib, third-party, local, `if TYPE_CHECKING:`) -> `__all__` -> public classes and functions -> module-scoped private `_...` helpers only when shared across multiple public units.
- **Class order**: class attributes -> `__init__` -> properties -> public methods -> private `_...` methods strictly below public methods. Merge single-class private `_...` helpers onto their owning class rather than leaving loose module-level functions.
- **Comments**: Keep production and test Python free of inline `#` comments (excluding linter directives such as `# noqa:` or `# type: ignore`); explain *why* in Google-style docstrings.
- **Structured data & serialization**: Prefer `msgspec.Struct` (or typed dataclasses) over untyped multi-key `dict` payloads; never set `gc=False` on a `Struct` holding mutable container fields (`dict`, `list`, `set`); route JSON I/O through centralized serializer utilities (`utils/serialization.py` or `sqlspec.utils.serializers`) rather than scattered `json.dumps` / `json.loads` calls.
- **Error handling & SQL**: Never catch broad exceptions silently (`except Exception: pass`) or branch on `str(exc).lower()` when typed exception classes exist. In SQL files and query strings, avoid correlated scalar subqueries in `SELECT` lists — use `JOIN` / `LEFT JOIN` with `GROUP BY` or derived tables.

## Tooling & Configuration (`ruff`, `mypy`, `pyright`, `prek`)

- **Package & environment manager**: `uv` (`uv sync`, `uv run ...`, `uvx ...`)
- **Linter & formatter**: `ruff` (`ruff check`, `ruff format`) — never combine with `black`, `isort`, or `flake8`
- **Static type checkers**: `mypy` (strict mode) + `pyright` (strict mode)
- **Pre-commit runner**: `prek` (Rust-based drop-in replacement for `pre-commit` that executes `.pre-commit-config.yaml` hooks with zero Python bootstrap overhead: `uv tool install prek`, `prek install`, `prek run --all-files`)
- **Test runner**: `pytest` + `anyio` (see [testing.md](testing.md) and [litestar-testing](../../litestar-testing/SKILL.md))
- **Build & packaging**: `hatchling` / `uv_build` / `uv build` / PyApp (see [litestar-build](../../litestar-build/SKILL.md))
- **Workspace code-health checks**: Pair `ruff`, `mypy`, and `pyright` with any configured code-health scanner or declarative rule pack in the workspace to flag retired APIs, unsafe `gc=False` structs, bypassed serializers, and redundant wrappers on changed files.

### Canonical `pyproject.toml` Tool Configuration

Target the repository's minimum supported Python version (`py311` / `"3.11"` baseline, or `py312`+ when the project requires 3.12+):

```toml
[tool.ruff]
target-version = "py311"
line-length = 120

[tool.ruff.lint]
select = ["E", "W", "F", "I", "N", "UP", "B", "A", "S", "C4", "T20", "RET", "SIM", "ARG"]
ignore = ["S101"]

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101", "ARG", "T201", "S603", "S607"]
# When using `from __future__ import annotations` with Dishka or Litestar controllers,
# prevent flake8-type-checking (TC) from moving runtime-inspected types into TYPE_CHECKING:
"**/controllers.py" = ["TC001", "TC002", "TC003"]

[tool.ruff.format]
quote-style = "double"
indent-style = "space"

[tool.mypy]
python_version = "3.11"
strict = true
warn_return_any = true
warn_unused_configs = true
disallow_untyped_defs = true

[tool.pyright]
pythonVersion = "3.11"
typeCheckingMode = "strict"
```

## Anti-Patterns to Avoid

```python
# Bad: Using Optional
from typing import Optional


def bad(x: Optional[str]) -> Optional[int]: ...


# Good: Use union syntax
def good(x: str | None) -> int | None: ...


# Bad: Mutable default arguments
def bad(items: list[str] = []): ...


# Good: Use None and create inside
def good(items: list[str] | None = None) -> list[str]:
    return items or []


# Bad: Bare except
try:
    something()
except:
    pass

# Good: Specific exception
try:
    something()
except ValueError as e:
    logger.error("Validation failed", exc_info=e)
    raise
```

## Scripting Best Practices

For Python scripts (CLI tools, automation, etc.), apply these additional patterns.

### Environment Management

```bash
# Use uv for project management
uv sync
uv run python your_script.py

# Single-file scripts with dependencies (PEP 723)
# /// script
# dependencies = ["requests", "rich"]
# ///
uv run script.py
```

### Script Structure

```python
#!/usr/bin/env python3
"""Brief description of what the script does.

Usage:
    python script.py [options] <arguments>
"""

import argparse
import sys


def main() -> int:
    """Main entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="Input file path")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    try:
        # Main logic here
        return 0
    except Exception as e:
        sys.stderr.write(f"Error: {e}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
```

### Code Formatting

```bash
# Use ruff for formatting and linting
ruff format .
ruff check . --fix
```

### Script Anti-Patterns

```python
# Bad: Global mutable state
config = {}  # Modified by multiple functions


# Good: Pass configuration explicitly
def process(data: dict[str, object], config: Config) -> Result: ...


# Bad: Hardcoded configuration
DATABASE_URL = "postgres://localhost/db"

# Good: Environment variables or config files
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://localhost/db")

# Bad: Swallowing errors silently
try:
    risky_operation()
except Exception:
    pass  # Silent failure

# Good: Log and handle appropriately
try:
    risky_operation()
except SpecificError as e:
    logger.error("Operation failed: %s", e)
    raise
```
