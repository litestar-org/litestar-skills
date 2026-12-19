# SQLSpec Design Patterns

## Service Layer Pattern

`SQLSpecAsyncService` ships upstream in `sqlspec.service`. Use it as the base class for app services that wrap an async driver with helpers like `paginate`, `get_one`, `exists`, and `begin_transaction`.

```python
from sqlspec.core.filters import LimitOffsetFilter, OffsetPagination
from sqlspec.service import SQLSpecAsyncService


class UserService(SQLSpecAsyncService):
    async def list_users(self, page: int = 1, page_size: int = 20) -> OffsetPagination[User]:
        return await self.paginate(
            "SELECT * FROM users ORDER BY created_at DESC",
            LimitOffsetFilter(limit=page_size, offset=page_size * (page - 1)),
            schema_type=User,
        )

    async def get_user(self, user_id: str) -> User:
        return await self.get_one(
            "SELECT * FROM users WHERE id = $1",
            user_id,
            schema_type=User,
        )

    async def user_exists(self, email: str) -> bool:
        return await self.exists(
            "SELECT 1 FROM users WHERE email = $1",
            email,
        )

    async def transfer_funds(self, from_id: str, to_id: str, amount: float) -> None:
        async with self.begin_transaction() as tx:
            await tx.execute(
                "UPDATE accounts SET balance = balance - $1 WHERE id = $2",
                amount,
                from_id,
            )
            await tx.execute(
                "UPDATE accounts SET balance = balance + $1 WHERE id = $2",
                amount,
                to_id,
            )
```

### Key Service Methods

| Method | Returns | Description |
| --- | --- | --- |
| `paginate()` | `OffsetPagination[T]` | Paginated query with total count |
| `get_one()` | `T` | Single row or raise `NotFoundError` |
| `exists()` | `bool` | Check if any row matches |
| `begin_transaction()` | context manager | Explicit transaction scope |

---

## Batch Operations

### execute_many with Tuples

For bulk inserts and updates, pass parameters as a list of tuples:

```python
users = [
    ("alice", "alice@example.com"),
    ("bob", "bob@example.com"),
    ("carol", "carol@example.com"),
]

result = await db_session.execute_many(
    "INSERT INTO users (name, email) VALUES ($1, $2)",
    users,
)
print(f"Inserted {result.rows_affected} rows")
```

### Batch with Dicts

```python
users = [
    {"name": "alice", "email": "alice@example.com"},
    {"name": "bob", "email": "bob@example.com"},
]

result = await db_session.execute_many(
    "INSERT INTO users (name, email) VALUES (:name, :email)",
    users,
)
```

---

## Upsert with on_conflict

Use the query builder for INSERT ... ON CONFLICT:

```python
from sqlspec import sql

query = (
    sql.insert("users", dialect="postgres")
    .columns("id", "name", "email", "updated_at")
    .values(id=1, name="Alice", email="alice@example.com", updated_at=sql.raw("NOW()"))
    .on_conflict("id")
    .do_update(
        name=sql.col("name", "EXCLUDED"),
        email=sql.col("email", "EXCLUDED"),
        updated_at=sql.raw("NOW()"),
    )
)

stmt = query.to_statement()
await db_session.execute(stmt)
```

---

## Complex SELECT with GROUP BY

```python
from sqlspec import sql

query = (
    sql.select("department", "COUNT(*) AS headcount", "AVG(salary) AS avg_salary")
    .from_("employees")
    .join("departments", on="employees.dept_id = departments.id")
    .where("employees.active = true")
    .group_by("department")
    .having("COUNT(*) > 5")
    .order_by("headcount DESC")
    .limit(10)
)

stmt = query.to_statement()
rows = await db_session.select(stmt, schema_type=DeptSummary)
```

---

## MERGE Statement Builder

### High Performance Upsert

Use `sql.merge(dialect=...)` only for dialects that implement `MERGE`, including PostgreSQL 15+, Oracle, BigQuery, SQL Server (T-SQL), and IBM Db2. Use `INSERT ... ON CONFLICT` or the dialect-specific duplicate-key API for SQLite, DuckDB, and MySQL, or `sql.upsert(table, dialect=...)` to select the dialect-appropriate form automatically.

