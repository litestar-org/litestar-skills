"""Verify skill code samples, upstream APIs, and prose hygiene in one pass.

Walks Markdown files under ``skills/``, ``agents/``, ``.agents/rules/``, and
``README.md``, parsing each fenced Python block once to check:

- Upstream imports resolve against installed packages (fail on missing root
  packages when ``--strict-missing`` is passed).
- Keyword arguments in calls to imported upstream symbols match the installed
  signature.
- Python and TS/JS snippet hygiene (silent catches, bare except, mutable
  containers on ``msgspec.Struct(..., gc=False)``, ``: any`` annotations).
- Prose hygiene (retired symbols from ``packs/*.toml``, filler phrasing,
  count-prefixed headings, leaked review ceremony, and Sphinx rST roles in
  Markdown).
"""

from __future__ import annotations

import argparse
import ast
import importlib
import inspect
import json
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple, TypeGuard

__all__ = (
    "EXEMPT_PRAGMAS",
    "Finding",
    "ImportRef",
    "check_file",
    "check_repository",
    "classify_import",
    "compile_retired_pattern",
    "load_manifest_import_roots",
    "load_pack_retired_symbols",
    "main",
    "verify_import",
)

REPO_ROOT = Path(__file__).resolve().parent.parent
UPSTREAM_MANIFEST = REPO_ROOT / "tools" / "upstream-releases.toml"
EXEMPT_PRAGMAS = (
    "pragma: prerelease-example",
    "pragma: legacy-example",
    "pragma: anti-pattern-example",
)
_ANCILLARY_ROOTS = frozenset({"dishka", "sqlalchemy"})
_MUTABLE_CONTAINERS = frozenset({"dict", "list", "set", "bytearray", "defaultdict", "deque"})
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
_DOCS_HEADING_BACKTICK_RE = re.compile(r"^#{2,3}\s+.*`[^`]+`")
_ZENSICAL_ROOT_SCHEME_RE = re.compile(r":root:not\(\[data-md-color-scheme")
_BAD_COMMENT_RE = re.compile(r"^\s*(?:#|//)\s*Bad\b", re.IGNORECASE)
_GOOD_COMMENT_RE = re.compile(r"^\s*(?:#|//)\s*Good\b", re.IGNORECASE)


class ImportRef(NamedTuple):
    """One ``from X import Y`` or ``import X`` statement extracted from a code block."""

    file: Path
    line_in_file: int
    module: str
    name: str | None
    raw: str


@dataclass(frozen=True, slots=True)
class Finding:
    """One skill validation violation."""

    path: Path
    line: int
    code: str
    message: str


@dataclass(slots=True)
class CheckStats:
    """Counters collected while scanning a repository."""

    files: int = 0
    python_blocks: int = 0
    exempt_blocks: int = 0
    imports_checked: int = 0
    missing_libs: set[str] | None = None
    partial_libs: set[str] | None = None


def load_manifest_import_roots(path: Path = UPSTREAM_MANIFEST) -> frozenset[str]:
    """Load audited upstream import roots from ``tools/upstream-releases.toml``."""
    if not path.is_file():
        return frozenset()
    with path.open("rb") as file:
        data = tomllib.load(file)
    return frozenset(str(root) for package in data.get("package", []) for root in package.get("imports", []))


def load_pack_retired_symbols(repo_root: Path = REPO_ROOT) -> tuple[str, ...]:
    """Load deduplicated ``retired_symbols`` entries declared across ``packs/*.toml``."""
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


def compile_retired_pattern(token: str) -> re.Pattern[str]:
    """Compile a word-boundary-aware regex for one retired symbol token."""
    prefix = r"(?<!\w)" if token and (token[0].isalnum() or token[0] == "_") else ""
    suffix = r"(?!\w)" if token and (token[-1].isalnum() or token[-1] == "_") else ""
    return re.compile(f"{prefix}{re.escape(token)}{suffix}")


