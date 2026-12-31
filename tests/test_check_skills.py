"""Unit tests for tools/check_skills.py and tools/packs.py."""

from __future__ import annotations

import importlib
import shutil
import subprocess
import types
from pathlib import Path

import pytest

from tools import check_skills
from tools.packs import get_packs_dir

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_packs_dir_exposes_toml_packs() -> None:
    """Verify the flow.health_packs entry point resolves to packs/ with TOML definitions."""
    packs_dir = get_packs_dir()
    assert packs_dir.is_dir()
    assert len(list(packs_dir.glob("*.toml"))) >= 10
    retired = check_skills.load_pack_retired_symbols(REPO_ROOT)
    assert "run_postgres_service" in retired
    assert "hot.ssr" in retired


def test_manifest_import_roots_are_targets(tmp_path: Path) -> None:
    """Verify import roots are loaded from upstream-releases.toml."""
    manifest = tmp_path / "upstream-releases.toml"
    manifest.write_text(
        '[[package]]\npypi = "demo-package"\nversion = "1.0.0"\n'
        'date = "2026-07-23"\ntag = "v1.0.0"\nskills = ["skills/demo"]\nimports = ["demo_root"]\n',
        encoding="utf-8",
    )
    assert check_skills.load_manifest_import_roots(manifest) == frozenset({"demo_root"})


def test_strict_missing_package_turns_warning_into_violation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify --strict-missing converts missing root libraries into violations."""
    ref = check_skills.ImportRef(
        file=Path("demo.md"),
        line_in_file=1,
        module="definitely_missing_package",
        name=None,
        raw="import definitely_missing_package",
    )

    def _missing(_name: str) -> object:
        exc = ModuleNotFoundError("missing")
        exc.name = "definitely_missing_package"
        raise exc

    monkeypatch.setattr(importlib, "import_module", _missing)
    assert check_skills.classify_import(ref, {}, strict_missing=False) == ("missing", "definitely_missing_package")
    assert check_skills.classify_import(ref, {}, strict_missing=True)[0] == "violation"


def test_prerelease_pragma_exempts_block_from_api_check(tmp_path: Path) -> None:
    """Verify # pragma: prerelease-example skips import and kwarg checks."""
    skill = tmp_path / "skills" / "demo" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(
        "```python  # pragma: prerelease-example\nfrom litestar import NonExistentPreviewSymbol\n```\n",
        encoding="utf-8",
    )
    findings = check_skills.check_file(
        skill,
        repo_root=tmp_path,
        target_roots=frozenset({"litestar"}),
        upstream_roots=frozenset({"litestar"}),
        check_api=True,
    )
    assert findings == []


