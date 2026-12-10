"""Unit tests for tools/check-skill-snippets.py and tools/packs.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from tools.packs import get_packs_dir

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_snippet_checker() -> ModuleType:
    """Import tools/check-skill-snippets.py by path."""
    script_path = REPO_ROOT / "tools" / "check-skill-snippets.py"
    spec = importlib.util.spec_from_file_location("check_skill_snippets", script_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


CHECKER = _load_snippet_checker()


def test_packs_dir_exposes_toml_packs() -> None:
    """Verify the flow.health_packs entry point resolves to packs/ with TOML definitions."""
    packs_dir = get_packs_dir()
    assert packs_dir.is_dir()
    assert len(list(packs_dir.glob("*.toml"))) >= 10
    retired = CHECKER.load_pack_retired_symbols(REPO_ROOT)
    assert "run_postgres_service" in retired
    assert "hot.ssr" in retired


@pytest.mark.parametrize(
    ("rel_path", "content", "expected_code"),
    [
        (
            "skills/demo/SKILL.md",
            "# Demo\n\n## 3-Layer Architecture\n\nText.\n",
            "count-prefixed-heading",
        ),
        (
            "skills/demo/SKILL.md",
            "# Demo\n\nThis integrates seamlessly with handlers.\n",
            "prose-filler",
        ),
        (
            "skills/demo/SKILL.md",
            "# Demo\n\nTracked by ORA-001.\n",
            "leaked-ceremony",
        ),
        (
            "skills/demo/SKILL.md",
            "# Demo\n\nUse :class:`~litestar.Litestar` here.\n",
            "rst-in-markdown",
        ),
        (
            "skills/litestar-docs/SKILL.md",
            "# Docs\n\n## Step 1: Configure `zensical.toml`\n",
            "docs-heading-backtick",
        ),
        (
            "skills/litestar-docs/references/zensical-architecture.md",
            '# CSS\n\n```css\n:root:not([data-md-color-scheme="slate"]) .hero { display: none; }\n```\n',
            "zensical-root-scheme",
        ),
        (
            "skills/msgspec/SKILL.md",
            "# msgspec\n\n```python\nimport msgspec\n\n"
            "class Bad(msgspec.Struct, gc=False):\n    data: dict[str, str]\n```\n",
            "struct-gc-false-container",
        ),
        (
            "skills/demo/SKILL.md",
            "# Demo\n\n```python\ntry:\n    run()\nexcept Exception:\n    pass\n```\n",
            "silent-broad-except",
        ),
        (
            "skills/demo/SKILL.md",
            "# Demo\n\n```typescript\nfunction parse(x: any) { return x; }\n```\n",
            "internal-any",
        ),
        (
            "skills/demo/SKILL.md",
            "# Demo\n\n```python\nrun_postgres_service()\n```\n",
            "retired-symbol",
        ),
    ],
)
def test_snippet_checker_flags_hygiene_violations(
    tmp_path: Path,
    rel_path: str,
    content: str,
    expected_code: str,
) -> None:
    """Verify check_file reports each prose and fenced-snippet violation code."""
    target = tmp_path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    findings = CHECKER.check_file(
        target,
        repo_root=tmp_path,
        retired_symbols=("run_postgres_service",),
    )
    assert any(f.code == expected_code for f in findings)


@pytest.mark.parametrize(
    ("pragma_line", "body"),
    [
        ("# pragma: prerelease-example", "try:\n    run()\nexcept Exception:\n    pass\n"),
        ("# pragma: legacy-example", "run_postgres_service()\n"),
        ("# pragma: anti-pattern-example", "class Bad(msgspec.Struct, gc=False):\n    data: dict[str, str]\n"),
        ("# Bad: Anti-pattern\n", "try:\n    run()\nexcept Exception:\n    pass\n"),
    ],
)
def test_snippet_checker_honors_pragmas_and_bad_sections(
    tmp_path: Path,
    pragma_line: str,
    body: str,
) -> None:
    """Verify exempted pragmas and # Bad: segments suppress fenced-block failures."""
    target = tmp_path / "skills" / "demo" / "SKILL.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"# Demo\n\n```python\n{pragma_line}\n{body}```\n", encoding="utf-8")
    findings = CHECKER.check_file(
        target,
        repo_root=tmp_path,
        retired_symbols=("run_postgres_service",),
    )
    assert findings == []


def test_optional_flow_scan_graceful_fallback_when_absent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify --with-flow skips cleanly when flow is not installed on PATH."""

    def _missing_flow(_name: str) -> None:
        return None

    monkeypatch.setattr(CHECKER.shutil, "which", _missing_flow)
    assert CHECKER._run_optional_flow_scan(tmp_path) == 0


@pytest.mark.parametrize(
    ("token", "content", "should_flag"),
    [
        ("ensure_httpx", "Use ensure_httpx2() for httpx2.\n", False),
        ("ensure_httpx", "Use ensure_httpx() here.\n", True),
        ("litestar_email.transports.httpx", "from litestar_email.transports.httpx2 import Httpx2Transport\n", False),
        ("litestar_email.transports.httpx", "from litestar_email.transports.httpx import HttpxTransport\n", True),
        ("Meta(rename=", 'class User(Struct, Meta(rename="camel")):\n    pass\n', True),
    ],
)
def test_snippet_checker_retired_symbol_boundaries(
    tmp_path: Path,
    token: str,
    content: str,
    should_flag: bool,
) -> None:
    """Verify retired symbol matching avoids prefix collisions while matching punctuation endings."""
    target = tmp_path / "skills" / "demo" / "SKILL.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"# Demo\n\n{content}", encoding="utf-8")
    findings = CHECKER.check_file(target, repo_root=tmp_path, retired_symbols=(token,))
    assert any(f.code == "retired-symbol" for f in findings) is should_flag