def verify_import(ref: ImportRef, module_cache: dict[str, object | str] | None = None) -> str | None:
    """Return ``None`` if ``ref`` resolves against installed packages, else an error message."""
    cache = module_cache if module_cache is not None else {}
    if ref.module in cache:
        cached = cache[ref.module]
        if isinstance(cached, str):
            return cached
        mod: object = cached
    else:
        try:
            mod = importlib.import_module(ref.module)
        except ModuleNotFoundError as exc:
            failing_name = exc.name or ""
            if failing_name == ref.module or failing_name in _parent_chain(ref.module):
                error = f"module {ref.module!r} does not exist"
            else:
                error = f"library not importable ({type(exc).__name__}: {exc})"
            cache[ref.module] = error
            return error
        except ImportError as exc:
            error = f"library not importable ({type(exc).__name__}: {exc})"
            cache[ref.module] = error
            return error
        cache[ref.module] = mod

    if ref.name is None or ref.name == "*":
        return None
    try:
        has_attr = hasattr(mod, ref.name)
    except ImportError as exc:
        return f"library not importable ({type(exc).__name__}: {exc})"
    if not has_attr:
        return f"module {ref.module!r} has no attribute {ref.name!r}"
    return None


def classify_import(
    ref: ImportRef,
    module_cache: dict[str, object | str],
    *,
    strict_missing: bool,
) -> tuple[str, str]:
    """Classify one import as ``ok``, ``missing``, ``partial``, or ``violation``."""
    error = verify_import(ref, module_cache)
    if error is None:
        return ("ok", "")

    root = ref.module.split(".")[0]
    root_missing = False
    try:
        importlib.import_module(root)
    except ImportError:
        root_missing = True

    if root_missing:
        if strict_missing:
            return ("violation", f"target library {root!r} is not installed")
        return ("missing", root)
    if "library not importable" in error:
        return ("partial", ref.module)
    return ("violation", error)


def check_file(
    path: Path,
    *,
    repo_root: Path = REPO_ROOT,
    retired_symbols: tuple[str, ...] = (),
    compiled_retired: tuple[tuple[str, re.Pattern[str]], ...] | None = None,
    target_roots: frozenset[str] = frozenset(),
    upstream_roots: frozenset[str] = frozenset(),
    check_api: bool = False,
    strict_missing: bool = False,
    module_cache: dict[str, object | str] | None = None,
    stats: CheckStats | None = None,
) -> list[Finding]:
    """Inspect a Markdown file's prose and fenced code blocks in a single pass."""
    rel_posix = _relative_posix(path, repo_root)
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    lines = text.splitlines()
    findings: list[Finding] = []
    retired_patterns = (
        compiled_retired
        if compiled_retired is not None
        else tuple((token, compile_retired_pattern(token)) for token in retired_symbols)
    )
    cache = module_cache if module_cache is not None else {}

    in_frontmatter = bool(lines) and lines[0].strip() == "---"
    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_lang = ""
    fence_info = ""
    fence_start = 0
    fence_buf: list[str] = []

    is_skill_file = rel_posix.startswith("skills/")
    is_docs_skill = rel_posix.startswith("skills/litestar-docs/")
    is_docs_skill_root = rel_posix == "skills/litestar-docs/SKILL.md"
    skip_retired_scan = rel_posix == "README.md"
    active_retired = () if skip_retired_scan else retired_patterns

    if stats is not None:
        stats.files += 1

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
                    retired_patterns=active_retired,
                    check_api=check_api and is_skill_file,
                    target_roots=target_roots,
                    upstream_roots=upstream_roots,
                    strict_missing=strict_missing,
                    module_cache=cache,
                    stats=stats,
                    findings=findings,
                )
                in_fence = False
                fence_buf = []
            else:
                fence_buf.append(line)
            continue

        if not stripped or stripped.startswith("<!--"):
            continue

        _check_prose_line(
            path=path,
            line_no=idx,
            line=line,
            stripped=stripped,
            retired_patterns=active_retired,
            is_docs_skill=is_docs_skill,
            is_docs_skill_root=is_docs_skill_root,
            findings=findings,
        )

    if in_fence:
        findings.append(Finding(path, max(1, fence_start - 1), "unclosed-fence", "Unclosed fenced code block at EOF"))

    return findings


