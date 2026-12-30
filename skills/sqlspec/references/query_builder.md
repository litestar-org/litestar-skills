# Query Builder API

- [`sql.select()` & Set/CTE/Pivot](#sqlselect--setctepivot)
- [Ordering & Projection Guardrails](#ordering--projection-guardrails)
- [DML: `insert`, `update`, `delete`, `merge`, `upsert`](#dml-insert-update-delete-merge-upsert)
- [Dialect-Aware DDL Builders](#dialect-aware-ddl-builders)
- [Windows, Null/Quantifier Predicates & Vectors](#windows-nullquantifier-predicates--vectors)
- [`StatementStack`, `.to_statement()` & `.build()`](#statementstack-to_statement--build)

Builder methods mutate in place and return `self`; never reuse one builder as multiple templates. Compose runtime filters onto `SQLFileLoader` base statements with `select(base, *filters)` or `apply_filter()`.

## `sql.select()` & Set/CTE/Pivot

| Method | Purpose | Example |
| --- | --- | --- |
| `.from_(table, alias=)` | Source table / subquery | `.from_("users", alias="u")` |
| `.join()` / `.left_join()` | INNER / LEFT JOIN | `.left_join("profiles", on="u.id = profiles.user_id")` |
| `.where()` / `.where_eq()` / `.where_neq()` | AND predicates (`None` -> `IS NULL` / `NOT ... IS NULL`) | `.where_neq("deleted_at", None)` |
| `.where_in()` / `.where_not_any()` | `IN (...)` / `NOT (col = ANY(...))` | `.where_not_any("tag", ["blocked"])` |
| `.group_by()` / `.having()` / `.distinct()` | Aggregation / dedup | `.having("COUNT(*) > 5")` |
| `.order_by(*exprs)` / `.limit()` / `.offset()` | Sorting & paging | `.order_by("u.name", "desc", "u.id", "asc")` |

Set ops: `.union()`, `.intersect()`, `.except_()`. CTEs (preserved across `SELECT`/`INSERT`/`UPDATE`/`DELETE`): `.with_cte(name, query)` or `.with_(name, query)`. Analytics: `.pivot("SUM", "revenue", "quarter", ["Q1", "Q2"])`, `.unpivot(...)`.

## Ordering & Projection Guardrails

- `.order_by()` accepts inline strings (`"created_at DESC"`), `(col, dir)` pairs (`order_by("u.name", "desc", "u.id", "asc")`), or tuples (`order_by(("u.name", "desc", "last"), ("u.id", "asc"))`).
- Leading modifiers (`order_by("desc")`) and single-list args (`order_by(["a"])`) raise `SQLBuilderError`. `SQL.order_by()` raises `SQLParsingError` on invalid item types and preserves inline `ASC` when `enable_parsing=False`. Quote or use `sql.c("desc")` for columns literally named `asc`/`desc`.
- Niladic functions (`SYSDATE`, `SYSTIMESTAMP`, `CURRENT_SCHEMA`, `CURRENT_CATALOG`, `CURDATE`, `UTC_TIMESTAMP`, etc.) parse as functions, not column names.
- `.select("DISTINCT id")` and top-level comparisons (`sql.select("a = 1")`) raise `SQLBuilderError`; use `.distinct()` and `sql.raw("a = 1")` or `CASE WHEN`.

## DML: `insert`, `update`, `delete`, `merge`, `upsert`

```python
from sqlspec import sql

ins = (
    sql.insert("users", dialect="postgres")
    .columns("id", "name", "email")
    .values(id=1, name="Alice", email="a@example.com")
    .on_conflict("id")
    .do_update(name=sql.col("name", "EXCLUDED"), email=sql.col("email", "EXCLUDED"))
)
upd = (
    sql.update("accounts")
    .with_cte("stale_ids", sql.select("id").from_("accounts").where_eq("active", False))
    .set(status="archived")
    .from_("stale_ids")
    .where("accounts.id = stale_ids.id")
)
mrg = (
    sql.merge("target_table", dialect="postgres")
    .using(source_data, alias="src")
    .on("target_table.id = src.id")
    .when_matched_then_update(name=sql.col("name", "src"), updated_at=sql.var("CURRENT_TIMESTAMP"))
    .when_not_matched_then_insert(id=sql.col("id", "src"), name=sql.col("name", "src"))
)
```

- Always use `sql.col("col", "src")` / `sql.c.col` for column refs and `sql.var(...)` / `sql.raw(...)` for SQL tokens/functions inside `on_conflict().do_update()` and `merge()`; plain strings bind as literals.
- `sql.merge_` is a no-argument property shorthand — never call it as a function.
- `sql.func(name, *args, dialect=...)` builds dialect-aware function calls. `from_()`, `join()`, and `into()` validate identifiers (`SQLBuilderError`).
- `sql.upsert(table, dialect=...)` emits `MERGE` (PG 15+, Oracle, BigQuery, T-SQL, Db2 via `SYSIBM.SYSDUMMY1`, Teradata), `ON CONFLICT` (SQLite, DuckDB), or `ON DUPLICATE KEY UPDATE` (MySQL/MariaDB). On Oracle, `JSON_TABLE` sizes strings by UTF-8 byte length (`> 4000` -> `CLOB`, else `VARCHAR2(4000)`).
- `sql.insert(...).from_select(...)` and `sql.delete().from_(...).where_eq(...).returning(...)` are supported.

## Dialect-Aware DDL Builders

```python
ddl = (
    sql.create_table("users", dialect="postgres")
    .if_not_exists()
    .column("id", "UUID", primary_key=True)
    .column("email", "TEXT", not_null=True, unique=True)
    .column("created_at", "TIMESTAMPTZ", default="CURRENT_TIMESTAMP", not_null=True)
)
```

Also `sql.alter_table()`, `sql.drop_table()`, preserving quoted/schema-qualified identifiers (`"app_schema"."Users"`). `sqlspec.builder.CreateTable` / `CreateIndex` expose `from_metadata`, `from_arrow_schema`, `from_records`, and `compile_table_ddl_results`.

## Windows, Null/Quantifier Predicates & Vectors

```python
distance = sql.column("embedding").vector_distance([0.1, 0.2, 0.3], metric="cosine")
query = (
    sql.select(
        "id",
        sql.row_number(partition_by="department", order_by="salary DESC").as_("rank"),
        sql.sum_over("salary", partition_by="department").as_("dept_total"),
        sql.lag("salary", partition_by="department", order_by="hire_date").as_("prev_salary"),
    )
    .from_("employees")
    .where(sql.column("department").any_(["eng", "product"]))
    .where(sql.not_any_("status", ["suspended", "terminated"]))
    .where(distance < 0.3)
    .order_by(sql.column("salary").desc(nulls="last"))
)
```

- `where_eq(col, None)` / `where_neq(col, None)` emit `IS NULL` / `NOT ... IS NULL`.
- `sql.exists_(subq)`, `sql.any_(subq)`, `sql.all_(subq)`, and `sql.not_any_(col, subq)` merge subquery parameters into the outer query.
- Use `.where_in(col, values)` instead of `.where(sql.in_(...))` (which raises `SQLBuilderError`).
- `vector_distance()` supports `"cosine"`, `"euclidean"`, `"inner_product"`, `"euclidean_squared"`.

## `StatementStack`, `.to_statement()` & `.build()`

```python
from sqlspec import StatementStack

stack = (
    StatementStack()
    .push_execute("INSERT INTO audit_log (action) VALUES ($1)", "user_created")
    .push_execute_many("INSERT INTO user_roles (user_id, role) VALUES ($1, $2)", [(1, "admin"), (1, "member")])
    .push_execute_script("ANALYZE users;")
)
results = await db_session.execute_stack(stack)
stmt = query.to_statement()
built = query.build(dialect="postgres")
```

Execute `query` or `query.to_statement()`. `build()` returns a `BuiltQuery` (`.sql`, `.parameters`) for inspection; never execute interpolated `to_sql(show_parameters=True)` output.
