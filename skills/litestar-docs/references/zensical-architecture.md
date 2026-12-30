# Zensical Documentation Architecture

- [Dependency Group](#dependency-group)
- [Canonical zensical.toml](#canonical-zensicaltoml)
- [Built-In Plugins and Extensions](#built-in-plugins-and-extensions)
- [Griffe and mkdocstrings-python](#griffe-and-mkdocstrings-python)
- [Companion Tooling](#companion-tooling)
- [Theme CSS Invariants](#theme-css-invariants)
- [Termynal and SVG Diagrams](#termynal-and-svg-diagrams)
- [Build and Verification Commands](#build-and-verification-commands)

Canonical configuration, plugins, extensions, and companion tooling for **Zensical** (`zensical >= 0.1.3`) with **`mkdocstrings-python`** (Griffe static AST) in Litestar repositories.

## Dependency Group

```toml
[dependency-groups]
doc = [
  "zensical>=0.1.3",
  "mkdocstrings-python>=2.0.10",
  "pymdown-extensions>=10.16,<12",
  "ruff>=0.17.6",
]
```

## Canonical `zensical.toml`

```toml
[project]
site_name = "SQLSpec"
site_description = "Typed SQL query runner, statement compiler, and multi-database adapter layer for Python."
site_url = "https://sqlspec.dev/"
repo_url = "https://github.com/litestar-org/sqlspec"
repo_name = "litestar-org/sqlspec"
docs_dir = "docs"
site_dir = "site"
use_directory_urls = true
extra_css = ["stylesheets/extra.css"]
exclude_docs = """
examples/**
_tapes/**
"""

[project.theme]
variant = "modern"
custom_dir = "tools/docs/templates/theme"
favicon = "assets/images/favicon.svg"
features = [
  "navigation.tabs",
  "navigation.sections",
  "navigation.top",
  "navigation.footer",
  "navigation.instant",
  "navigation.tracking",
  "search.highlight",
  "search.share",
  "search.suggest",
  "toc.follow",
  "content.code.copy",
  "content.code.annotate",
  "content.tabs.link",
]

[[project.theme.palette]]
media = "(prefers-color-scheme: light)"
scheme = "default"
primary = "custom"
accent = "custom"
toggle.icon = "lucide/sun"
toggle.name = "Switch to dark mode"

[[project.theme.palette]]
media = "(prefers-color-scheme: dark)"
scheme = "slate"
primary = "custom"
accent = "custom"
toggle.icon = "lucide/moon"
toggle.name = "Switch to light mode"

[project.markdown_extensions.toc]
permalink = true
toc_depth = "2-3"

[project.markdown_extensions.pymdownx.snippets]
base_path = ["."]
check_paths = true
dedent_subsections = true

[project.markdown_extensions.pymdownx.superfences]
custom_fences = [
  { name = "mermaid", class = "mermaid", format = "pymdownx.superfences.fence_code_format" },
]

[project.markdown_extensions.pymdownx.tabbed]
alternate_style = true

[project.markdown_extensions.pymdownx.highlight]
anchor_linenums = true
line_spans = "__span"
pygments_lang_class = true

[project.plugins.mkdocstrings]
default_handler = "python"
enable_inventory = true
custom_templates = "tools/docs/templates"

[project.plugins.mkdocstrings.handlers.python]
paths = ["."]
inventories = [
  "https://docs.python.org/3/objects.inv",
  "https://docs.litestar.dev/latest/objects.inv",
  "https://msgspec.dev/objects.inv",
]

[project.plugins.mkdocstrings.handlers.python.options]
docstring_style = "google"
heading_level = 3
inherited_members = false
show_if_no_docstring = true
show_root_heading = true
show_root_full_path = false
show_source = false
show_bases = true
show_symbol_type_heading = true
show_symbol_type_toc = false
summary = true

[project.extra]
generator = false
```

## Built-In Plugins and Extensions

- **`search`**: built-in offline search with highlighting, shared query links, and suggestions.
- **`redirects`**: `[project.plugins.redirects.redirect_maps]`. Never map `"path/foo.md" = "path/foo/index.md"` when `use_directory_urls = true` — both map to `site/path/foo/index.html` and loop.
- **`tags` / `blog` / `offline`**: native frontmatter tagging, blog/RSS, and air-gapped bundling.
- **`llmstxt`**: built-in replacement for `mkdocs-llmstxt` (`[project.plugins.llmstxt]`) emitting `site/llms.txt` and Markdown copies. (Material's legacy `projects` plugin is unsupported.)
- **Markdown extensions**: `pymdownx.snippets` (`--8<--`, `check_paths = true`), `pymdownx.tabbed` + `content.tabs.link`, `pymdownx.superfences` (Mermaid), `pymdownx.highlight` / `inlinehilite`, `pymdownx.details` (`??? note`), `pymdownx.magiclink`, `pymdownx.arithmatex`, `pymdownx.tasklist`, and `markdown.extensions.admonition`.

## Griffe and `mkdocstrings-python`

- Parses Python statically via Griffe without importing optional drivers.
- Set `enable_inventory = true` on `[project.plugins.mkdocstrings]` to emit `site/objects.inv`.
- Keep `inherited_members = false` and `show_bases = true` on leaf classes.
- Optional **`griffe-fieldz`** (`extensions = ["griffe_fieldz"]`) extracts `msgspec.Struct`, `dataclass`, `attrs`, and Pydantic fields.
- External `inventories` link every builtin type (`str`, `int`, `None`); measure HTML size on attribute-heavy pages to stay `<= 120 KB`.
- Always pass `exclude_docs` as a multiline string (`"""\nexamples/**\n"""`), never a TOML array.
- Use `mkdocstrings-typescript` when pulling TypeDoc JSON ASTs into the same search index.

## Companion Tooling

1. **`tools/docs/generate_cli_docs.py`**: lazy PEP 562 `__getattr__("cli")` Click introspection replacing `mkdocs-click` (broken on Click `8.3+` `Sentinel.UNSET`). Strips Rich tags and emits clean Markdown tables.
2. **`tools/docs/postbuild.py`**: compacts non-`<pre>` / non-`<textarea>` HTML indentation, generates `site/llms-full.txt`, and emits flat `site/<path>.html` redirect stubs.
3. **`tools/docs/verify_docs_artifacts.py`**: verifies non-empty `site/objects.inv`, Reference HTML `<= 120 KB`, secondary TOC `<= 14` items, and zero compiler leaks (`mypyc`, `PyCapsule`, `Sentinel.UNSET`, `types.UnionType.__doc__`).
4. **`tools/docs/scan_public_docstrings.py`**: AST scanner enforcing inline PEP 257 docstrings on `TypedDict`/`msgspec.Struct` fields and zero `@overload` docstrings.
5. **`tools/docs/generate_config_tables.py`**: AST-only generator updating `<!-- GENERATED:START config-table:... -->` blocks without importing drivers.

## Theme CSS Invariants

Put these rules in `docs/stylesheets/extra.css`:

```css
.md-grid {
  max-width: 86rem;
}

@media screen and (min-width: 76.25em) {
  .md-sidebar--primary {
    width: 11rem;
  }

  .md-sidebar--primary:has(
      > .md-sidebar__scrollwrap
        > .md-sidebar__inner
        > .md-nav--primary
        > .md-nav__list
        > .md-nav__item--active.md-nav__item--section
        > .md-nav
        > .md-nav__list
        > .md-nav__item:only-child:not(.md-nav__item--nested)
    ) {
    display: none;
  }

  .md-sidebar--secondary {
    width: 10.5rem;
  }

  .md-sidebar--secondary:not([hidden]) {
    display: block;
  }
}

.md-typeset:has(.lv-home-hero) > h1:first-of-type {
  display: none;
}

body:not([data-md-color-scheme="slate"]) .lv-hero-banner--dark,
[data-md-color-scheme="default"] .lv-hero-banner--dark {
  display: none !important;
}

[data-md-color-scheme="slate"] .lv-hero-banner--light {
  display: none !important;
}

.md-typeset :not(pre) > code {
  background-color: var(--lv-inline-code-bg);
  color: var(--lv-inline-code-fg);
  border: 1px solid transparent;
  border-radius: 5px;
  padding: 0.08em 0.32em;
}

.md-typeset a > code,
.md-typeset :not(pre) > code:has(> a:only-child) {
  background-color: var(--lv-link-code-bg);
  color: var(--lv-link-code-fg);
  border-color: var(--lv-link-code-border);
}

.md-typeset a:not(.md-button):not(.headerlink):not(:has(> code:only-child)):not(code a) {
  color: #1d4ed8;
  text-decoration: underline;
  text-underline-offset: 0.18em;
}

[data-md-color-scheme="slate"] .md-typeset a:not(.md-button):not(.headerlink):not(:has(> code:only-child)):not(code a) {
  color: #60a5fa;
  text-decoration: underline;
  text-underline-offset: 0.18em;
}

.md-header,
.md-tabs {
  background-color: var(--md-default-bg-color);
}
```

## Termynal and SVG Diagrams

- Third-party MkDocs plugins such as `termynal` do not run natively in Zensical. Register `extra_javascript = ["javascripts/termynal.js"]`, style `.lv-termynal` with `--md-*` variables and `[data-md-color-scheme="slate"]`, and place `<!-- termynal -->` before ```` ```console ```` / ```` ```bash ```` fences (respecting reduced-motion preferences).
- Store reusable SVG diagrams under `tools/docs/includes/diagram-*.html` embedded via `--8<--`; keep node labels unnumbered (at most 3 short lines) and switcher bars single-row (`flex-wrap: nowrap; white-space: nowrap`).

## Build and Verification Commands

```bash
uv run zensical build --clean --strict
uv run python -m tools.docs.postbuild
uv run python -m tools.docs.verify_docs_artifacts
uv run zensical serve
```