def check_repository(
    repo_root: Path = REPO_ROOT,
    *,
    strict_missing: bool = False,
) -> tuple[list[Finding], CheckStats]:
    """Run import, keyword-argument, snippet, and prose hygiene checks across ``repo_root``."""
    retired = load_pack_retired_symbols(repo_root)
    manifest_roots = load_manifest_import_roots(repo_root / "tools" / "upstream-releases.toml")
    target_roots = manifest_roots | _ANCILLARY_ROOTS
    targets: list[Path] = []
    for folder in ("skills", "agents", ".agents/rules"):
        base = repo_root / folder
        if base.is_dir():
            targets.extend(sorted(base.rglob("*.md")))
    readme = repo_root / "README.md"
    if readme.is_file():
        targets.append(readme)

    compiled_retired = tuple((token, compile_retired_pattern(token)) for token in retired)
    module_cache: dict[str, object | str] = {}
    stats = CheckStats(missing_libs=set(), partial_libs=set())
    findings: list[Finding] = []
    for path in targets:
        findings.extend(
            check_file(
                path,
                repo_root=repo_root,
                compiled_retired=compiled_retired,
                target_roots=target_roots,
                upstream_roots=manifest_roots,
                check_api=True,
                strict_missing=strict_missing,
                module_cache=module_cache,
                stats=stats,
            )
        )
    return findings, stats


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for combined skill checks."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--strict-missing",
        action="store_true",
        help="Fail when a represented target package is not installed.",
    )
    parser.add_argument(
        "--with-flow",
        action="store_true",
        help="Also run 'flow health scan --lang md --format json' when flow is installed on PATH.",
    )
    args = parser.parse_args(argv)

    findings, stats = check_repository(REPO_ROOT, strict_missing=args.strict_missing)
    for finding in findings:
        rel = _relative_posix(finding.path, REPO_ROOT)
        sys.stderr.write(f"[FAIL] {rel}:{finding.line} [{finding.code}] {finding.message}\n")

    if stats.missing_libs:
        count = len(stats.missing_libs)
        noun = "library" if count == 1 else "libraries"
        sys.stderr.write(
            f"\n[WARN] {count} target {noun} not installed; imports rooted in "
            f"{sorted(stats.missing_libs)} were not verified.\n"
        )
        sys.stderr.write("       Install with: uv sync --extra dev --extra validation\n")
    if stats.partial_libs:
        sys.stderr.write(
            f"\n[INFO] {len(stats.partial_libs)} submodule(s) could not be imported (missing transitive extra):\n"
        )
        for mod in sorted(stats.partial_libs):
            sys.stderr.write(f"         - {mod}\n")

    flow_failures = _run_optional_flow_scan(REPO_ROOT) if args.with_flow else 0
    total_errors = len(findings) + flow_failures
    if total_errors:
        sys.stderr.write(f"\n{total_errors} skill check error(s) found.\n")
        return 1
    sys.stdout.write(
        f"[ OK ] checked {stats.imports_checked} imports across {stats.python_blocks} Python blocks "
        f"in {stats.files} files ({stats.exempt_blocks} exempt blocks skipped) — all skill checks passed.\n"
    )
    return 0


def _parent_chain(dotted: str) -> tuple[str, ...]:
    """Return all ancestor module names for a dotted path."""
    parts = dotted.split(".")
    return tuple(".".join(parts[:i]) for i in range(len(parts) - 1, 0, -1))


def _check_fenced_block(
    *,
    path: Path,
    rel_posix: str,
    lang: str,
    info: str,
    start_line: int,
    buf: list[str],
    retired_patterns: tuple[tuple[str, re.Pattern[str]], ...],
    check_api: bool,
    target_roots: frozenset[str],
    upstream_roots: frozenset[str],
    strict_missing: bool,
    module_cache: dict[str, object | str],
    stats: CheckStats | None,
    findings: list[Finding],
) -> None:
    """Validate one fenced code block unless exempted by a pragma."""
    if not buf:
        return
    body = "\n".join(buf)
    if any(pragma in info or pragma in body for pragma in EXEMPT_PRAGMAS):
        if stats is not None and lang in ("py", "python"):
            stats.exempt_blocks += 1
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
        if stats is not None:
            stats.python_blocks += 1
        _check_python_block(
            path=path,
            start_line=start_line,
            buf=buf,
            check_api=check_api,
            target_roots=target_roots,
            upstream_roots=upstream_roots,
            strict_missing=strict_missing,
            module_cache=module_cache,
            stats=stats,
            findings=findings,
        )
    elif lang in ("ts", "tsx", "typescript", "js", "jsx", "javascript"):
        _check_js_ts_block(path=path, lang=lang, start_line=start_line, buf=buf, findings=findings)


