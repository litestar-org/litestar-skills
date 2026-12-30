# Design Patterns & Gotchas

- [Batch, Upsert & `MERGE`](#batch-upsert--merge)
- [AST Safety & Tenant Injection](#ast-safety--tenant-injection)
- [Table Fixtures (`sqlspec.utils.fixtures`)](#table-fixtures-sqlspecutilsfixtures)
- [Production Gotchas](#production-gotchas)
- [ID Helpers](#id-helpers)

For `SQLSpecAsyncService` / `SQLSpecSyncService` design, see [service-patterns.md](service-patterns.md).

## Batch, Upsert & `MERGE`

```python
from sqlspec import sql

await db_session.execute_many(
    "INSERT INTO users (name, email) VALUES ($1, $2)",
    [("alice", "a@example.com"), ("bob", "b@example.com")],
)

upsert_q = (
    sql.insert("users", dialect="postgres")
    .columns("id", "name", "email", "updated_at")
    .values(id=1, name="Alice", email="a@example.com", updated_at=sql.raw("NOW()"))
    .on_conflict("id")
    .do_update(name=sql.col("name", "EXCLUDED"), email=sql.col("email", "EXCLUDED"), updated_at=sql.raw("NOW()"))
)
await db_session.execute(upsert_q.to_statement())

merge_q = (
    sql.merge(dialect="postgres")
    .into("products", alias="t")
    .using([{"id": 1, "name": "Widget"}, {"id": 2, "name": "Gadget"}], alias="src")
    .on("t.id = src.id")
    .when_matched_then_update(name=sql.col("name", "src"))
    .when_not_matched_then_insert(id=sql.col("id", "src"), name=sql.col("name", "src"))
)
```

Use `sql.upsert(table, dialect=...)` for dialect-automatic upsert (`MERGE` on PG 15+, Oracle, BigQuery, T-SQL, Db2, Teradata; `ON CONFLICT` on SQLite/DuckDB; `ON DUPLICATE KEY UPDATE` on MySQL/MariaDB).

## AST Safety & Tenant Injection

```python
from sqlglot import exp, parse_one


def sanitize_table(user_input: str) -> str:
    table = parse_one(f"SELECT * FROM {user_input}").find(exp.Table)
    if not table or not isinstance(table.this, exp.Identifier):
        raise ValueError("Invalid table name")
    return table.name


def add_tenant_guard(raw_sql: str, tenant_id: int) -> str:
    ast = parse_one(raw_sql)
    if select := ast.find(exp.Select):
        select.where(exp.column("tenant_id").eq(tenant_id), copy=False)
    return ast.sql()
```

## Table Fixtures (`sqlspec.utils.fixtures`)

Loads/exports `.json` and `.jsonl` (including `.gz`) with schema-driven coercion, sparse row normalization, topological `table_order`, `ignore_unknown_columns`, `exclude_update_columns`, `batch_size`, `resync_sequences`, and sharded export (`max_shard_bytes`, `max_rows_per_shard`). `conflict_keys` accepts a bare column name, a composite sequence, or multiple alternative unique keys `(("id",), ("email",))`.

```python
from pathlib import Path
from sqlspec.utils.fixtures import export_table_fixtures_async, load_table_fixtures_async

loaded = await load_table_fixtures_async(
    db_session,
    Path("db/fixtures"),
    table_order=["roles", "users"],
    conflict_keys={"roles": "slug", "users": (("id",), ("email",))},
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

- `export_table_fixtures_*()` returns `dict[str, int]` (row counts per table, not file paths).
- JSON strings resembling literals (`"true"`, `"[1]"`) round-trip as strings.
- On PG configs promoted to `pg_textsearch` / `paradedb` / `pgvector`, pass `statement_config=config.statement_config.replace(dialect="postgres")` to `provide_session()`.
- For composite `conflict_keys` referenced by `ON UPDATE CASCADE` FKs, list key columns in `exclude_update_columns`. Sync drivers use `*_sync`.

## Production Gotchas

- **`to_schema(..., normalize_nested=...)` asymmetry**: `driver.to_schema()` defaults `normalize_nested=True`; `sqlspec.utils.schema.to_schema()` defaults `normalize_nested=False`. Pass `normalize_nested=True` explicitly to `utils.schema.to_schema()` for nested camelCase `msgspec.Struct` models.
- **Tuple-row hydrators**: `sqlspec.utils.schema` exports `try_hydrate_tuple_row` and `try_hydrate_tuple_rows` to skip intermediate row dicts (`*_to_msgspec` aliases are deprecated in `0.77.0`).
- **Join ambiguity under filters**: wrap joined queries with overlapping column names in a derived subquery (`sql.select("*").from_(joined, alias="base").to_statement()`) before applying `SearchFilter`, `OrderByFilter`, or `create_filter_dependencies()`.
- **Mypyc driver proxies**: compiled drivers may forbid subclassing (`allow_interpreted_subclasses=False`); delegate via `__getattr__`.
- **Active `except:` blocks**: roll back and exit the `except:` block before running fallback queries.
- **AsyncPG `JSONB`**: pass `dict`/`list` or raw `bytes`, never pre-dumped JSON `str`.

## ID Helpers

```python
from sqlspec import nanoid, uuid4, uuid6, uuid7

record_id = uuid7()
public_slug = nanoid()
```
