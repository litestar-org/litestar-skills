# SQLGlot Best Practices (v30+)

## Guardrails

- **Parse once** and reuse AST objects; pass explicit `read=` / `write=` dialects rather than relying on inference.
- **Strict error mode**: use `unsupported_level=ErrorLevel.RAISE` (or `IMMEDIATE`) on safety-critical transpilation.
- **Compiled extra**: install `sqlglot[c]` for throughput. Do not use `sqlglot[rs]` (deprecated/incompatible).
- **Typing**: use `exp.Expr`, not deprecated `Expression`.
- **Traversal**: use DFS traversal rather than direct `scope.walk` (BFS layout changed in v30+).
- **In-place mutation (`copy=False`)**: default to `copy=False` on builder mutations (`copy=True` deep-clones the tree, 5-20x slower; use `copy=True` only across thread boundaries).
- Keep heavy optimizer passes (`qualify`, `annotate_types`, full `optimize`) opt-in; do not use SQLGlot's built-in executor for hot paths.
- Install `python-dateutil` when using optimizer interval simplification.
- Prefer `SQL.ensure_expression` before importing `sqlglot` directly, and cache constant fragments at module scope.

## Core Pattern

```python
from sqlglot import ErrorLevel, parse_one, select, transpile

sql_out = transpile(
    sql,
    read="source_dialect",
    write="target_dialect",
    unsupported_level=ErrorLevel.RAISE,
)[0]

predicate = parse_one("user_id = :id", read="postgres")
query = select("*").from_("users").where(predicate, copy=False)
```