```python
from sqlspec import sql

query = (
    sql.merge(dialect="postgres")
    .into("products", alias="t")
    .using({"id": 1, "name": "Widget"}, alias="src")
    .on("t.id = src.id")
    .when_matched_then_update(name=sql.col("name", "src"))
    .when_not_matched_then_insert(id=sql.col("id", "src"), name=sql.col("name", "src"))
)
```

### Bulk Merge Upsert

For 100+ rows, pass a list of dicts:

```python
products = [{"id": 1, "name": "Widget"}, {"id": 2, "name": "Gadget"}]

query = (
    sql.merge(dialect="postgres")
    .into("products", alias="t")
    .using(products, alias="src")
    .on("t.id = src.id")
    .when_matched_then_update(name=sql.col("name", "src"))
    .when_not_matched_then_insert(id=sql.col("id", "src"), name=sql.col("name", "src"))
)
```

---

## Security Patterns

### Injection Prevention

Wrap user-supplied identifiers using `parse_one` for AST validation before use:

```python
from sqlglot import parse_one, exp


def sanitize_table(user_input: str) -> str:
    parsed = parse_one(f"SELECT * FROM {user_input}")
    table = parsed.find(exp.Table)
    if not table or not isinstance(table.this, exp.Identifier):
        raise ValueError("Invalid table name")
    return table.name
```

---

## AST Manipulation Patterns

### Tenant Filter Injection

Programmatically enforce multi-tenancy by injecting WHERE clauses into the AST:

```python
from sqlglot import parse_one, exp


def add_tenant_guard(raw_sql: str, tenant_id: int) -> str:
    ast = parse_one(raw_sql)
    if select := ast.find(exp.Select):
        select.where(exp.column("tenant_id").eq(tenant_id), copy=False)
    return ast.sql()
```

### Dynamic Column Selection

```python
from sqlglot import parse_one, exp, select


def build_projection(columns: list[str], table: str) -> str:
    query = select(*[exp.column(c) for c in columns]).from_(table)
    return query.sql()
```

---

## Table Fixtures (`sqlspec.utils.fixtures`)

Load and export per-table `.json` or `.jsonl` (including `.gz`) fixtures with automatic schema-driven type coercion, sparse row normalization, topological `table_order`, `conflict_keys` upserts (accepting a bare column name, a sequence of column names for one composite key, or a sequence of alternative unique key sequences such as `(("id",), ("scope_id", "rule_key"))`), `ignore_unknown_columns=True` for evolved schemas, `exclude_update_columns` to preserve immutable or referenced key columns (such as `["created_at"]`) on conflict updates, `batch_size`, and identity sequence resynchronization (`resync_sequences=True`). Multi-key `conflict_keys` execute via dialect-native `MERGE` (PostgreSQL 15+, DuckDB 1.4+, Oracle, MSSQL, Db2, BigQuery, Snowflake), chained `ON CONFLICT` clauses (SQLite 3.35+), or `ON DUPLICATE KEY UPDATE` (MySQL/MariaDB). Exported JSON strings that look like JSON literals (such as `"true"` or `"[1]"`) round-trip as strings rather than being coerced to booleans or arrays:

```python
from pathlib import Path
from sqlspec.utils.fixtures import export_table_fixtures_async, load_table_fixtures_async

loaded_counts = await load_table_fixtures_async(
    db_session,
    Path("db/fixtures"),
    table_order=["roles", "users", "order_items"],
    conflict_keys={
        "roles": "slug",
        "users": (("id",), ("email",)),
        "order_items": ["order_id", "line_no"],
    },
    ignore_unknown_columns=True,
    exclude_update_columns=["created_at"],
    resync_sequences=True,
)

exported_counts: dict[str, int] = await export_table_fixtures_async(
    db_session,
    Path("db/fixtures/snapshots"),
    tables=["roles", "users"],
    jsonl=True,
    compress=True,
    max_shard_bytes=5_000_000,
    max_rows_per_shard=50_000,
)
```

