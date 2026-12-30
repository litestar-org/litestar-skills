# Sphinx Documentation Architecture

- [Dependency Group](#dependency-group)
- [Canonical docs/conf.py](#canonical-docsconfpy)
- [Critical Sphinx and Autodoc Gotchas](#critical-sphinx-and-autodoc-gotchas)
- [Theme CSS Invariants](#theme-css-invariants)
- [Build and Verification Commands](#build-and-verification-commands)

Canonical configuration, theme integration, extensions, and guardrails for Sphinx documentation sites in the Litestar ecosystem using `shibuya` or `litestar-sphinx-theme`.

## Dependency Group

```toml
[dependency-groups]
doc = [
  "sphinx>=9.2.0",
  "shibuya>=2026.7.12",
  "sphinx-design>=0.7.0",
  "sphinx-copybutton>=0.5.2",
  "sphinx-click>=6.2.0",
  "sphinxcontrib-mermaid>=2.1.1",
  "auto-pytabs[sphinx]>=0.5.0",
  "myst-parser>=5.2.0",
]
```

For Litestar's branded theme (extends `pydata-sphinx-theme`, distributed via GitHub), replace `shibuya` with:

```toml
"litestar-sphinx-theme @ git+https://github.com/litestar-org/litestar-sphinx-theme.git"
```

## Canonical `docs/conf.py`

```python
"""Sphinx documentation configuration."""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

project = "SQLSpec"
copyright = f"{datetime.now().year}, Litestar Organization"
author = "Litestar Organization"

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.intersphinx",
    "sphinx.ext.viewcode",
    "sphinx.ext.autosummary",
    "sphinx_design",
    "sphinx_copybutton",
    "sphinx_click",
    "sphinxcontrib.mermaid",
    "auto_pytabs.sphinx_ext",
    "myst_parser",
]

source_suffix = {".rst": "restructuredtext", ".md": "markdown"}

html_theme = "shibuya"
html_title = "SQLSpec Documentation"
html_static_path = ["_static"]
html_css_files = ["custom.css"]

html_theme_options = {
    "nav_links": [
        {"title": "Learn", "url": "learn/index"},
        {"title": "Databases", "url": "databases/index"},
        {"title": "Integrations", "url": "integrations/index"},
        {"title": "Reference", "url": "reference/index"},
    ],
    "github_url": "https://github.com/litestar-org/sqlspec",
    "accent_color": "amber",
}

autodoc_default_options = {"members": True, "show-inheritance": True}
autodoc_class_signature = "separated"
autodoc_typehints = "description"
autodoc_typehints_format = "short"

python_maximum_signature_line_length = 68
python_use_unqualified_type_names = True
python_display_short_literal_types = True

napoleon_google_docstring = True
napoleon_numpy_docstring = False
napoleon_use_ivar = True
napoleon_use_param = True
napoleon_use_rtype = True
napoleon_preprocess_types = True

copybutton_prompt_text = r">>> |\.\.\. |\$ "
copybutton_prompt_is_regexp = True
copybutton_line_continuation_character = "\\"

auto_pytabs_min_version = (3, 10)
auto_pytabs_max_version = (3, 13)

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "litestar": ("https://docs.litestar.dev/latest", None),
    "msgspec": ("https://msgspec.dev", None),
}

nitpick_ignore = [("py:class", "typing_extensions.Self")]
```

## Critical Sphinx and Autodoc Gotchas

- **Extension conflicts**: never load `numpydoc` or `sphinx_autodoc_typehints` alongside `sphinx.ext.napoleon` (double-parses docstrings and duplicates union types).
- **PEP 604 `types.UnionType.__doc__` leak**: in modules without `from __future__ import annotations`, `Alias = A | B` evaluates to `types.UnionType` and `.. autodata::` prints `"Represent a PEP 604 union type..."`. Use Python 3.12+ `type Alias = A | B` with Sphinx 9 `.. autotype::` (or explicit `.. py:type::`). Always add `:no-value:` on large constants (`SQLSTATE_MAP`, `DEFAULT_CONFIG`).
- **`TypedDict` and `msgspec.Struct` fields**: Sphinx `autoclass` renders zero fields unless each field has an inline PEP 257 docstring directly beneath it. Do not enable `:undoc-members:` (creates empty `<dd></dd>` stubs).
- **Anchors and constructors**: never put `:no-index:` on primary `.. automodule::` directives (breaks `:class:` anchors). Avoid combining `autodoc_class_signature = "separated"` with `special-members: __init__` (duplicates constructors).
- **Click CLIs**: use `sphinx-click` (`.. click:: <mod>:<group>`, `:prog:`, `:nested: full`); `automodule` renders Click groups empty.

## Theme CSS Invariants

In `docs/_static/custom.css` for **Shibuya** (for `litestar-sphinx-theme` / `pydata-sphinx-theme`, target `.bd-sidebar-secondary`, `.bd-article-container`, and `[data-theme="dark"]`):

```css
.sy-rside {
  display: block !important;
  visibility: visible !important;
}

.sy-content {
  max-width: 46rem !important;
  margin-inline: auto;
}

.sy-content a:not(.headerlink):not(.sd-btn) {
  color: #1d4ed8;
  text-decoration: underline;
  text-underline-offset: 0.18em;
}

[data-theme="dark"] .sy-content a:not(.headerlink):not(.sd-btn) {
  color: #60a5fa;
  text-decoration: underline;
  text-underline-offset: 0.18em;
}

.sy-head-brand .sy-brand-text {
  font-weight: 700;
}
```

## Build and Verification Commands

```bash
uv run sphinx-build -b html -W --keep-going docs site
uv run sphinx-autobuild docs site --port 8000 --watch <package_name>
```
