# Testing Guide

Testing patterns for Python (pytest) and TypeScript (Vitest).

## Python Testing (pytest)

### Python — Basic Test Structure

```python
import pytest


# Function-based tests (preferred over class-based)
def test_addition() -> None:
    assert 1 + 1 == 2


def test_division_by_zero() -> None:
    with pytest.raises(ZeroDivisionError):
        _ = 1 / 0


# Parametrized tests
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("hello", 5),
        ("", 0),
        ("world", 5),
    ],
)
def test_string_length(value: str, expected: int) -> None:
    assert len(value) == expected
```

### Python — Async Tests

```python
import pytest
from litestar.testing import AsyncTestClient


@pytest.mark.anyio
async def test_async_endpoint(async_client: AsyncTestClient) -> None:
    response = await async_client.get("/api/items")
    assert response.status_code == 200
    assert isinstance(response.json(), list)
```

### Python — Fixtures & Mocking

- Always enter `AsyncTestClient` (`async with`) or `TestClient` (`with`) inside the fixture so Litestar's `LifeSpanHandler` runs `on_startup` / `on_shutdown` and `lifespan` context managers. See [litestar-testing](../../litestar-testing/SKILL.md) for canonical client, Dishka container, `RequestFactory`, WebSocket, session, and `subprocess_async_client` fixtures.
- Prefer overriding DI providers (`Provide` or Dishka `Provider`) over `unittest.mock.patch` for Litestar route/service dependencies.
- Test through public behavioral seams (HTTP routes, public service methods, real SQL/queue state) and follow the test-double ladder: (1) real implementation (`AsyncTestClient`, in-memory SQLite/DuckDB), (2) first-party fake or ephemeral container (`InMemoryBackend`, `InMemoryQueueBackend`, `ImmediateExecutionBackend`, `InMemorySecurityBackend`, `FakeOAuthHTTPTransport`, `MockModelClient`, `StaticTokenVerifier`, `SQLAlchemyAsyncMockRepository`, `pytest-databases`), (3) narrow owned stub implementing the public protocol, (4) constrained `spec`/`autospec` mock only as a last resort.
- Never write mock-echo tests that only assert a `MagicMock` / `AsyncMock` returned the value the test itself configured, and avoid coupling assertions to private `_` helpers.
- Use `@pytest.mark.parametrize` and parameterized `@pytest.fixture(params=...)` instead of `for` loops inside test functions so every case reports independently on failure.

```python
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
async def db_session(engine) -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSession(engine) as session:
        yield session
        await session.rollback()
```

### Python — HTTP Testing with Litestar

See [litestar-testing](../../litestar-testing/SKILL.md) for `create_async_test_client`, `create_test_client`, `RequestFactory`, `websocket_connect` (`WebSocketTestSession`), `set_session_data` / `get_session_data`, and `subprocess_async_client`.

```python
import pytest
from litestar.testing import AsyncTestClient


@pytest.mark.anyio
async def test_get_items(async_client: AsyncTestClient) -> None:
    response = await async_client.get("/items")
    assert response.status_code == 200


@pytest.mark.anyio
async def test_create_item(async_client: AsyncTestClient) -> None:
    response = await async_client.post("/items", json={"name": "Test"})
    assert response.status_code == 201
    assert response.json()["name"] == "Test"
```

### Python — Coverage

```bash
# Run with coverage
pytest --cov=src --cov-report=html

# Fail if coverage below threshold
pytest --cov=src --cov-fail-under=90
```

---

## TypeScript Testing (Vitest)

### TypeScript — Basic Test Structure

```typescript
import { describe, it, expect, beforeEach, afterEach } from 'vitest';

describe('Calculator', () => {
  let calc: Calculator;

  beforeEach(() => {
    calc = new Calculator();
  });

  it('should add numbers', () => {
    expect(calc.add(1, 2)).toBe(3);
  });

  it('should throw on division by zero', () => {
    expect(() => calc.divide(1, 0)).toThrow('Division by zero');
  });
});
```

