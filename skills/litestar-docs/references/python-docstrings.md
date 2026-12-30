# Python Docstrings and API Hygiene

- [Core Google-Style Rules](#core-google-style-rules)
- [Inline Field Docstrings](#inline-field-docstrings)
- [Type Aliases and Constant Values](#type-aliases-and-constant-values)
- [Compact Parameter Tables in Zensical](#compact-parameter-tables-in-zensical)
- [Automated Docstring Scanner](#automated-docstring-scanner)

Google-style docstring and inline attribute rules compatible with both **Sphinx Autodoc + Napoleon** and **Zensical `mkdocstrings` (Griffe AST)**.

## Core Google-Style Rules

1. Omit types in `Args:` and `Returns:` when PEP 484/604 annotations exist on the signature (avoids drift and duplicate rendering).
2. Never attach docstrings to `@typing.overload` stubs — put one complete docstring on the concrete implementation.
3. Never leak internal compiler/runtime notes (`mypyc`, `compiled C extension`, `PyCapsule`, `use_mypyc`, `Cython`, `Sentinel.UNSET`) into public docstrings.

```python
from typing import overload


@overload
def fetch_value(key: str) -> str: ...


@overload
def fetch_value(key: str, default: int) -> str | int: ...


def fetch_value(key: str, default: int | None = None) -> str | int | None:
    """Fetch a configuration value by key.

    Args:
        key: Configuration lookup key.
        default: Fallback value returned when ``key`` is absent.

    Returns:
        Resolved value or ``default``.
    """
    return default
```

## Inline Field Docstrings

Class-level `Attributes:` blocks cause Sphinx `autoclass` to render zero fields on `TypedDict` and `msgspec.Struct`, while duplicating entries in Griffe when paired with inline docstrings. Put a 1-sentence PEP 257 docstring directly beneath every public field:

```python
from typing import NotRequired, TypedDict


class AsyncpgPoolParams(TypedDict, total=False):
    """Pool configuration parameters for AsyncPG."""

    min_size: NotRequired[int]
    """Minimum number of connections maintained in the pool."""

    max_size: NotRequired[int]
    """Maximum number of connections allowed in the pool."""
```

```python
import msgspec


class DatabaseConfig(msgspec.Struct, frozen=True, gc=False):
    """Database runtime configuration."""

    dsn: str
    """Database connection string."""

    timeout: float = 30.0
    """Query timeout in seconds."""
```

For fields inherited from private `_Base*` definitions, document fields inline on `_Base*` and enable `inherited_members: true` (Zensical) or `:inherited-members:` (Sphinx) on that public class directive only.

## Type Aliases and Constant Values

- In Python 3.12+, declare aliases with `type Alias = A | B` and use Sphinx 9 `.. autotype::` (or `.. py:type::`) to avoid `types.UnionType.__doc__` leaking `"Represent a PEP 604 union type..."`.
- Pass `:no-value:` in Sphinx or `show_source: false` in Griffe on large constant dictionaries (`SQLSTATE_MAP`, `DEFAULT_CONFIG`).

## Compact Parameter Tables in Zensical

Default `mkdocstrings-python` renders every field as an `<h4>` card, pushing 60-field configs past `200 KB`. Match the repo's approach:

- **`griffe-fieldz`**: add to `[dependency-groups] doc` and `extensions = ["griffe_fieldz"]` under `[project.plugins.mkdocstrings.handlers.python.options]`.
- **Custom Jinja templates**: `tools/docs/templates/python/material/{children,attribute}.html.jinja` rendering a 3-column table (`Parameter | Type | Description`). Watch HTML size when external `objects.inv` inventories auto-link `str`/`int`/`None`.
- **AST-only config tables**: run `tools/docs/generate_config_tables.py` (`ast.parse`, zero driver imports) to update `<!-- GENERATED:START config-table:<ClassName> -->` blocks.

## Automated Docstring Scanner

```bash
uv run python -m tools.docs.scan_public_docstrings --check-leaks --check-overloads --check-typeddicts <package_name>
```

Fails on compiler leak strings, `@overload` docstrings, or missing inline `TypedDict` / `msgspec.Struct` field docstrings.
