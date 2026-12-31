# SQL File Loading

- [Directives & Markers](#directives--markers)
- [Static Includes & Dynamic Slots](#static-includes--dynamic-slots)
- [Declared Parameters & JSON Coercion (`0.78.0`)](#declared-parameters--json-coercion-0780)
- [Search Paths, Caching & Storage Backends](#search-paths-caching--storage-backends)

`SQLFileLoader` loads named SQL queries from local paths or storage URIs with metadata directives, sqlglot validation, and MD5 change-detection caching.

```python
from sqlspec.loader import SQLFileLoader

loader = SQLFileLoader()
loader.load_sql("./sql", "./sql/queries")
stmt = loader.get_sql("get-user-by-id")
user = await db_session.select_one(stmt, user_id, schema_type=User)
```

## Directives & Markers

| Directive / Marker | Purpose |
| --- | --- |
| `-- name: <id>` | Unique executable query name (multiple queries per file allowed) |
| `-- fragment: <id>` | Reusable fragment for `/* include: */` or `/* slot: */` |
| `-- dialect: <name>` | Source dialect for sqlglot parsing |
| `-- param: <name> <type>[?] [desc]` | Declared parameter validation (`?` or `(optional)` marks optional) |
| `-- slot: <name> = <default_sql>` | Optional default for a dynamic slot |
| `-- description:` / `-- result:` | Documentation / hint (`one`, `many`, `value`, `affected`) |
| `/* include: <name> */` | Static load-time fragment splice |
| `/* slot: <name> */` | Dynamic runtime splice via `get_sql(name, <slot>=...)` |

## Static Includes & Dynamic Slots

```sql
-- fragment: user-columns
u.id, u.name, u.email

-- name: search-users
-- dialect: postgres
-- slot: extra_where = 1=1
-- slot: order_clause = u.name ASC
SELECT /* include: user-columns */
FROM users AS u
WHERE u.active = TRUE AND /* slot: extra_where */
ORDER BY /* slot: order_clause */
```

- **Fragments**: register with `-- fragment:` or `loader.add_fragment(name, sql)`. Inspect via `has_fragment()`, `list_fragments()`, `get_fragment_text()`. Cyclic or missing includes raise `SQLFileParseError` / `SQLFragmentNotFoundError`.
- **Slots**: accept `str` (verbatim SQL), sqlglot / `sql.column(...)` expression, or `SQL` (named params only). Undeclared `/* slot: */` (or `-- slot: x` without `=`) is required. Missing/unknown slots, positional params in `SQL` slot values, or colliding param names raise `SQLSlotError`. Inspect via `loader.get_query_slots(name)` -> `tuple[SlotDeclaration, ...]`.

```python
from sqlspec import SQL

default_stmt = loader.get_sql("search-users")
role_stmt = loader.get_sql(
    "search-users", extra_where=SQL("u.role = :role", {"role": "admin"}), order_clause="u.id DESC"
)
```

## Declared Parameters & JSON Coercion (`0.78.0`)

```sql
-- name: list-teams
-- param: name str?  Optional team name filter
SELECT id, name FROM teams WHERE (:name IS NULL OR name = :name) ORDER BY id
```

- No `-- param:` lines means no declaration validation. Required declarations must be supplied; missing optional named params bind `None`.
- Declared names are cross-checked against placeholders at load time; allowlisted types validate at execution time; extra filter params are allowed.
- Pass `strict_parameter_annotations=True` to fail on malformed `-- param:` lines (otherwise warned and skipped). Introspect via `spec.get_query_parameters(name)` or `spec.get_sql(name).declared_parameters`.
- **`0.78.0` declared JSON coercion**: `ParameterStyleConfig.declared_json_coercer` plus `register_param_wrapper()` / `is_registered_json_wrapper()` in `sqlspec.core.parameters._declared`. Declared `-- param: <name> json` / `jsonb` accepts `tuple`, unwraps `TypedParameter`, recognizes native JSON/LOB wrappers (`psycopg.types.json.Json`/`Jsonb`, `psqlpy.extra_types.JSONB`, `OracleJson`, `OracleClob`, `OracleBlob`), preserves raw `str` pre-encoded JSON untouched, and coerces `dict`/`list`/`tuple`/`int`/`float`/`bool` across `psycopg`, `cockroach_psycopg`, `pg8000`, `psqlpy`, `adbc`, `oracledb`, `bigquery`, and `spanner`. `execute_many()` now forwards `declared_parameters` and validates every mapping row.

## Search Paths, Caching & Storage Backends

- Directories passed to `load_sql()` are walked recursively for `*.sql`; later paths override earlier query names.
- File cache uses MD5 checksums for change detection; clear with `loader.clear_cache()` or `loader.clear_file_cache()`.
- Load from object storage via `storage_registry.register_alias("queries", uri="s3://my-sql-queries/v2/")` then `loader.load_sql("queries/list-users.sql")` (`ObStoreBackend`, `FSSpecBackend`, or `LocalStore`).
