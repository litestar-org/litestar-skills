"""Sphinx configuration for Litestar Skills."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

DOCS_DIR = Path(__file__).resolve().parent
REPO_ROOT = DOCS_DIR.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(DOCS_DIR / "_ext"))

with (REPO_ROOT / "pyproject.toml").open("rb") as _pyproject_file:
    _pyproject = tomllib.load(_pyproject_file)

project = "Litestar Skills"
author = "Cody Fincher"
copyright = "2026, Cody Fincher"
version = str(_pyproject["project"]["version"])
release = version

extensions = [
    "sphinx.ext.githubpages",
    "sphinx_copybutton",
    "skill_catalog",
]

exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]
copybutton_prompt_text = "$ "

html_theme = "shibuya"
html_title = "Litestar Skills"
html_baseurl = "https://litestar-org.github.io/litestar-skills/"
html_static_path = ["_static"]
html_css_files = ["custom.css"]
html_js_files = [("picker.js", {"defer": "defer"})]
html_favicon = "_static/logo.svg"
html_show_sourcelink = False
html_copy_source = False
html_sidebars = {
    "**": ["sidebars/localtoc.html"],
}

html_context = {
    "source_type": "github",
    "source_user": "litestar-org",
    "source_repo": "litestar-skills",
    "version": release,
}

html_theme_options = {
    "accent_color": "amber",
    "light_logo": "_static/logo.svg",
    "dark_logo": "_static/logo.svg",
    "og_image_url": "https://litestar-org.github.io/litestar-skills/_static/social-preview.png",
    "github_url": "https://github.com/litestar-org/litestar-skills",
    "show_ai_links": False,
    "hide_breadcrumbs": True,
    "navigation_with_keys": True,
}