def _check_python_block(
    *,
    path: Path,
    start_line: int,
    buf: list[str],
    check_api: bool,
    target_roots: frozenset[str],
    upstream_roots: frozenset[str],
    strict_missing: bool,
    module_cache: dict[str, object | str],
    stats: CheckStats | None,
    findings: list[Finding],
) -> None:
    """Run hygiene, import, and keyword-argument checks on one Python block parsed once."""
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

    tree: ast.AST | None
    try:
        tree = ast.parse(filtered_text)
    except SyntaxError:
        tree = None

    if tree is not None:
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

    if not check_api:
        return

    raw_code = "\n".join(buf)
    if raw_code == filtered_text:
        if tree is None:
            return
        api_tree = tree
    else:
        try:
            api_tree = ast.parse(raw_code)
        except SyntaxError:
            return

    upstream_aliases: dict[str, tuple[str, str]] = {}
    for node in ast.walk(api_tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module is not None:
            line_idx = node.lineno - 1
            raw_line = buf[line_idx].strip() if 0 <= line_idx < len(buf) else ""
            root = node.module.split(".")[0]
            for alias in node.names:
                import_ok = True
                if root in target_roots:
                    ref = ImportRef(path, start_line + line_idx, node.module, alias.name, raw_line)
                    import_ok = _record_import_check(ref, module_cache, strict_missing, stats, findings)
                if root in upstream_roots and import_ok:
                    upstream_aliases[alias.asname or alias.name] = (node.module, alias.name)
        elif isinstance(node, ast.Import):
            line_idx = node.lineno - 1
            raw_line = buf[line_idx].strip() if 0 <= line_idx < len(buf) else ""
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in target_roots:
                    ref = ImportRef(path, start_line + line_idx, alias.name, None, raw_line)
                    _record_import_check(ref, module_cache, strict_missing, stats, findings)

    if not upstream_aliases:
        return

    for node in ast.walk(api_tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        target = upstream_aliases.get(node.func.id)
        if target is None:
            continue
        obj = _resolve_symbol(*target, module_cache)
        if obj is None or not (inspect.isclass(obj) or inspect.isfunction(obj)):
            continue
        accepted = _accepted_keywords(obj)
        if accepted is None:
            continue
        for keyword in node.keywords:
            if keyword.arg is None or keyword.arg in accepted:
                continue
            options = ", ".join(sorted(accepted)) or "no keyword arguments"
            findings.append(
                Finding(
                    path,
                    start_line + node.lineno - 1,
                    "unknown-kwarg",
                    f"{node.func.id}(...) got unknown keyword {keyword.arg!r} (accepts: {options})",
                )
            )


def _check_prose_line(
    *,
    path: Path,
    line_no: int,
    line: str,
    stripped: str,
    retired_patterns: tuple[tuple[str, re.Pattern[str]], ...],
    is_docs_skill: bool,
    is_docs_skill_root: bool,
    findings: list[Finding],
) -> None:
    """Check one non-empty, non-comment Markdown prose line for hygiene violations."""
    ceremony = _CEREMONY_RE.search(line)
    if ceremony:
        findings.append(
            Finding(path, line_no, "leaked-ceremony", f"Leaked review ceremony marker {ceremony.group(0)!r}")
        )

    for token, pattern in retired_patterns:
        if pattern.search(line):
            findings.append(Finding(path, line_no, "retired-symbol", f"References retired symbol {token!r}"))

    if not is_docs_skill and _RST_ROLE_RE.search(line):
        findings.append(Finding(path, line_no, "rst-in-markdown", "Sphinx rST role found in Markdown prose"))

    if _HEADING_COUNT_RE.match(stripped):
        findings.append(Finding(path, line_no, "count-prefixed-heading", "Avoid count-prefixed buzzword headings"))

    if is_docs_skill_root and _DOCS_HEADING_BACKTICK_RE.match(stripped):
        findings.append(
            Finding(
                path,
                line_no,
                "docs-heading-backtick",
                "Avoid inline backticks in H2/H3 prose headings in skills/litestar-docs/SKILL.md",
            )
        )

    prose_only = _INLINE_CODE_RE.sub("", line)
    slop = _AI_SLOP_RE.search(prose_only)
    if slop:
        findings.append(Finding(path, line_no, "prose-filler", f"Avoid filler phrasing {slop.group(0)!r}"))


def _record_import_check(
    ref: ImportRef,
    module_cache: dict[str, object | str],
    strict_missing: bool,
    stats: CheckStats | None,
    findings: list[Finding],
) -> bool:
    """Record one import resolution check and return True when the import resolved cleanly."""
    if stats is not None:
        stats.imports_checked += 1
    classification, detail = classify_import(ref, module_cache, strict_missing=strict_missing)
    if classification == "violation":
        findings.append(Finding(ref.file, ref.line_in_file, "broken-import", f"{ref.raw!r}: {detail}"))
    elif classification == "missing" and stats is not None and stats.missing_libs is not None:
        stats.missing_libs.add(detail)
    elif classification == "partial" and stats is not None and stats.partial_libs is not None:
        stats.partial_libs.add(detail)
    return classification == "ok"


def _resolve_symbol(module: str, name: str, module_cache: dict[str, object | str]) -> object | None:
    """Resolve an imported upstream symbol using ``module_cache``, guarding lazy ``ImportError``."""
    cached = module_cache.get(module)
    if isinstance(cached, str):
        return None
    mod: object
    if cached is not None:
        mod = cached
    else:
        try:
            mod = importlib.import_module(module)
        except ImportError as exc:
            module_cache[module] = str(exc)
            return None
        module_cache[module] = mod
    try:
        return getattr(mod, name, None)
    except ImportError:
        return None


def _accepted_keywords(obj: object) -> set[str] | None:
    """Return accepted keyword names for ``obj``, or ``None`` if it accepts ``**kwargs``."""
    try:
        signature = inspect.signature(obj)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    accepted: set[str] = set()
    has_non_positional = False
    for parameter in signature.parameters.values():
        if parameter.kind is inspect.Parameter.VAR_KEYWORD:
            return None
        if parameter.kind in {inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD}:
            has_non_positional = True
            accepted.add(parameter.name)
    if not has_non_positional and inspect.isclass(obj) and obj.__init__ is not object.__init__:
        try:
            init_sig = inspect.signature(obj.__init__)
        except (TypeError, ValueError):
            return accepted
        for parameter in init_sig.parameters.values():
            if parameter.kind is inspect.Parameter.VAR_KEYWORD:
                return None
            if parameter.kind in {inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD}:
                accepted.add(parameter.name)
    return accepted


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
    """Blank out lines belonging to ``# Bad:`` or ``// Bad:`` demonstration segments."""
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
    return any(
        kw.arg == "gc" and isinstance(kw.value, ast.Constant) and kw.value.value is False for kw in node.keywords
    )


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
    stdout = proc.stdout.strip()
    stderr = proc.stderr.strip()
    if not stdout:
        if proc.returncode != 0:
            detail = f": {stderr}" if stderr else ""
            sys.stderr.write(f"[FAIL] flow health scan exited with status {proc.returncode}{detail}\n")
            return 1
        return 0
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        detail = f" (stderr: {stderr})" if stderr else ""
        sys.stderr.write(f"[FAIL] flow health scan produced invalid JSON (exit {proc.returncode}): {exc.msg}{detail}\n")
        return 1
    raw_findings: object = payload.get("findings") if _is_str_dict(payload) else None
    if not _is_any_list(raw_findings):
        detail = f" (stderr: {stderr})" if stderr else ""
        sys.stderr.write(f"[FAIL] flow health scan JSON missing 'findings' list (exit {proc.returncode}){detail}\n")
        return 1
    required_count = 0
    for item in raw_findings:
        if _is_str_dict(item) and item.get("level") == "required":
            required_count += 1
            sys.stderr.write(
                f"[FAIL] {item.get('file_path')}:{item.get('line')} [{item.get('code')}] {item.get('message')}\n"
            )
    if proc.returncode != 0 and required_count == 0:
        detail = f": {stderr}" if stderr else ""
        sys.stderr.write(f"[FAIL] flow health scan exited with status {proc.returncode}{detail}\n")
        return 1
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