def test_unknown_kwarg_is_flagged(tmp_path: Path) -> None:
    """Verify keyword arguments absent from an installed callable signature fail."""
    skill = tmp_path / "skills" / "demo" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(
        "```python\nfrom litestar_htmx import HTMXConfig\nHTMXConfig(nonexistent_kwarg=True)\n```\n",
        encoding="utf-8",
    )
    findings = check_skills.check_file(
        skill,
        repo_root=tmp_path,
        target_roots=frozenset({"litestar_htmx"}),
        upstream_roots=frozenset({"litestar_htmx"}),
        check_api=True,
    )
    assert any(f.code == "unknown-kwarg" for f in findings)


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
def test_check_file_flags_hygiene_violations(
    tmp_path: Path,
    rel_path: str,
    content: str,
    expected_code: str,
) -> None:
    """Verify check_file reports each prose and fenced-snippet violation code."""
    target = tmp_path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    findings = check_skills.check_file(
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
def test_check_file_honors_pragmas_and_bad_sections(
    tmp_path: Path,
    pragma_line: str,
    body: str,
) -> None:
    """Verify exempted pragmas and # Bad: segments suppress fenced-block failures."""
    target = tmp_path / "skills" / "demo" / "SKILL.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"# Demo\n\n```python\n{pragma_line}\n{body}```\n", encoding="utf-8")
    findings = check_skills.check_file(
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

    monkeypatch.setattr(shutil, "which", _missing_flow)
    monkeypatch.setattr(check_skills, "REPO_ROOT", tmp_path)
    assert check_skills.main(["--with-flow"]) == 0


def test_check_file_still_checks_api_when_bad_section_breaks_filtered_ast(tmp_path: Path) -> None:
    """Verify # Bad: inside a compound block does not bypass raw_code import or kwarg checks."""
    target = tmp_path / "skills" / "demo" / "SKILL.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "# Demo\n\n```python\nfrom litestar import DefinitelyMissingSymbol\n\n"
        "def handler() -> None:\n    # Bad:\n    pass\n```\n",
        encoding="utf-8",
    )
    findings = check_skills.check_file(
        target,
        repo_root=tmp_path,
        target_roots=frozenset({"litestar"}),
        upstream_roots=frozenset({"litestar"}),
        check_api=True,
    )
    assert any(f.code == "broken-import" for f in findings)


def test_resolve_symbol_handles_lazy_import_error_without_crashing(tmp_path: Path) -> None:
    """Verify PEP 562 lazy exports raising ImportError do not crash kwarg resolution."""
    fake_mod = types.ModuleType("demo_lazy")

    def _lazy_getattr(name: str) -> object:
        msg = f"optional extra missing for {name}"
        raise ImportError(msg)

    fake_mod.__getattr__ = _lazy_getattr  # type: ignore[method-assign]
    cache: dict[str, object | str] = {"demo_lazy": fake_mod}

    target = tmp_path / "skills" / "demo" / "SKILL.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "# Demo\n\n```python\nfrom demo_lazy import optional_fn\noptional_fn(x=1)\n```\n",
        encoding="utf-8",
    )
    findings = check_skills.check_file(
        target,
        repo_root=tmp_path,
        target_roots=frozenset({"demo_lazy"}),
        upstream_roots=frozenset({"demo_lazy"}),
        check_api=True,
        module_cache=cache,
    )
    assert findings == []

    direct_findings = check_skills.check_file(
        target,
        repo_root=tmp_path,
        target_roots=frozenset(),
        upstream_roots=frozenset({"demo_lazy"}),
        check_api=True,
        module_cache=cache,
    )
    assert direct_findings == []


def test_check_file_flags_unclosed_fence_and_ignores_relative_imports(tmp_path: Path) -> None:
    """Verify unclosed fences at EOF are flagged and relative imports are not resolved as upstream."""
    target = tmp_path / "skills" / "demo" / "SKILL.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "# Demo\n\n```python\nfrom .litestar import local_app\n```\n\n```python\nx = 1\n",
        encoding="utf-8",
    )
    findings = check_skills.check_file(
        target,
        repo_root=tmp_path,
        target_roots=frozenset({"litestar"}),
        upstream_roots=frozenset({"litestar"}),
        check_api=True,
    )
    assert [f.code for f in findings] == ["unclosed-fence"]


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr", "expected_exit"),
    [
        (2, "", "Unknown option '--format'", 1),
        (1, "not-json", "boom", 1),
        (0, '{"ok": true}', "", 1),
        (1, '{"findings": []}', "internal error", 1),
        (0, '{"findings": []}', "", 0),
        (
            1,
            '{"findings": [{"level": "required", "file_path": "a.md", "line": 1, "code": "x", "message": "m"}]}',
            "",
            1,
        ),
    ],
)
def test_optional_flow_scan_reports_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    returncode: int,
    stdout: str,
    stderr: str,
    expected_exit: int,
) -> None:
    """Verify --with-flow fails on non-zero exit without findings, bad JSON, or missing findings list."""
    (tmp_path / "skills").mkdir()

    def _fake_which(_name: str) -> str:
        return "/usr/bin/flow"

    def _fake_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["flow"], returncode, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(shutil, "which", _fake_which)
    monkeypatch.setattr(subprocess, "run", _fake_run)
    monkeypatch.setattr(check_skills, "REPO_ROOT", tmp_path)
    assert check_skills.main(["--with-flow"]) == expected_exit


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
def test_retired_symbol_boundaries(
    tmp_path: Path,
    token: str,
    content: str,
    should_flag: bool,
) -> None:
    """Verify retired symbol matching avoids prefix collisions while matching punctuation endings."""
    target = tmp_path / "skills" / "demo" / "SKILL.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"# Demo\n\n{content}", encoding="utf-8")
    findings = check_skills.check_file(target, repo_root=tmp_path, retired_symbols=(token,))
    assert any(f.code == "retired-symbol" for f in findings) is should_flag
