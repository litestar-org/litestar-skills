# Database Adapter Documentation

- [Adapter Documentation Structure](#adapter-documentation-structure)
- [Per-Driver Guide Sections](#per-driver-guide-sections)
- [Curated Reference Templates](#curated-reference-templates)

Standard structure for multi-driver database libraries (`sqlspec`, `advanced-alchemy`, `pytest-databases`) across **Zensical** and **Sphinx**.

## Adapter Documentation Structure

1. **Central Capability Matrix (`docs/databases/index.{md,rst}`)**: compares every adapter (`Adapter`, `Driver Package`, `Sync / Async`, `Parameter Style`, `Native Pool`, `Arrow / Bulk Ingest`, `Extension Stores`), with peer engines flat in the left sidebar.
2. **Per-Driver Guide (`docs/databases/<engine>/<adapter>.{md,rst}`)**: `<= 10` viewports (`~80-140` lines), driver-specific concerns only.
3. **Own-Symbols-Only API Reference (`docs/reference/adapters/<adapter>.{md,rst}`)**: documents only `*Config`, `*ConnectionParams`, `*PoolParams`, `*DriverFeatures`, `*Driver`, and `*ExceptionHandler`; links to `SyncDriverAdapterBase` / `AsyncDriverAdapterBase` for inherited methods.

## Per-Driver Guide Sections

1. Installation tabs (`uv`, `pip`, `pdm`, `poetry`) and compact metadata table.
2. Quickstart snippet included from `docs/examples/databases/<adapter>/connect.py`.
3. Primary `connection_config` / `pool_config` keys linking to the API Reference.
4. Type mapping and dialect notes (`JSONB`, `VECTOR`, pooling, `MERGE`/`RETURNING`, TLS/wallet).
5. See Also links to the Capability Matrix, Core Configuration, and API Reference.

## Curated Reference Templates

### Zensical (`docs/reference/adapters/asyncpg.md`)

````markdown
# AsyncPG API Reference

```python
from sqlspec.adapters.asyncpg import AsyncpgConfig, AsyncpgDriver
```

Inherited execution methods live on [`AsyncDriverAdapterBase`](../driver/async.md).

## Configuration and Parameter Types

::: sqlspec.adapters.asyncpg.AsyncpgConfig
    options:
      members: [provide_connection, provide_session, provide_pool, create_pool, close_pool]

::: sqlspec.adapters.asyncpg.config.AsyncpgPoolConfig

::: sqlspec.adapters.asyncpg.config.AsyncpgConnectionConfig

## Driver and Exception Handling

::: sqlspec.adapters.asyncpg.AsyncpgDriver
    options:
      inherited_members: false
      show_bases: true
      members: [dialect, data_dictionary]

::: sqlspec.adapters.asyncpg.driver.AsyncpgExceptionHandler
````

### Sphinx (`docs/reference/adapters/asyncpg.rst`)

```rst
AsyncPG API Reference
=====================

.. code-block:: python

    from sqlspec.adapters.asyncpg import AsyncpgConfig, AsyncpgDriver

Inherited execution methods live on :class:`~sqlspec.driver.AsyncDriverAdapterBase`.

Configuration & Parameter Types
-------------------------------

.. autoclass:: sqlspec.adapters.asyncpg.AsyncpgConfig
    :members: provide_connection, provide_session, provide_pool, create_pool, close_pool
    :no-inherited-members:
    :show-inheritance:

.. autoclass:: sqlspec.adapters.asyncpg.config.AsyncpgPoolConfig
    :members:
    :no-inherited-members:

.. autoclass:: sqlspec.adapters.asyncpg.config.AsyncpgConnectionConfig
    :members:
    :no-inherited-members:

Driver & Exception Handling
---------------------------

.. autoclass:: sqlspec.adapters.asyncpg.AsyncpgDriver
    :members: dialect, data_dictionary
    :no-inherited-members:
    :show-inheritance:

.. autoclass:: sqlspec.adapters.asyncpg.driver.AsyncpgExceptionHandler
    :members:
    :no-inherited-members:
```
