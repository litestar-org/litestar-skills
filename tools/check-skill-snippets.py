"""Check fenced code snippets and prose hygiene across skills and agent docs.

Walks shipped Markdown files under ``skills/``, ``agents/``, ``.agents/rules/``,
and ``README.md``, validating fenced Python and TypeScript/JavaScript code blocks
(while honoring ``# pragma: prerelease-example`` and ``# pragma: legacy-example``)
and scanning prose for retired upstream symbols, filler phrasing, count-prefixed
headings, leaked review ceremony, and Sphinx rST roles in Markdown.

Optionally pairs with ``flow health scan`` when ``--with-flow`` is passed and
``flow`` is available on ``PATH``, falling back cleanly when absent.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeGuard

__all__ = (
    "EXEMPT_PRAGMAS",
    "Finding",
    "check_file",
    "check_repository",
    "load_pack_retired_symbols",
    "main",
)

REPO_ROOT = Path(__file__).resolve().parent.parent
EXEMPT_PRAGMAS = (
    "pragma: prerelease-example",
    "pragma: legacy-example",
    "pragma: anti-pattern-example",
)

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*([A-Za-z0-9_+-]*)(.*)$")
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_HEADING_COUNT_RE = re.compile(
    r"^#{1,6}\s+(?:\d+-(?:Layer|Point|Term|Stage|Tier|Way|Pillar|Boundary|Axis)\b|"
    r"\d+\s+(?:Pillars|Tiers|Stages|Layers)\b)",
    re.IGNORECASE,
)
_AI_SLOP_RE = re.compile(
    r"\b(?:seamless(?:ly)?|unlock(?:s|ing)?\s+the\s+power|game[- ]chang(?:er|ing)|"
    r"delve\s+into|tapestry|pivotal|testament\s+to|engineering\s+lawbooks?|"
    r"memory-keeper|zombie\s+tables?|anti-sycophancy|canonical\s+invariants?)\b",
    re.IGNORECASE,
)
_CEREMONY_RE = re.compile(
    r"\[ai-review-remediation:[A-Za-z0-9_.:-]+\]|\btest_task_\d+_\d+_[A-Za-z0-9_]*\b|"
    r"\b(?:ORA|OBS|SEC|AUD|REM)-\d{3,4}\b"
)
_RST_ROLE_RE = re.compile(r":(?:py:)?(?:class|func|meth|attr|mod|exc|data|const|obj|ref):`[^`]+`")
_PY_BROAD_PASS_RE = re.compile(r"except\s+Exception(?:\s+as\s+\w+)?\s*:\s*\n\s*pass\b")
_PY_BARE_EXCEPT_RE = re.compile(r"^\s*except\s*:\s*$", re.MULTILINE)
_TS_ANY_RE = re.compile(r":\s*any\b(?:\s*\[\s*\])?")
_JS_EMPTY_CATCH_RE = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}")
_MUTABLE_CONTAINERS = frozenset({"dict", "list", "set", "bytearray", "defaultdict", "deque"})
_DOCS_HEADING_BACKTICK_RE = re.compile(r"^#{2,3}\s+.*`[^`]+`")
_ZENSICAL_ROOT_SCHEME_RE = re.compile(r":root:not\(\[data-md-color-scheme")
_BAD_COMMENT_RE = re.compile(r"^\s*(?:#|//)\s*Bad\b", re.IGNORECASE)
_GOOD_COMMENT_RE = re.compile(r"^\s*(?:#|//)\s*Good\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Finding:
    """One snippet or prose hygiene violation."""

    path: Path
    line: int
    code: str
    message: str


def load_pack_retired_symbols(repo_root: Path = REPO_ROOT) -> tuple[str, ...]:
    """Load deduplicated ``retired_symbols`` lists declared across ``packs/*.toml``."""
    packs_dir = repo_root / "packs"
    if not packs_dir.is_dir():
        return ()
    symbols: list[str] = []
    seen: set[str] = set()
    for pack_path in sorted(packs_dir.glob("*.toml")):
        try:
            data = tomllib.loads(pack_path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            continue
        raw = data.get("retired_symbols")
        if not _is_any_list(raw):
            continue
        for item in raw:
            token = str(item).strip()
            if token and token not in seen:
                seen.add(token)
                symbols.append(token)
    return tuple(symbols)


def check_file(
    path: Path,
    *,
    repo_root: Path = REPO_ROOT,
    retired_symbols: tuple[str, ...] = (),
    compiled_retired: tuple[tuple[str, re.Pattern[str]], ...] | None = None,
) -> list[Finding]:
    """Inspect a Markdown file's prose and fenced Python/TS/JS code blocks."""
    rel_posix = _relative_posix(path, repo_root)
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    lines = text.splitlines()
    findings: list[Finding] = []
    retired_patterns = (
        compiled_retired
        if compiled_retired is not None
        else tuple((token, _compile_retired_pattern(token)) for token in retired_symbols)
    )

    in_frontmatter = bool(lines) and lines[0].strip() == "---"
    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_lang = ""
    fence_info = ""
    fence_start = 0
    fence_buf: list[str] = []

    is_docs_skill = rel_posix.startswith("skills/litestar-docs/")
    is_docs_skill_root = rel_posix == "skills/litestar-docs/SKILL.md"
    skip_retired_scan = rel_posix in {"README.md", "CONTRIBUTING.md"}

    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if in_frontmatter:
            if idx > 1 and stripped == "---":
                in_frontmatter = False
            continue

        fence_match = _FENCE_RE.match(line)
        if not in_fence and fence_match:
            in_fence = True
            fence_char = fence_match.group(1)[0]
            fence_len = len(fence_match.group(1))
            fence_lang = fence_match.group(2).lower()
            fence_info = fence_match.group(3)
            fence_start = idx + 1
            fence_buf = []
            continue

        if in_fence:
            if stripped.startswith(fence_char * fence_len) and stripped.strip(fence_char) == "":
                _check_fenced_block(
                    path=path,
                    rel_posix=rel_posix,
                    lang=fence_lang,
                    info=fence_info,
                    start_line=fence_start,
                    buf=fence_buf,
                    retired_patterns=() if skip_retired_scan else retired_patterns,
                    findings=findings,
                )
                in_fence = False
                fence_buf = []
            else:
                fence_buf.append(line)
            continue

        if not stripped or stripped.startswith("<!--"):
            continue

        ceremony = _CEREMONY_RE.search(line)
        if ceremony:
            findings.append(
                Finding(path, idx, "leaked-ceremony", f"Leaked review ceremony marker {ceremony.group(0)!r}")
            )

        if not skip_retired_scan:
            for token, pattern in retired_patterns:
                if pattern.search(line):
                    findings.append(Finding(path, idx, "retired-symbol", f"References retired symbol {token!r}"))

        if not is_docs_skill and _RST_ROLE_RE.search(line):
            findings.append(Finding(path, idx, "rst-in-markdown", "Sphinx rST role found in Markdown prose"))

        if _HEADING_COUNT_RE.match(stripped):
            findings.append(Finding(path, idx, "count-prefixed-heading", "Avoid count-prefixed buzzword headings"))

        if is_docs_skill_root and _DOCS_HEADING_BACKTICK_RE.match(stripped):
            findings.append(
                Finding(
                    path,
                    idx,
                    "docs-heading-backtick",
                    "Avoid inline backticks in H2/H3 prose headings in skills/litestar-docs/SKILL.md",
                )
            )

        prose_only = _INLINE_CODE_RE.sub("", line)
        slop = _AI_SLOP_RE.search(prose_only)
        if slop:
            findings.append(Finding(path, idx, "prose-filler", f"Avoid filler phrasing {slop.group(0)!r}"))

    return findings


def check_repository(repo_root: Path = REPO_ROOT) -> list[Finding]:
    """Scan all canonical skill and agent Markdown files under ``repo_root``."""
    retired = load_pack_retired_symbols(repo_root)
    targets: list[Path] = []
    for folder in ("skills", "agents", ".agents/rules"):
        base = repo_root / folder
        if base.is_dir():
            targets.extend(sorted(base.rglob("*.md")))
    readme = repo_root / "README.md"
    if readme.is_file():
        targets.append(readme)

    compiled_retired = tuple((token, _compile_retired_pattern(token)) for token in retired)
    findings: list[Finding] = []
    for path in targets:
        findings.extend(
            check_file(path, repo_root=repo_root, retired_symbols=retired, compiled_retired=compiled_retired)
        )
    return findings


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for skill snippet and prose hygiene verification."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--with-flow",
        action="store_true",
        help="Also run 'flow health scan --lang md --format json' when flow is installed on PATH.",
    )
    args = parser.parse_args(argv)

    findings = check_repository(REPO_ROOT)
    for finding in findings:
        rel = _relative_posix(finding.path, REPO_ROOT)
        sys.stderr.write(f"[FAIL] {rel}:{finding.line} [{finding.code}] {finding.message}\n")

    flow_failures = 0
    if args.with_flow:
        flow_failures = _run_optional_flow_scan(REPO_ROOT)

    total_errors = len(findings) + flow_failures
    if total_errors:
        sys.stderr.write(f"\n{total_errors} skill snippet/hygiene error(s) found.\n")
        return 1
    sys.stdout.write("[ OK ] skill snippets and prose hygiene checks passed.\n")
    return 0


def _compile_retired_pattern(token: str) -> re.Pattern[str]:
    """Compile a boundary-aware regex for one retired symbol token."""
    prefix = r"(?<!\w)" if token and (token[0].isalnum() or token[0] == "_") else ""
    suffix = r"(?!\w)" if token and (token[-1].isalnum() or token[-1] == "_") else ""
    return re.compile(f"{prefix}{re.escape(token)}{suffix}")


def _check_fenced_block(
    *,
    path: Path,
    rel_posix: str,
    lang: str,
    info: str,
    start_line: int,
    buf: list[str],
    retired_patterns: tuple[tuple[str, re.Pattern[str]], ...],
    findings: list[Finding],
) -> None:
    """Validate one fenced code block unless exempted by a supported pragma."""
    if not buf:
        return
    body = "\n".join(buf)
    if any(pragma in info or pragma in body for pragma in EXEMPT_PRAGMAS):
        return

    for token, pattern in retired_patterns:
        for offset, line in enumerate(buf):
            if pattern.search(line):
                findings.append(
                    Finding(
                        path,
                        start_line + offset,
                        "retired-symbol",
                        f"Fenced {lang or 'code'} snippet references retired symbol {token!r}",
                    )
                )

    if rel_posix.startswith("skills/litestar-docs/") and lang in ("css", "scss"):
        for offset, line in enumerate(buf):
            if _ZENSICAL_ROOT_SCHEME_RE.search(line):
                findings.append(
                    Finding(
                        path,
                        start_line + offset,
                        "zensical-root-scheme",
                        "Use body:not([data-md-color-scheme=...]) instead of :root:not(...)",
                    )
                )

    if lang in ("py", "python"):
        _check_python_block(path=path, start_line=start_line, buf=buf, findings=findings)
    elif lang in ("ts", "tsx", "typescript", "js", "jsx", "javascript"):
        _check_js_ts_block(path=path, lang=lang, start_line=start_line, buf=buf, findings=findings)


def _check_python_block(
    *,
    path: Path,
    start_line: int,
    buf: list[str],
    findings: list[Finding],
) -> None:
    """Check a fenced Python snippet for silent catches and unsafe ``gc=False`` Structs."""
    active_lines = _strip_anti_pattern_sections(buf)
    filtered_text = "\n".join(active_lines)

    for match in _PY_BROAD_PASS_RE.finditer(filtered_text):
        offset = filtered_text.count("\n", 0, match.start())
        findings.append(
            Finding(path, start_line + offset, "silent-broad-except", "Python snippet swallows Exception with pass")
        )
    for match in _PY_BARE_EXCEPT_RE.finditer(filtered_text):
        offset = filtered_text.count("\n", 0, match.start())
        findings.append(Finding(path, start_line + offset, "bare-except", "Python snippet uses bare except:"))

    try:
        tree = ast.parse(filtered_text)
    except SyntaxError:
        return

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and _is_gc_false_struct(node):
            bad_field = _find_mutable_container_field(node)
            if bad_field is not None:
                field_name, field_line = bad_field
                findings.append(
                    Finding(
                        path,
                        start_line + field_line - 1,
                        "struct-gc-false-container",
                        f"msgspec.Struct with gc=False declares mutable container field {field_name!r}",
                    )
                )


def _check_js_ts_block(
    *,
    path: Path,
    lang: str,
    start_line: int,
    buf: list[str],
    findings: list[Finding],
) -> None:
    """Check a fenced JS/TS snippet for empty catch blocks and ``: any`` annotations."""
    active_lines = _strip_anti_pattern_sections(buf)
    for offset, line in enumerate(active_lines):
        if _JS_EMPTY_CATCH_RE.search(line):
            findings.append(
                Finding(path, start_line + offset, "silent-broad-except", "JS/TS snippet uses an empty catch {} block")
            )
        if lang in ("ts", "tsx", "typescript") and _TS_ANY_RE.search(line):
            findings.append(Finding(path, start_line + offset, "internal-any", "TypeScript snippet uses ': any'"))


def _strip_anti_pattern_sections(buf: list[str]) -> list[str]:
    """Blank out lines belonging to ``# Bad:`` / ``// Bad:`` demonstration segments."""
    cleaned: list[str] = []
    in_bad = False
    for line in buf:
        if _BAD_COMMENT_RE.match(line):
            in_bad = True
            cleaned.append("")
            continue
        if _GOOD_COMMENT_RE.match(line):
            in_bad = False
            cleaned.append(line)
            continue
        cleaned.append("" if in_bad else line)
    return cleaned


def _is_gc_false_struct(node: ast.ClassDef) -> bool:
    """Return True when ``node`` inherits ``Struct`` and passes ``gc=False``."""
    inherits_struct = any(
        (isinstance(base, ast.Name) and base.id == "Struct")
        or (isinstance(base, ast.Attribute) and base.attr == "Struct")
        for base in node.bases
    )
    if not inherits_struct:
        return False
    for kw in node.keywords:
        if kw.arg == "gc" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
            return True
    return False


def _find_mutable_container_field(node: ast.ClassDef) -> tuple[str, int] | None:
    """Return the first mutable container annotation on ``node``, if any."""
    for stmt in node.body:
        if not isinstance(stmt, ast.AnnAssign) or not isinstance(stmt.target, ast.Name):
            continue
        if _annotation_uses_mutable_container(stmt.annotation):
            return (stmt.target.id, stmt.lineno)
    return None


def _annotation_uses_mutable_container(expr: ast.expr) -> bool:
    """Return True when an annotation tree references a mutable container type."""
    for child in ast.walk(expr):
        if isinstance(child, ast.Name) and child.id in _MUTABLE_CONTAINERS:
            return True
        if isinstance(child, ast.Attribute) and child.attr in _MUTABLE_CONTAINERS:
            return True
    return False


def _run_optional_flow_scan(repo_root: Path) -> int:
    """Invoke ``flow health scan`` when available on ``PATH``; return required error count."""
    flow_bin = shutil.which("flow")
    if flow_bin is None:
        sys.stdout.write("[INFO] 'flow' not found on PATH; skipped optional flow health scan.\n")
        return 0
    scan_targets = [name for name in ("skills", "agents", ".agents/rules") if (repo_root / name).is_dir()]
    if not scan_targets:
        return 0
    try:
        proc = subprocess.run(
            [flow_bin, "health", "scan", "--lang", "md", "--format", "json", *scan_targets],
            cwd=repo_root,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        sys.stderr.write("[FAIL] flow health scan timed out after 60s.\n")
        return 1
    if not proc.stdout.strip():
        return 0
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return 0
    required_count = 0
    raw_findings: object = payload.get("findings") if _is_str_dict(payload) else None
    if not _is_any_list(raw_findings):
        return 0
    for item in raw_findings:
        if _is_str_dict(item) and item.get("level") == "required":
            required_count += 1
            sys.stderr.write(
                f"[FAIL] {item.get('file_path')}:{item.get('line')} [{item.get('code')}] {item.get('message')}\n"
            )
    return required_count


def _is_str_dict(value: object) -> TypeGuard[dict[str, Any]]:
    """Narrow an object to ``dict[str, Any]``."""
    return isinstance(value, dict)


def _is_any_list(value: object) -> TypeGuard[list[Any]]:
    """Narrow an object to ``list[Any]``."""
    return isinstance(value, list)


def _relative_posix(path: Path, repo_root: Path) -> str:
    """Return ``path`` relative to ``repo_root`` using POSIX separators."""
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


if __name__ == "__main__":
    raise SystemExit(main())
