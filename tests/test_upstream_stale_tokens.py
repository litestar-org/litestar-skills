"""Regression tests ensuring retired upstream tokens stay absent from skills and agents."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[1]

PROSE_RETIRED_TOKENS = (
    "All 24 adapters",
    "except db2 and pymssql",
)
RETIRED_GRANIAN_FLAGS = (
    "--threads",
    "--threading-mode",
    "--log-access",
    "--log-access-format",
    "--log-access-fmt",
)


def _load_snippet_checker() -> ModuleType:
    """Import tools/check-skill-snippets.py by path."""
    script_path = REPO_ROOT / "tools" / "check-skill-snippets.py"
    spec = importlib.util.spec_from_file_location("check_skill_snippets_stale", script_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_retired_upstream_tokens_do_not_appear_in_canonical_content() -> None:
    """Verify pack retired symbols and prose-only stale phrases stay absent across canonical content."""
    checker = _load_snippet_checker()
    pack_tokens = checker.load_pack_retired_symbols(REPO_ROOT)
    files = [
        *sorted((REPO_ROOT / "skills").rglob("*.md")),
        *sorted((REPO_ROOT / "agents").rglob("*.md")),
        *sorted((REPO_ROOT / ".codex" / "agents").rglob("*.toml")),
    ]
    content = "\n".join(path.read_text(encoding="utf-8") for path in files)
    for token in PROSE_RETIRED_TOKENS:
        assert token not in content
    for token in pack_tokens:
        pattern = checker._compile_retired_pattern(token)
        assert pattern.search(content) is None, f"Retired pack token {token!r} matched canonical content"


def test_retired_granian_flags_do_not_appear_as_exact_shell_tokens() -> None:
    """Verify retired Granian CLI flags do not appear as standalone shell tokens."""
    content = (REPO_ROOT / "skills" / "litestar-granian" / "SKILL.md").read_text(encoding="utf-8")
    words = set(content.replace("`", " ").split())
    for flag in RETIRED_GRANIAN_FLAGS:
        assert flag not in words


def test_rule_covers_all_shipped_skills() -> None:
    """Verify the Antigravity routing rule lists every shipped skill."""
    skill_dirs = {path.parent.name for path in (REPO_ROOT / "skills").glob("*/SKILL.md")}
    rule_text = (REPO_ROOT / "rules" / "litestar-antigravity.md").read_text(encoding="utf-8")

    assert len(skill_dirs) == 20
    for skill in sorted(skill_dirs):
        assert f"`{skill}`" in rule_text