`export_table_fixtures_async()` and `export_table_fixtures_sync()` return `dict[str, int]` mapping each table name to its exported row count (not file paths). Use `max_shard_bytes` and `max_rows_per_shard` to split large exports into numbered shards. When loading or exporting JSONL fixtures on a PostgreSQL config promoted to `"pg_textsearch"`, `"paradedb"`, or `"pgvector"`, pass `statement_config=config.statement_config.replace(dialect="postgres")` to `config.provide_session(...)` to keep fixture DDL/DML on standard PostgreSQL syntax. With composite `conflict_keys` on tables referenced by `ON UPDATE CASCADE` foreign keys, list key columns in `exclude_update_columns` so `DO UPDATE SET` updates only non-key attributes. Synchronous drivers use `load_table_fixtures_sync()` and `export_table_fixtures_sync()`.

---

## Production Edge Cases & Gotchas

### `to_schema(..., normalize_nested=...)` Asymmetry

`driver.to_schema(data, schema_type=Parent, normalize_nested=True)` defaults `normalize_nested=True`, whereas `sqlspec.utils.schema.to_schema(data, schema_type=Parent, normalize_nested=False)` defaults `normalize_nested=False`. Pass `normalize_nested=True` explicitly to `utils.schema.to_schema()` when mapping snake_case DB dicts into nested `msgspec.Struct` models with `rename="camel"`.

```python
from sqlspec.utils.schema import to_schema

model = to_schema(row_dict, schema_type=ParentStruct, normalize_nested=True)
```

For hot paths that already hold raw tuple rows plus column names, `sqlspec.utils.schema` also exports compiled tuple-row hydrators (`try_hydrate_tuple_rows`, `try_hydrate_tuple_row`, `try_hydrate_tuple_rows_to_msgspec`, `try_hydrate_tuple_row_to_msgspec`) that construct schema objects without building intermediate row dicts.

### `create_filter_dependencies` / `SearchFilter` Join Ambiguity

When a joined base query selects tables that share column names (`id`, `name`, `created_at`), applying `SearchFilter`, `OrderByFilter`, or `create_filter_dependencies()` directly produces unqualified column predicates that raise `AmbiguousColumn` errors. Wrap the joined query in a derived subquery before filtering:

```python
from sqlspec import sql
from sqlspec.core.filters import SearchFilter, apply_filter

joined = (
    sql.select("u.id", "u.name", "o.status").from_("users", alias="u").join("orders", on="u.id = o.user_id", alias="o")
)
wrapped = sql.select("*", dialect="postgres").from_(joined, alias="base").to_statement()
filtered = apply_filter(wrapped, SearchFilter(field_name="name", value="ada"))
```

### Mypyc Driver Proxies & Active `except:` Blocks

- **Delegating proxy**: Compiled drivers may set `@mypyc_attr(allow_interpreted_subclasses=False)`. Wrap a driver with a plain Python proxy class that forwards via `__getattr__` instead of subclassing the driver directly.
- **Never query inside active `except:` blocks**: Save the error, roll back any failed transaction, and exit the `except:` block before executing fallback queries. Querying while an exception is active risks aborted-transaction errors and `sys.exc_info()` interference across compiled `__exit__` / `__aexit__` handlers.

### AsyncPG Native `JSONB` Payloads

With `enable_json_codecs=True` (default on `AsyncpgConfig`), pass Python objects (`dict`, `list`) or raw JSON `bytes` (`b'{"k":1}'`). Passing a pre-dumped JSON `str` double-encodes it as a JSON string literal (`"{\"k\":1}"`).

---

## ID Generation Helpers (`uuid4`, `uuid6`, `uuid7`, `nanoid`)

Top-level `sqlspec` (and `sqlspec.utils.uuids`) exports fast, dependency-consistent ID generators (`uuid7` for time-ordered UUID primary keys, `uuid4`, `uuid6`, and `nanoid`):

```python
from sqlspec import nanoid, uuid7

record_id = uuid7()
public_slug = nanoid()
```