### TypeScript — Async Tests

```typescript
import { describe, it, expect, vi } from 'vitest';

describe('API', () => {
  it('should fetch users', async () => {
    const users = await fetchUsers();
    expect(users).toHaveLength(3);
  });

  it('should handle errors', async () => {
    await expect(fetchInvalidEndpoint()).rejects.toThrow();
  });
});
```

### TypeScript — Mocking

```typescript
import { vi, describe, it, expect, beforeEach } from 'vitest';

// Mock a module
vi.mock('./api', () => ({
  fetchUsers: vi.fn(() => Promise.resolve([{ id: 1 }])),
}));

// Mock specific function
const mockFetch = vi.fn();

describe('with mocks', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('should call API', async () => {
    mockFetch.mockResolvedValue({ data: [] });

    await doSomething(mockFetch);

    expect(mockFetch).toHaveBeenCalledWith('/api/items');
  });
});

// Spy on existing function
const spy = vi.spyOn(console, 'log');
```

### TypeScript — Testing React Components

```typescript
import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';

describe('Button', () => {
  it('should render with text', () => {
    render(<Button>Click me</Button>);
    expect(screen.getByRole('button')).toHaveTextContent('Click me');
  });

  it('should call onClick', async () => {
    const onClick = vi.fn();
    render(<Button onClick={onClick}>Click</Button>);

    await fireEvent.click(screen.getByRole('button'));

    expect(onClick).toHaveBeenCalled();
  });
});
```

### TypeScript — Testing Vue Components

```typescript
import { mount } from '@vue/test-utils';
import { describe, it, expect } from 'vitest';

describe('Counter', () => {
  it('should increment', async () => {
    const wrapper = mount(Counter);

    await wrapper.find('button').trigger('click');

    expect(wrapper.find('.count').text()).toBe('1');
  });
});
```

### TypeScript — Vitest Configuration and `jest-dom` Setup

Import `@testing-library/jest-dom/vitest` in a dedicated `tests/setup.ts` file wired via `setupFiles`, and declare its ambient matchers in `tests/vitest.d.ts` (with `"node"` included in `tsconfig.test.json` `types` when tests reference `process` or Node paths). Never run `litestar assets generate-types` in parallel with `vitest` — generate types first so `vitest` reads a complete `generated/` tree.

```typescript
// tests/setup.ts
import '@testing-library/jest-dom/vitest';
```

```typescript
// tests/vitest.d.ts
import '@testing-library/jest-dom/vitest';
```

```typescript
// vitest.config.ts
import { defineConfig } from 'vitest/config';

export default defineConfig({
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: ['./tests/setup.ts'],
    coverage: {
      provider: 'v8',
      reporter: ['text', 'html'],
      thresholds: {
        lines: 90,
      },
    },
  },
});
```

## Best Practices

### Python best practices

- Use function-based tests (not class-based)
- Use `@pytest.mark.anyio` for async tests (with an `anyio_backend` fixture scoped to match async fixtures)
- Use `@pytest.mark.parametrize` and parameterized fixtures instead of `for` loops inside test bodies
- Avoid mock-echo tests; prefer DI overrides and real containers (`pytest-databases`)
- Target 90%+ coverage on modified modules

### TypeScript best practices

- Use `describe` for grouping related tests and `beforeEach` to reset state
- Register `@testing-library/jest-dom/vitest` via `setupFiles` and `tests/vitest.d.ts`
- Run `generate-types` sequentially before `vitest` in CI and local scripts
- Prefer user-centric Testing Library queries (`getByRole`, `getByText`)

## Test Organization

```text
tests/
├── unit/               # Unit tests
│   ├── services/
│   └── utils/
├── integration/        # Integration tests
│   ├── api/
│   └── database/
├── e2e/                # End-to-end tests
├── fixtures/           # Shared fixtures
└── conftest.py         # pytest configuration
```
