"""Regression tests ensuring retired upstream tokens stay absent from skills and agents."""

from __future__ import annotations

from pathlib import Path

from tools import check_skills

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


def test_retired_upstream_tokens_do_not_appear_in_canonical_content() -> None:
    """Verify pack retired symbols and prose-only stale phrases stay absent across canonical content."""
    pack_tokens = check_skills.load_pack_retired_symbols(REPO_ROOT)
    files = [
        *sorted((REPO_ROOT / "skills").rglob("*.md")),
        *sorted((REPO_ROOT / "agents").rglob("*.md")),
    ]
    content = "\n".join(path.read_text(encoding="utf-8") for path in files)
    for token in PROSE_RETIRED_TOKENS:
        assert token not in content
    for token in pack_tokens:
        pattern = check_skills.compile_retired_pattern(token)
        assert pattern.search(content) is None, f"Retired pack token {token!r} matched canonical content"


def test_retired_granian_flags_do_not_appear_as_exact_shell_tokens() -> None:
    """Verify retired Granian CLI flags do not appear as standalone shell tokens."""
    content = (REPO_ROOT / "skills" / "litestar-granian" / "SKILL.md").read_text(encoding="utf-8")
    words = set(content.replace("`", " ").split())
    for flag in RETIRED_GRANIAN_FLAGS:
        assert flag not in words
