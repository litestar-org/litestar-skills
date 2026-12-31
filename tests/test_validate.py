"""Tests for the unified repository validator."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tools.validate import (
    MAX_DESCRIPTION_CHARS,
    MAX_REFERENCE_BYTES,
    MAX_SKILL_BYTES,
    PLUGIN_ID,
    REPO_ROOT,
    validate_anti_sprawl,
    validate_manifests,
    validate_markdown_links,
    validate_opencode_plugin,
    validate_packs,
    validate_repository,
    validate_skills,
    validate_subagents,
)


def test_live_repository_passes_validation() -> None:
    """Verify that the live repository checkout passes every validation gate."""
    assert validate_repository(REPO_ROOT) == []


def test_manifest_version_mismatch_and_forbidden_hooks(tmp_path: Path) -> None:
    """Verify manifest version drift and forbidden hooks keys are reported."""
    _write_minimal_repo(tmp_path)
    (tmp_path / "plugin.json").write_text(
        json.dumps(
            {
                "$schema": "https://example.com/schema.json",
                "name": PLUGIN_ID,
                "displayName": "Litestar",
                "version": "9.9.9",
                "description": "Drift",
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": PLUGIN_ID, "version": "0.19.0", "hooks": "./hooks/hooks-claude.json"}),
        encoding="utf-8",
    )
    (tmp_path / ".codex-plugin" / "plugin.json").write_text(
        json.dumps(
            {"name": PLUGIN_ID, "version": "0.19.0", "skills": "./skills/", "hooks": "./hooks/hooks-codex.json"}
        ),
        encoding="utf-8",
    )
    errors: list[str] = []
    validate_manifests(tmp_path, errors)
    assert any("plugin.json version" in err for err in errors)
    assert any(".claude-plugin/plugin.json must not declare 'hooks'" in err for err in errors)
    assert any(".codex-plugin/plugin.json must not declare 'hooks'" in err for err in errors)


def test_antigravity_manifest_rejects_unknown_key_and_bad_logo(tmp_path: Path) -> None:
    """Verify unknown plugin.json keys and missing or escaping logo paths fail."""
    _write_minimal_repo(tmp_path)
    (tmp_path / "plugin.json").write_text(
        json.dumps(
            {
                "$schema": "https://antigravity.google/schemas/v1/plugin.json",
                "name": PLUGIN_ID,
                "displayName": "Litestar",
                "version": "0.19.0",
                "description": "Litestar skills",
                "logo": "assets/missing.svg",
                "unexpectedKey": True,
            }
        ),
        encoding="utf-8",
    )
    errors: list[str] = []
    validate_manifests(tmp_path, errors)
    assert any("disallowed Antigravity manifest keys" in err for err in errors)
    assert any("logo file is missing" in err for err in errors)

    (tmp_path / "plugin.json").write_text(
        json.dumps(
            {
                "$schema": "https://antigravity.google/schemas/v1/plugin.json",
                "name": PLUGIN_ID,
                "displayName": "Litestar",
                "version": "0.19.0",
                "description": "Litestar skills",
                "logo": "../outside.svg",
            }
        ),
        encoding="utf-8",
    )
    escape_errors: list[str] = []
    validate_manifests(tmp_path, escape_errors)
    assert any("logo path escapes repository root" in err for err in escape_errors)


@pytest.mark.parametrize(
    ("command_expr", "session_expr"),
    [
        ("ctx?.command.transform?.(() => {});", "ctx?.session.hook?.('context', () => '');"),
        ("ctx?.command?.transform?.(() => {});", "ctx?.session?.hook?.('context', () => '');"),
    ],
)
def test_opencode_plugin_rejects_commands_and_session_hooks(
    tmp_path: Path,
    command_expr: str,
    session_expr: str,
) -> None:
    """Verify OpenCode plugin validation rejects dotted and optional-chained commands or hooks."""
    _write_minimal_repo(tmp_path)
    plugin = tmp_path / ".opencode" / "plugins" / "litestar.js"
    plugin.write_text(
        'import fs from "node:fs";\nimport path from "node:path";\n'
        'export default { id: "litestar", async setup(ctx) {\n'
        "  ctx?.skill?.transform?.(() => {});\n"
        "  ctx?.agent?.transform?.((editor) => editor.update('a', () => {}));\n"
        f"  {command_expr}\n"
        f"  {session_expr}\n"
        "} };\n",
        encoding="utf-8",
    )
    errors: list[str] = []
    validate_opencode_plugin(tmp_path, errors)
    assert any("command.transform" in err for err in errors)
    assert any("session.hook" in err for err in errors)


def test_skill_validation_enforces_size_flags_description_and_refs(tmp_path: Path) -> None:
    """Verify byte caps, slash flags, description format, and flat/linked/TOC reference checks."""
    _write_minimal_repo(tmp_path)
    skill_dir = tmp_path / "skills" / "litestar"
    bad_desc = "Auto-activate for Litestar. " + ("a" * MAX_DESCRIPTION_CHARS)
    (skill_dir / "SKILL.md").write_text(
        f'---\nname: litestar\ndescription: "{bad_desc}"\n---\n\n' + ("x" * MAX_SKILL_BYTES),
        encoding="utf-8",
    )
    refs_dir = skill_dir / "references"
    refs_dir.mkdir()
    (refs_dir / "nested").mkdir()
    (refs_dir / "orphan.md").write_text("# Orphan\n\n" + ("y" * (MAX_REFERENCE_BYTES + 1)), encoding="utf-8")
    (refs_dir / "long.md").write_text("# Long\n\n" + "\n".join(f"line {i}" for i in range(110)), encoding="utf-8")
    errors: list[str] = []
    validate_skills(tmp_path, errors)
    assert any("exceeds" in err and "SKILL.md" in err for err in errors)
    assert any("Use when" in err for err in errors)
    assert any("Don't use for" in err for err in errors)
    assert any("description length" in err for err in errors)
    assert any("forbidden phrase 'Auto-activate'" in err for err in errors)
    assert any("license: MIT" in err for err in errors)
    assert any("user-invocable: false" in err for err in errors)
    assert any("disable-slash-command: true" in err for err in errors)
    assert any("references/ must be flat" in err for err in errors)
    assert any("orphan.md" in err and "exceeds" in err for err in errors)
    assert any("not linked from SKILL.md" in err for err in errors)
    assert any("must include a contents list" in err for err in errors)


def test_subagent_validation_catches_h2_headings_and_missing_guardrails(tmp_path: Path) -> None:
    """Verify H2 headings, missing inheritMcp, and missing Agent disallow fail."""
    _write_minimal_repo(tmp_path)
    md_agent = tmp_path / "agents" / "litestar-reviewer.md"
    md_agent.write_text(
        md_agent.read_text(encoding="utf-8").replace("inheritMcp: false\n", "").replace("  - Agent\n", "")
        + "\n## Forbidden H2\n",
        encoding="utf-8",
    )
    errors: list[str] = []
    validate_subagents(tmp_path, errors)
    assert any("H1 headings" in err for err in errors)
    assert any("inheritMcp must be false" in err for err in errors)
    assert any("disallowedTools must include 'Agent'" in err for err in errors)


def test_anti_sprawl_and_cross_skill_links(tmp_path: Path) -> None:
    """Verify retired paths, broken links, and cross-skill links are rejected."""
    _write_minimal_repo(tmp_path)
    (tmp_path / "hooks").mkdir()
    other_skill = tmp_path / "skills" / "other"
    other_skill.mkdir(parents=True)
    (other_skill / "SKILL.md").write_text(
        '---\nname: other\ndescription: "Other. Use when testing. Don\'t use for prod."\n'
        "license: MIT\nuser-invocable: false\ndisable-slash-command: true\n---\n\n# Other\n",
        encoding="utf-8",
    )
    (tmp_path / "skills" / "litestar" / "SKILL.md").write_text(
        '---\nname: litestar\ndescription: "Core. Use when testing. Don\'t use for prod."\n'
        "license: MIT\nuser-invocable: false\ndisable-slash-command: true\n---\n\n"
        "See [other](../other/SKILL.md).\n",
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text("Broken [link](missing/file.md).\n", encoding="utf-8")
    errors: list[str] = []
    validate_anti_sprawl(tmp_path, errors)
    validate_markdown_links(tmp_path, errors)
    assert any("Retired sprawl path" in err and "hooks" in err for err in errors)
    assert any("escapes skill directory" in err for err in errors)
    assert any("broken relative link" in err for err in errors)


def test_pack_validation_catches_unknown_keys_and_invalid_levels(tmp_path: Path) -> None:
    """Verify packs/*.toml enforces the Flow health pack schema."""
    _write_minimal_repo(tmp_path)
    (tmp_path / "packs" / "bad.toml").write_text(
        '[pack]\nname = "bad"\nunknown_meta = 1\n\n[rules]\n"py.test" = "bogus"\n',
        encoding="utf-8",
    )
    errors: list[str] = []
    validate_packs(tmp_path, errors)
    assert any("unknown [pack] keys" in err for err in errors)
    assert any("invalid rule level" in err for err in errors)


@pytest.mark.parametrize(
    "retired_skill",
    ["skills/litestar-build", "skills/litestar-styleguide", "skills/litestar-testing"],
)
def test_anti_sprawl_rejects_retired_skills(tmp_path: Path, retired_skill: str) -> None:
    """Verify retired skill directories cannot be reintroduced."""
    _write_minimal_repo(tmp_path)
    (tmp_path / retired_skill).mkdir(parents=True)
    errors: list[str] = []
    validate_anti_sprawl(tmp_path, errors)
    assert any(retired_skill in err for err in errors)


def test_javascript_files_pass_syntax_and_opencode_runtime_smoke() -> None:
    """Verify JS files parse under Node and the OpenCode plugin registers skills and readonly reviewer."""
    node_bin = shutil.which("node")
    assert node_bin is not None, "node must be available on PATH to verify shipped JavaScript"
    for rel_path in (".opencode/plugins/litestar.js", "docs/_static/picker.js"):
        check = subprocess.run([node_bin, "--check", str(REPO_ROOT / rel_path)], capture_output=True, text=True)
        assert check.returncode == 0, check.stderr

    script = (
        "import assert from 'node:assert/strict';"
        "import { pathToFileURL } from 'node:url';"
        "const mod = await import(pathToFileURL(process.argv[1]).href);"
        "const parsed = mod.parseFrontmatter("
        '  \'---\\nname: "demo"\\ndesc: "keep #hash and\\\' quote"\\n'
        '  bare: value # trailing\\nmismatch: "oops\\n---\\nbody\'.replace(/^  /gm, "")'
        ");"
        "assert.equal(parsed.data.name, 'demo');"
        'assert.equal(parsed.data.desc, "keep #hash and\' quote");'
        "assert.equal(parsed.data.bare, 'value');"
        "assert.equal(parsed.data.mismatch, '\"oops');"
        "const skills = []; const agents = [];"
        "await mod.litestarPlugin.setup({"
        "  skill: { transform: (fn) => fn({ get: () => null, add: (s) => skills.push(s) }) },"
        "  agent: { transform: (fn) => fn({ update: (id, cb) => { const o = { id }; cb(o); agents.push(o); } }) },"
        "});"
        "assert.equal(skills.length, 17);"
        "assert.equal(agents.length, 1);"
        "assert.equal(agents[0].id, 'litestar-reviewer');"
        "const denies = agents[0].permissions.filter((p) => p.effect === 'deny').map((p) => p.resource);"
        "assert.ok(denies.includes('ruff check*--fix*'));"
        "assert.ok(denies.includes('git diff*--output*'));"
        "assert.ok(denies.includes('git diff*--ext-diff*'));"
    )
    run = subprocess.run(
        [node_bin, "--input-type=module", "-e", script, str(REPO_ROOT / ".opencode" / "plugins" / "litestar.js")],
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr


def _write_minimal_repo(root: Path, version: str = "0.19.0") -> None:
    """Create a minimal valid 4-harness repository fixture in root."""
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "litestar-skills"\nversion = "{version}"\n\n'
        '[[tool.bumpversion.files]]\nfilename = "package.json"\n'
        '[[tool.bumpversion.files]]\nfilename = "plugin.json"\n'
        '[[tool.bumpversion.files]]\nfilename = ".claude-plugin/plugin.json"\n'
        '[[tool.bumpversion.files]]\nfilename = ".claude-plugin/marketplace.json"\n'
        '[[tool.bumpversion.files]]\nfilename = ".codex-plugin/plugin.json"\n',
        encoding="utf-8",
    )
    (root / "package.json").write_text(
        json.dumps(
            {
                "name": "litestar-skills",
                "version": version,
                "main": ".opencode/plugins/litestar.js",
                "exports": {
                    ".": "./.opencode/plugins/litestar.js",
                    "./server": "./.opencode/plugins/litestar.js",
                },
            }
        ),
        encoding="utf-8",
    )
    (root / "plugin.json").write_text(
        json.dumps(
            {
                "$schema": "https://antigravity.google/schemas/v1/plugin.json",
                "name": PLUGIN_ID,
                "displayName": "Litestar",
                "version": version,
                "category": "development",
                "description": "Litestar skills",
            }
        ),
        encoding="utf-8",
    )
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": PLUGIN_ID, "version": version}),
        encoding="utf-8",
    )
    (root / ".claude-plugin" / "marketplace.json").write_text(
        json.dumps({"name": "litestar", "plugins": [{"name": PLUGIN_ID, "source": "./", "version": version}]}),
        encoding="utf-8",
    )
    (root / ".codex-plugin").mkdir(parents=True)
    (root / ".codex-plugin" / "plugin.json").write_text(
        json.dumps({"name": PLUGIN_ID, "version": version, "skills": "./skills/"}),
        encoding="utf-8",
    )
    (root / ".agents" / "plugins").mkdir(parents=True)
    (root / ".agents" / "plugins" / "marketplace.json").write_text(
        json.dumps({"name": "litestar", "plugins": [{"name": PLUGIN_ID, "source": {"source": "local", "path": "./"}}]}),
        encoding="utf-8",
    )
    (root / ".opencode" / "plugins").mkdir(parents=True)
    (root / ".opencode" / "plugins" / "litestar.js").write_text(
        'import fs from "node:fs";\nimport path from "node:path";\n'
        'export default { id: "litestar", async setup(ctx) {\n'
        "  ctx?.skill?.transform?.(() => {});\n"
        "  ctx?.agent?.transform?.((editor) => editor.update('litestar-reviewer', () => {}));\n"
        "} };\n",
        encoding="utf-8",
    )
    skill_dir = root / "skills" / "litestar"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        '---\nname: litestar\ndescription: "Builds Litestar apps. Use when writing Litestar routes. '
        "Don't use for FastAPI.\"\n"
        "license: MIT\nuser-invocable: false\ndisable-slash-command: true\n---\n\n# Litestar\n",
        encoding="utf-8",
    )
    (root / "agents").mkdir(parents=True)
    (root / "agents" / "litestar-reviewer.md").write_text(
        "---\n"
        "name: litestar-reviewer\n"
        'description: "Reviews Litestar code."\n'
        "model: inherit\n"
        "mainAgent: false\n"
        "subagent: true\n"
        "readonly: true\n"
        "inheritMcp: false\n"
        "commandExecutionPolicy: sandbox\n"
        "disallowedTools:\n"
        "  - Agent\n"
        "  - write_file\n"
        "skills:\n"
        "  - litestar\n"
        "---\n\n"
        "# Role\n\nReview code.\n",
        encoding="utf-8",
    )
    (root / "packs").mkdir(parents=True)
    (root / "packs" / "litestar.toml").write_text(
        '[pack]\nname = "litestar"\ndetect_dependencies = ["litestar"]\nlanguages = ["py"]\n\n'
        '[rules]\n"py.bare-except" = "required"\n',
        encoding="utf-8",
    )
