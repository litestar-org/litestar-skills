---
name: litestar-docs
description: "Configure Zensical or Sphinx docs for Litestar ecosystem packages. Use when editing zensical.toml, docs/conf.py, Shibuya, mkdocstrings, or Griffe in Litestar repos. Don't use for unrelated Sphinx sites or OpenAPI route schemas."
license: MIT
user-invocable: false
disable-slash-command: true
---

# Litestar Documentation Architecture

Build and maintain Litestar ecosystem documentation sites across **Sphinx** (`docs/conf.py`, `shibuya` or `litestar-sphinx-theme`) and **Zensical** (`zensical.toml`, `mkdocstrings-python` / Griffe).

## Rules

- Match the repository's existing engine (`docs/conf.py` vs `zensical.toml`); never mix both configs or run `numpydoc` / `sphinx_autodoc_typehints` alongside `sphinx.ext.napoleon` (double-parses docstrings and duplicates union types).
- Enforce a `68-75ch` (`46rem`) reading column and keep left navigation and right-hand `"On this page"` sidebars visible on desktop. Never hide `.sy-rside` (Shibuya), `.bd-sidebar-secondary` (`litestar-sphinx-theme`), or `.md-sidebar--secondary` (Zensical).
- Cap guide pages at `<= 12` viewports (`~80-200` lines) and Reference pages at `<= 120 KB` built HTML with `<= 14` TOC items. Disable inherited members on leaf classes (`inherited_members: false` / `:no-inherited-members:`) and show base classes (`show_bases: true` / `:show-inheritance:`).
- Never place `:no-index:` on primary `.. automodule::` directives in Sphinx — it strips HTML `id` anchors and breaks `:class:` cross-references.
- Document every public `TypedDict` and `msgspec.Struct` field with an inline PEP 257 docstring directly beneath the field (no duplicate class-level `Attributes:` blocks). Never attach docstrings to `@overload` stubs or leak internal compiler notes (`mypyc`, `PyCapsule`, `Sentinel.UNSET`).
- In Zensical, set `exclude_docs` as a multiline TOML string (never an array), avoid `mkdocs-click` on Click `>= 8.3` (use `tools/docs/generate_cli_docs.py`), and never map `"path/foo.md" = "path/foo/index.md"` in `redirect_maps` when `use_directory_urls = true` (self-redirect loop).
- Toggle Zensical light/dark hero banners with `body:not([data-md-color-scheme="slate"])` / `[data-md-color-scheme="slate"]` CSS selectors rather than `<picture>` OS media queries or `:root` selectors, because Zensical flips `data-md-color-scheme` on `<body>`.
- Keep H2/H3 headings unnumbered and free of inline code spans, reserve bordered code pills for clickable links (`a > code`), keep tab labels short (`white-space: nowrap`), and never write escaped pipes inside backticked code in Markdown tables.
- Put runnable tutorial scripts in `docs/examples/**/*.py` with `main()` and execute them in `pytest`; include them via `.. literalinclude::` (Sphinx) or `--8<--` with `check_paths = true` (Zensical).
- Run `tools/docs/scan_public_docstrings.py --check-leaks --check-overloads --check-typeddicts <pkg>` before `sphinx-build -b html -W --keep-going docs site` or `zensical build --clean --strict`, and verify `objects.inv` exists and is non-empty.

## Minimal Zensical Reference Example

````markdown
# AsyncPG API Reference

```python
from sqlspec.adapters.asyncpg import AsyncpgConfig, AsyncpgDriver
```

Inherited execution methods live on [`AsyncDriverAdapterBase`](../driver/async.md).

## Configuration

::: sqlspec.adapters.asyncpg.AsyncpgConfig
    options:
      members: [provide_connection, provide_session, provide_pool, create_pool, close_pool]

## Driver

::: sqlspec.adapters.asyncpg.AsyncpgDriver
    options:
      inherited_members: false
      show_bases: true
      members: [dialect, data_dictionary]
````

## References

| File | Read when |
| --- | --- |
| [references/sphinx-architecture.md](references/sphinx-architecture.md) | Configuring `docs/conf.py`, `shibuya`, `litestar-sphinx-theme`, `autodoc`, `napoleon`, or `custom.css` |
| [references/zensical-architecture.md](references/zensical-architecture.md) | Configuring `zensical.toml`, `mkdocstrings-python`, `griffe-fieldz`, `extra.css`, `postbuild.py`, or artifact checks |
| [references/information-architecture.md](references/information-architecture.md) | Structuring tabs, page budgets, WCAG AAA contrast tokens, hero banners, or package-manager tabs |
| [references/python-docstrings.md](references/python-docstrings.md) | Writing Google docstrings, inline `TypedDict` / `msgspec.Struct` field docs, or running the AST scanner |
| [references/database-adapters.md](references/database-adapters.md) | Documenting multi-driver database capability matrices and own-symbols-only adapter references |
| [references/polyglot-cli.md](references/polyglot-cli.md) | Documenting TypeScript subpaths, Rust/PyO3 `.pyi` stubs, or Click / `rich-click` CLIs |
| [references/migration-interop.md](references/migration-interop.md) | Translating Sphinx/Zensical directives, linking `objects.inv` across engines, or adding redirects |
