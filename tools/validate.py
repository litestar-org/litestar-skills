"""Validate manifests, OpenCode plugin, subagents, skills, packs, links, and layout."""

from __future__ import annotations

import json
import re
import sys
import tomllib as _tomllib
from pathlib import Path
from typing import Any, TypeGuard

__all__ = [
    "ALLOWED_ANTIGRAVITY_PLUGIN_KEYS",
    "ALLOWED_PACK_KEYS",
    "ALLOWED_PACK_META_KEYS",
    "ALLOWED_PACK_RULE_LEVELS",
    "BUMPVERSION_EXPECTED_FILES",
    "FENCED_BLOCK_RE",
    "FORBIDDEN_DESCRIPTION_TERMS",
    "FRONTMATTER_RE",
    "INLINE_CODE_RE",
    "MAX_DESCRIPTION_CHARS",
    "MAX_REFERENCE_BYTES",
    "MAX_REFERENCE_LINES_WITHOUT_TOC",
    "MAX_SKILL_BYTES",
    "MD_LINK_RE",
    "PLUGIN_ID",
    "REPO_NAME",
    "REPO_ROOT",
    "RETIRED_SPRAWL_PATHS",
    "main",
    "parse_simple_frontmatter",
    "validate_anti_sprawl",
    "validate_manifests",
    "validate_markdown_links",
    "validate_opencode_plugin",
    "validate_packs",
    "validate_repository",
    "validate_skills",
    "validate_subagents",
]

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ID = "litestar"
REPO_NAME = "litestar-skills"
MAX_SKILL_BYTES = 7_500
MAX_REFERENCE_BYTES = 12_000
MAX_REFERENCE_LINES_WITHOUT_TOC = 100
MAX_DESCRIPTION_CHARS = 240
ALLOWED_ANTIGRAVITY_PLUGIN_KEYS: frozenset[str] = frozenset(
    {
        "$schema",
        "author",
        "category",
        "description",
        "disabled",
        "displayName",
        "homepage",
        "keywords",
        "license",
        "logo",
        "name",
        "repository",
        "skills",
        "suggestedPrompts",
        "version",
    }
)
ALLOWED_PACK_KEYS: frozenset[str] = frozenset(
    {
        "pack",
        "rules",
        "retired_symbols",
        "forbidden_imports",
        "fakes",
        "settings",
    }
)
ALLOWED_PACK_META_KEYS: frozenset[str] = frozenset(
    {
        "name",
        "detect_dependencies",
        "languages",
    }
)
ALLOWED_PACK_RULE_LEVELS: frozenset[str] = frozenset({"required", "scored", "advisory", "off"})
FORBIDDEN_DESCRIPTION_TERMS = (
    "Auto-activate",
    "Produces",
    "Expert knowledge",
    "Comprehensive",
)
RETIRED_SPRAWL_PATHS = (
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".github/agents",
    ".cursor-plugin",
    ".claude-plugin/INSTALL.md",
    ".codex",
    "docs/policy.md",
    "docs/roadmap.md",
    "hooks",
    "hooks.json",
    "rules",
    "templates",
    "mcp-servers",
    ".oxlintrc.json",
    "plugins",
    "commands",
    "agents/claude",
    ".opencode/agents",
    ".opencode/INSTALL.md",
    "tools/agent-sources",
    "tools/generate-agents.py",
    "tools/sync-codex-package.py",
    "tools/sync-codex-package.sh",
    "tools/sync-manifests.py",
    "tools/validate-codex-manifest.py",
    "tools/validate-skills.py",
    "tools/check-upstream-imports.py",
    "tools/check-sample-kwargs.py",
    "tools/check-skill-snippets.py",
    "tools/install.sh",
    "tools/install.ps1",
    "tools/uninstall.sh",
    "skills/litestar-build",
    "skills/litestar-styleguide",
    "skills/litestar-testing",
)
BUMPVERSION_EXPECTED_FILES = {
    "package.json",
    "plugin.json",
    ".claude-plugin/plugin.json",
    ".claude-plugin/marketplace.json",
    ".codex-plugin/plugin.json",
}
FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?(.*)$", re.DOTALL)
FENCED_BLOCK_RE = re.compile(r"^(`{3,})[^\n]*\n.*?\n\1[ \t]*$", re.MULTILINE | re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
TOC_ANCHOR_RE = re.compile(r"^\s*[-*]\s+\[[^\]]+\]\(#[^)]+\)", re.MULTILINE)


def parse_simple_frontmatter(raw: str) -> tuple[dict[str, str | list[str]], str] | None:
    """Parse YAML frontmatter supporting single-line scalars and simple string lists."""
    match = FRONTMATTER_RE.match(raw)
    if not match:
        return None
    fm_block, body = match.group(1), match.group(2)
    result: dict[str, str | list[str]] = {}
    current_list_key: str | None = None
    for line in fm_block.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- "):
            if current_list_key is None:
                return None
            item = stripped[2:].strip().strip('"').strip("'")
            existing = result.get(current_list_key)
            if isinstance(existing, list):
                existing.append(item)
            continue
        if ":" not in line:
            return None
        key, _, val = line.partition(":")
        key = key.strip()
        val = val.strip()
        if not val:
            result[key] = []
            current_list_key = key
        else:
            current_list_key = None
            result[key] = val.strip('"').strip("'")
    return result, body


def validate_manifests(repo_root: Path, errors: list[str]) -> None:
    """Validate version sync and harness contracts across the 6 versioned manifests."""
    pyproject_path = repo_root / "pyproject.toml"
    if not pyproject_path.is_file():
        errors.append(f"Missing required manifest: {pyproject_path}")
        return
    try:
        pyproject_data: dict[str, Any] = _tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    except (_tomllib.TOMLDecodeError, OSError) as exc:
        errors.append(f"Invalid TOML in {pyproject_path}: {exc}")
        return

    project_raw = pyproject_data.get("project")
    project_table = project_raw if _is_str_dict(project_raw) else {}
    expected_version = project_table.get("version")
    if not isinstance(expected_version, str) or not expected_version:
        errors.append("pyproject.toml missing project.version")
        return
    if project_table.get("name") != REPO_NAME:
        errors.append(f"pyproject.toml project.name must be {REPO_NAME!r}")

    tool_raw = pyproject_data.get("tool")
    tool_table = tool_raw if _is_str_dict(tool_raw) else {}
    bump_raw = tool_table.get("bumpversion")
    bump_table = bump_raw if _is_str_dict(bump_raw) else {}
    files_raw = bump_table.get("files")
    files_list = files_raw if _is_any_list(files_raw) else []
    bumpversion_files: set[str] = set()
    for item in files_list:
        if _is_str_dict(item):
            filename = item.get("filename")
            if isinstance(filename, str):
                bumpversion_files.add(filename)

    missing_bump_files = BUMPVERSION_EXPECTED_FILES - bumpversion_files
    if missing_bump_files:
        errors.append(f"pyproject.toml [[tool.bumpversion.files]] missing manifests: {sorted(missing_bump_files)}")
    extra_bump_files = bumpversion_files - (BUMPVERSION_EXPECTED_FILES | {"pyproject.toml"})
    if extra_bump_files:
        errors.append(f"pyproject.toml [[tool.bumpversion.files]] has unexpected manifests: {sorted(extra_bump_files)}")

    pkg_data = _load_json(repo_root / "package.json", errors)
    if pkg_data is not None:
        if pkg_data.get("name") != REPO_NAME:
            errors.append(f"package.json name must be {REPO_NAME!r}")
        if pkg_data.get("version") != expected_version:
            errors.append(f"package.json version {pkg_data.get('version')!r} != {expected_version!r}")
        if pkg_data.get("main") != f".opencode/plugins/{PLUGIN_ID}.js":
            errors.append(f"package.json main must be '.opencode/plugins/{PLUGIN_ID}.js'")
        exports_raw = pkg_data.get("exports")
        expected_export = f"./.opencode/plugins/{PLUGIN_ID}.js"
        if not _is_str_dict(exports_raw):
            errors.append("package.json missing 'exports' object for OpenCode V2")
        else:
            for exp_key in (".", "./server"):
                if exports_raw.get(exp_key) != expected_export:
                    errors.append(f"package.json exports[{exp_key!r}] must be {expected_export!r}")

    agy_plugin = _load_json(repo_root / "plugin.json", errors)
    if agy_plugin is not None:
        if agy_plugin.get("name") != PLUGIN_ID:
            errors.append(f"plugin.json name must be {PLUGIN_ID!r}")
        if agy_plugin.get("version") != expected_version:
            errors.append(f"plugin.json version {agy_plugin.get('version')!r} != {expected_version!r}")
        for required_key in ("$schema", "displayName", "description"):
            if not agy_plugin.get(required_key):
                errors.append(f"plugin.json missing required field {required_key!r}")
        disallowed_keys = sorted(set(agy_plugin.keys()) - ALLOWED_ANTIGRAVITY_PLUGIN_KEYS)
        if disallowed_keys:
            errors.append(f"plugin.json disallowed Antigravity manifest keys: {disallowed_keys}")
        agy_logo = agy_plugin.get("logo")
        if isinstance(agy_logo, str):
            _validate_logo_path(repo_root, "plugin.json", agy_logo, errors)

    claude_plugin = _load_json(repo_root / ".claude-plugin" / "plugin.json", errors)
    if claude_plugin is not None:
        if claude_plugin.get("name") != PLUGIN_ID:
            errors.append(f".claude-plugin/plugin.json name must be {PLUGIN_ID!r}")
        if claude_plugin.get("version") != expected_version:
            errors.append(
                f".claude-plugin/plugin.json version {claude_plugin.get('version')!r} != {expected_version!r}"
            )
        for forbidden_key in ("hooks", "skills", "commands"):
            if forbidden_key in claude_plugin:
                errors.append(f".claude-plugin/plugin.json must not declare {forbidden_key!r}")

    claude_mp = _load_json(repo_root / ".claude-plugin" / "marketplace.json", errors)
    if claude_mp is not None:
        plugins = claude_mp.get("plugins")
        if not _is_any_list(plugins) or len(plugins) != 1 or not _is_str_dict(plugins[0]):
            errors.append(".claude-plugin/marketplace.json must contain a single plugin entry")
        else:
            entry = plugins[0]
            if entry.get("name") != PLUGIN_ID:
                errors.append(f".claude-plugin/marketplace.json plugin name must be {PLUGIN_ID!r}")
            if entry.get("version") != expected_version:
                errors.append(
                    f".claude-plugin/marketplace.json version {entry.get('version')!r} != {expected_version!r}"
                )
            if entry.get("source") != "./":
                errors.append(".claude-plugin/marketplace.json source must be './'")
            if "commands" in entry:
                errors.append(".claude-plugin/marketplace.json must not declare 'commands'")

    _validate_codex_manifests(repo_root, expected_version, errors)


def validate_opencode_plugin(repo_root: Path, errors: list[str]) -> None:
    """Validate the slim OpenCode V2 plugin registers skills and agent without commands or hooks."""
    opencode_plugin = repo_root / ".opencode" / "plugins" / f"{PLUGIN_ID}.js"
    if not opencode_plugin.is_file():
        errors.append(f"Missing .opencode/plugins/{PLUGIN_ID}.js")
        return
    js_text = opencode_plugin.read_text(encoding="utf-8")
    if "node:fs" not in js_text or "node:path" not in js_text:
        errors.append(f".opencode/plugins/{PLUGIN_ID}.js must use in-process node:fs and node:path")
    if f'id: "{PLUGIN_ID}"' not in js_text or "async setup(ctx)" not in js_text:
        errors.append(
            f".opencode/plugins/{PLUGIN_ID}.js must export OpenCode V2 {{ id: '{PLUGIN_ID}', async setup(ctx) }}"
        )
    for required_token in ("ctx?.skill?.transform", "ctx?.agent?.transform", "editor.update"):
        if required_token not in js_text:
            errors.append(f".opencode/plugins/{PLUGIN_ID}.js missing required token {required_token!r}")
    for forbidden_label, pattern in (
        ("command.transform", r"\bcommand\??\.transform\b"),
        ("session.hook", r"\bsession\??\.hook\b"),
    ):
        if re.search(pattern, js_text):
            errors.append(f".opencode/plugins/{PLUGIN_ID}.js must not register {forbidden_label!r}")


def validate_subagents(repo_root: Path, errors: list[str]) -> None:
    """Validate Markdown subagents under ``agents/``."""
    agents_dir = repo_root / "agents"
    if not agents_dir.is_dir():
        errors.append("Missing agents/ directory")
        return

    md_agents = sorted(agents_dir.glob("*.md"))
    if not md_agents:
        errors.append("No subagent .md files found in agents/")
        return

    for md_path in md_agents:
        raw = md_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        parsed = parse_simple_frontmatter(raw)
        if parsed is None:
            errors.append(f"{md_path}: invalid or missing YAML frontmatter")
            continue
        fm, body = parsed
        stem = md_path.stem
        if fm.get("name") != stem:
            errors.append(f"{md_path}: frontmatter name {fm.get('name')!r} != {stem!r}")
        if not isinstance(fm.get("description"), str) or not fm.get("description"):
            errors.append(f"{md_path}: missing non-empty description")
        if fm.get("model") != "inherit":
            errors.append(f"{md_path}: model must be 'inherit'")
        if fm.get("mainAgent") != "false":
            errors.append(f"{md_path}: mainAgent must be false")
        if fm.get("subagent") != "true":
            errors.append(f"{md_path}: subagent must be true")
        if fm.get("readonly") != "true":
            errors.append(f"{md_path}: readonly must be true")
        if fm.get("inheritMcp") != "false":
            errors.append(f"{md_path}: inheritMcp must be false")
        if fm.get("commandExecutionPolicy") not in {"sandbox", "off"}:
            errors.append(f"{md_path}: commandExecutionPolicy must be 'sandbox' or 'off'")

        for list_key in ("disallowedTools", "skills"):
            val = fm.get(list_key)
            if not isinstance(val, list) or not val:
                errors.append(f"{md_path}: {list_key!r} must be a non-empty YAML list")

        disallowed_list = fm.get("disallowedTools")
        if isinstance(disallowed_list, list) and "Agent" not in disallowed_list:
            errors.append(f"{md_path}: disallowedTools must include 'Agent' to prevent child subagent spawning")

        skills_list = fm.get("skills")
        if isinstance(skills_list, list):
            for skill_name in skills_list:
                if not (repo_root / "skills" / skill_name / "SKILL.md").is_file():
                    errors.append(f"{md_path}: references unknown skill {skill_name!r}")

        stripped_code = FENCED_BLOCK_RE.sub("", body)
        h1_matches = re.findall(r"^# .+$", stripped_code, flags=re.MULTILINE)
        h2_plus_matches = re.findall(r"^#{2,} .+$", stripped_code, flags=re.MULTILINE)
        if not h1_matches:
            errors.append(f"{md_path}: subagent body must contain '# ' H1 sections")
        if h2_plus_matches:
            errors.append(f"{md_path}: subagent body must use only '# ' H1 headings, found H2+")


def validate_skills(repo_root: Path, errors: list[str]) -> None:
    """Validate skill byte caps, frontmatter flags, descriptions, and flat references."""
    skills_dir = repo_root / "skills"
    if not skills_dir.is_dir():
        errors.append("Missing skills/ directory")
        return

    skill_dirs = sorted(p for p in skills_dir.iterdir() if p.is_dir())
    if not skill_dirs:
        errors.append("No skill directories found in skills/")
        return

    for skill_dir in skill_dirs:
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.is_file():
            errors.append(f"Missing SKILL.md in {skill_dir}")
            continue
        raw_bytes = skill_md.read_bytes().replace(b"\r\n", b"\n")
        if len(raw_bytes) >= MAX_SKILL_BYTES:
            errors.append(f"{skill_md}: size {len(raw_bytes)} bytes exceeds {MAX_SKILL_BYTES} byte limit")
        raw_text = raw_bytes.decode("utf-8")
        parsed = parse_simple_frontmatter(raw_text)
        if parsed is None:
            errors.append(f"{skill_md}: invalid or missing YAML frontmatter")
            continue
        fm, body = parsed
        if fm.get("name") != skill_dir.name:
            errors.append(f"{skill_md}: frontmatter name {fm.get('name')!r} != directory {skill_dir.name!r}")
        desc = fm.get("description")
        if not isinstance(desc, str) or not desc:
            errors.append(f"{skill_md}: missing description")
        else:
            if desc in {">", ">-", "|", "|-"} or "\n" in desc:
                errors.append(f"{skill_md}: description must be a single-line quoted string")
            if "Use when" not in desc:
                errors.append(f"{skill_md}: description must include 'Use when'")
            if "Don't use for" not in desc:
                errors.append(f'{skill_md}: description must include "Don\'t use for"')
            if len(desc) > MAX_DESCRIPTION_CHARS:
                errors.append(f"{skill_md}: description length {len(desc)} > {MAX_DESCRIPTION_CHARS}")
            for forbidden in FORBIDDEN_DESCRIPTION_TERMS:
                if forbidden.lower() in desc.lower():
                    errors.append(f"{skill_md}: description contains forbidden phrase {forbidden!r}")

        if fm.get("license") != "MIT":
            errors.append(f"{skill_md}: must set 'license: MIT'")
        if fm.get("user-invocable") != "false":
            errors.append(f"{skill_md}: must set 'user-invocable: false'")
        if fm.get("disable-slash-command") != "true":
            errors.append(f"{skill_md}: must set 'disable-slash-command: true'")

        refs_dir = skill_dir / "references"
        if refs_dir.is_dir():
            for child in sorted(refs_dir.iterdir()):
                if child.is_dir():
                    errors.append(f"{child}: references/ must be flat (no subdirectories)")
                    continue
                if child.suffix != ".md":
                    continue
                ref_bytes = child.read_bytes().replace(b"\r\n", b"\n")
                if len(ref_bytes) > MAX_REFERENCE_BYTES:
                    errors.append(f"{child}: size {len(ref_bytes)} bytes exceeds {MAX_REFERENCE_BYTES} byte limit")
                ref_text = ref_bytes.decode("utf-8")
                rel_ref = f"references/{child.name}"
                if rel_ref not in body:
                    errors.append(f"{skill_md}: reference {rel_ref!r} is not linked from SKILL.md")
                line_count = len(ref_text.splitlines())
                if line_count > MAX_REFERENCE_LINES_WITHOUT_TOC and not _has_contents_toc(ref_text):
                    errors.append(
                        f"{child}: has {line_count} lines (> {MAX_REFERENCE_LINES_WITHOUT_TOC}) "
                        "and must include a contents list with #anchor links near the top"
                    )


def validate_markdown_links(repo_root: Path, errors: list[str]) -> None:
    """Validate relative Markdown links resolve inside repo_root and never cross skill boundaries."""
    md_files: list[Path] = []
    for top_doc in ("README.md", "CONTRIBUTING.md"):
        candidate = repo_root / top_doc
        if candidate.is_file():
            md_files.append(candidate)
    for folder in ("skills", "agents", ".agents/rules"):
        base = repo_root / folder
        if base.is_dir():
            md_files.extend(sorted(base.rglob("*.md")))

    resolved_root = repo_root.resolve()
    skills_root = (repo_root / "skills").resolve()
    for md_file in md_files:
        text = md_file.read_text(encoding="utf-8").replace("\r\n", "\n")
        scrubbed = INLINE_CODE_RE.sub("", FENCED_BLOCK_RE.sub("", text))
        owning_skill_root = _owning_skill_root(md_file.resolve(), skills_root)
        for match in MD_LINK_RE.finditer(scrubbed):
            raw_target = match.group(1).strip()
            if not raw_target or raw_target.startswith(("#", "http://", "https://", "mailto:")):
                continue
            target_path_str = raw_target.split("#", 1)[0].split("?", 1)[0].strip()
            if not target_path_str:
                continue
            resolved_target = (md_file.parent / target_path_str).resolve()
            try:
                resolved_target.relative_to(resolved_root)
            except ValueError:
                errors.append(f"{md_file}: link {raw_target!r} escapes repository root")
                continue
            if owning_skill_root is not None:
                try:
                    resolved_target.relative_to(owning_skill_root)
                except ValueError:
                    errors.append(
                        f"{md_file}: link {raw_target!r} escapes skill directory {owning_skill_root.name!r}; "
                        "skills must stay self-contained"
                    )
                    continue
            if not resolved_target.exists():
                errors.append(f"{md_file}: broken relative link {raw_target!r}")


def validate_anti_sprawl(repo_root: Path, errors: list[str]) -> None:
    """Validate absence of retired sprawl paths and private lockfile URLs."""
    for rel_path in RETIRED_SPRAWL_PATHS:
        candidate = repo_root / rel_path
        if candidate.exists():
            errors.append(f"Retired sprawl path must not exist: {rel_path}")

    skills_dir = repo_root / "skills"
    if skills_dir.is_dir():
        for legacy_openai in sorted(skills_dir.glob("*/agents/openai.yaml")):
            errors.append(f"Retired sprawl path must not exist: {legacy_openai.relative_to(repo_root).as_posix()}")

    uv_lock = repo_root / "uv.lock"
    if uv_lock.is_file():
        lock_text = uv_lock.read_text(encoding="utf-8")
        for url in re.findall(r'https?://[^\s"\']+', lock_text):
            if not (url.startswith("https://pypi.org/") or url.startswith("https://files.pythonhosted.org/")):
                errors.append(f"uv.lock contains non-PyPI URL: {url}")


def validate_packs(repo_root: Path, errors: list[str]) -> None:
    """Validate declarative pure-TOML rule packs under ``packs/*.toml``."""
    packs_dir = repo_root / "packs"
    if not packs_dir.is_dir():
        return
    pack_files = sorted(packs_dir.glob("*.toml"))
    if not pack_files:
        errors.append("packs/ directory exists but contains no .toml manifests")
        return
    seen_names: set[str] = set()
    for pack_path in pack_files:
        try:
            data: dict[str, Any] = _tomllib.loads(pack_path.read_text(encoding="utf-8"))
        except (_tomllib.TOMLDecodeError, OSError) as exc:
            errors.append(f"Invalid TOML in {pack_path}: {exc}")
            continue
        unknown_top = sorted(set(data.keys()) - ALLOWED_PACK_KEYS)
        if unknown_top:
            errors.append(f"{pack_path}: unknown top-level pack keys {unknown_top}")
        meta = data.get("pack")
        if not _is_str_dict(meta):
            errors.append(f"{pack_path}: missing [pack] metadata table")
        else:
            unknown_meta = sorted(set(meta.keys()) - ALLOWED_PACK_META_KEYS)
            if unknown_meta:
                errors.append(f"{pack_path}: unknown [pack] keys {unknown_meta}")
            pack_name = meta.get("name")
            if not isinstance(pack_name, str) or not pack_name.strip():
                errors.append(f"{pack_path}: [pack].name must be a non-empty string")
            elif pack_name in seen_names:
                errors.append(f"{pack_path}: duplicate pack name {pack_name!r}")
            else:
                seen_names.add(pack_name)
            detect = meta.get("detect_dependencies")
            if not _is_any_list(detect) or not detect or not all(isinstance(d, str) and d.strip() for d in detect):
                errors.append(f"{pack_path}: [pack].detect_dependencies must be a non-empty list of strings")
            langs = meta.get("languages")
            if langs is not None and (
                not _is_any_list(langs) or not all(isinstance(x, str) and x.strip() for x in langs)
            ):
                errors.append(f"{pack_path}: [pack].languages must be a list of strings")

        rules = data.get("rules")
        if rules is not None:
            if not _is_str_dict(rules):
                errors.append(f"{pack_path}: [rules] must be a table")
            else:
                for code, level in rules.items():
                    if not isinstance(level, str) or level.lower() not in ALLOWED_PACK_RULE_LEVELS:
                        errors.append(f"{pack_path}: invalid rule level {level!r} for {code!r}")

        retired = data.get("retired_symbols")
        if retired is not None and (
            not _is_any_list(retired) or not all(isinstance(item, str) and item.strip() for item in retired)
        ):
            errors.append(f"{pack_path}: retired_symbols must be a list of non-empty strings")

        forbidden = data.get("forbidden_imports")
        if forbidden is not None:
            if not _is_str_dict(forbidden):
                errors.append(f"{pack_path}: [forbidden_imports] must be a table")
            else:
                for glob_key, targets in forbidden.items():
                    if not _is_any_list(targets) or not all(isinstance(t, str) and t.strip() for t in targets):
                        errors.append(f"{pack_path}: forbidden_imports[{glob_key!r}] must be a list of strings")

        fakes = data.get("fakes")
        if fakes is not None:
            if not _is_str_dict(fakes):
                errors.append(f"{pack_path}: [fakes] must be a table")
            else:
                for target, entry in fakes.items():
                    if isinstance(entry, str):
                        if not entry.strip():
                            errors.append(f"{pack_path}: fakes[{target!r}] must be non-empty")
                    elif _is_str_dict(entry):
                        fake_val = entry.get("fake")
                        if not isinstance(fake_val, str) or not fake_val.strip():
                            errors.append(f"{pack_path}: fakes[{target!r}].fake must be a non-empty string")
                        unknown_fake_keys = sorted(set(entry.keys()) - {"fake", "note", "language"})
                        if unknown_fake_keys:
                            errors.append(f"{pack_path}: fakes[{target!r}] unknown keys {unknown_fake_keys}")
                    else:
                        errors.append(f"{pack_path}: fakes[{target!r}] must be a string or table")


def validate_repository(repo_root: Path = REPO_ROOT) -> list[str]:
    """Run all repository validation checks and return collected error messages."""
    errors: list[str] = []
    validate_manifests(repo_root, errors)
    validate_opencode_plugin(repo_root, errors)
    validate_subagents(repo_root, errors)
    validate_skills(repo_root, errors)
    validate_packs(repo_root, errors)
    validate_markdown_links(repo_root, errors)
    validate_anti_sprawl(repo_root, errors)
    return errors


def main() -> int:
    """CLI entry point for repository validation."""
    errors = validate_repository(REPO_ROOT)
    if errors:
        for err in errors:
            sys.stderr.write(f"ERROR: {err}\n")
        sys.stderr.write(f"\nValidation failed with {len(errors)} error(s).\n")
        return 1
    sys.stdout.write("All manifests, OpenCode plugin, subagents, skills, packs, and links validated.\n")
    return 0


def _validate_codex_manifests(repo_root: Path, expected_version: str, errors: list[str]) -> None:
    """Validate the Codex plugin manifest and minimal Codex marketplace descriptor."""
    codex_plugin = _load_json(repo_root / ".codex-plugin" / "plugin.json", errors)
    if codex_plugin is not None:
        if codex_plugin.get("name") != PLUGIN_ID:
            errors.append(f".codex-plugin/plugin.json name must be {PLUGIN_ID!r}")
        if codex_plugin.get("version") != expected_version:
            errors.append(f".codex-plugin/plugin.json version {codex_plugin.get('version')!r} != {expected_version!r}")
        if codex_plugin.get("skills") not in ("./skills", "./skills/"):
            errors.append(".codex-plugin/plugin.json skills must be './skills/'")
        if "hooks" in codex_plugin:
            errors.append(".codex-plugin/plugin.json must not declare 'hooks'")
        interface = codex_plugin.get("interface")
        if _is_str_dict(interface):
            codex_logo = interface.get("logo")
            if isinstance(codex_logo, str):
                _validate_logo_path(repo_root, ".codex-plugin/plugin.json", codex_logo, errors)

    agents_mp = _load_json(repo_root / ".agents" / "plugins" / "marketplace.json", errors)
    if agents_mp is not None:
        plugins = agents_mp.get("plugins")
        if not _is_any_list(plugins) or len(plugins) != 1 or not _is_str_dict(plugins[0]):
            errors.append(".agents/plugins/marketplace.json must contain a single plugin entry")
        else:
            entry = plugins[0]
            if entry.get("name") != PLUGIN_ID:
                errors.append(f".agents/plugins/marketplace.json plugin name must be {PLUGIN_ID!r}")
            if "version" in entry:
                errors.append(".agents/plugins/marketplace.json should omit duplicate 'version'")
            source = entry.get("source")
            if not _is_str_dict(source) or source.get("path") != "./":
                errors.append(".agents/plugins/marketplace.json source.path must be './'")


def _owning_skill_root(md_path: Path, skills_root: Path) -> Path | None:
    """Return ``skills/<name>`` when ``md_path`` lives inside a skill directory."""
    try:
        rel = md_path.relative_to(skills_root)
    except ValueError:
        return None
    if len(rel.parts) < 2:
        return None
    return skills_root / rel.parts[0]


def _has_contents_toc(ref_text: str) -> bool:
    """Return True when the first 40 lines contain a bulleted ``#anchor`` contents list."""
    head = "\n".join(ref_text.splitlines()[:40])
    return bool(TOC_ANCHOR_RE.search(head))


def _validate_logo_path(repo_root: Path, manifest_label: str, logo: str, errors: list[str]) -> None:
    """Verify a manifest logo path stays inside repo_root and points to a file."""
    resolved = (repo_root / logo).resolve()
    try:
        resolved.relative_to(repo_root.resolve())
    except ValueError:
        errors.append(f"{manifest_label} logo path escapes repository root: {logo}")
        return
    if not resolved.is_file():
        errors.append(f"{manifest_label} logo file is missing: {logo}")


def _is_str_dict(val: object) -> TypeGuard[dict[str, Any]]:
    """Return True when val is a dictionary with string keys."""
    return isinstance(val, dict)


def _is_any_list(val: object) -> TypeGuard[list[Any]]:
    """Return True when val is a list."""
    return isinstance(val, list)


def _load_json(path: Path, errors: list[str]) -> dict[str, Any] | None:
    """Load a JSON object from disk and append an error on failure."""
    if not path.is_file():
        errors.append(f"Missing required JSON file: {path}")
        return None
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        errors.append(f"Invalid JSON in {path}: {exc}")
        return None
    if not _is_str_dict(data):
        errors.append(f"Expected JSON object in {path}")
        return None
    return data


if __name__ == "__main__":
    raise SystemExit(main())
