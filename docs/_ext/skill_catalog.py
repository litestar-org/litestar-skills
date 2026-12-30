"""Sphinx extension generating the interactive stack picker and skill catalog from SKILL.md."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from docutils import nodes
from sphinx.errors import SphinxError
from sphinx.util.docutils import SphinxDirective

from tools.validate import parse_simple_frontmatter

if TYPE_CHECKING:
    from sphinx.application import Sphinx

__all__ = (
    "SkillCatalogDirective",
    "SkillEntry",
    "StackPickerDirective",
    "load_skills",
    "setup",
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = REPO_ROOT / "skills"
GITHUB_SKILLS_BASE = "https://github.com/litestar-org/litestar-skills/blob/main/skills"
KEBAB_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
PICKER_PRIORITY = ("litestar", "sqlspec", "advanced-alchemy", "msgspec")
AGENTS = (
    ("", "Choose in CLI"),
    ("codex", "Codex"),
    ("claude-code", "Claude Code"),
    ("antigravity", "Antigravity"),
    ("opencode", "OpenCode"),
)


@dataclass(frozen=True, slots=True)
class SkillEntry:
    """Metadata extracted from one ``skills/<name>/SKILL.md`` frontmatter block."""

    name: str
    description: str
    path: Path


def load_skills(skills_dir: Path = SKILLS_DIR) -> list[SkillEntry]:
    """Load and validate skill frontmatter entries ordered with ``litestar`` first."""
    if not skills_dir.is_dir():
        msg = f"Skills directory not found: {skills_dir}"
        raise SphinxError(msg)

    entries: list[SkillEntry] = []
    seen: set[str] = set()
    for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
        raw = skill_md.read_text(encoding="utf-8")
        parsed = parse_simple_frontmatter(raw)
        if parsed is None:
            msg = f"Invalid or missing YAML frontmatter in {skill_md}"
            raise SphinxError(msg)
        fm, _ = parsed
        name = fm.get("name")
        description = fm.get("description")
        if not isinstance(name, str) or not name.strip():
            msg = f"Missing non-empty string 'name' in {skill_md}"
            raise SphinxError(msg)
        if not isinstance(description, str) or not description.strip():
            msg = f"Missing non-empty string 'description' in {skill_md}"
            raise SphinxError(msg)
        if not KEBAB_RE.match(name):
            msg = f"Skill name {name!r} in {skill_md} must be kebab-case"
            raise SphinxError(msg)
        if name != skill_md.parent.name:
            msg = f"Skill name {name!r} does not match directory {skill_md.parent.name!r} in {skill_md}"
            raise SphinxError(msg)
        if name in seen:
            msg = f"Duplicate skill name {name!r} in {skill_md}"
            raise SphinxError(msg)
        seen.add(name)
        entries.append(SkillEntry(name=name, description=description.strip(), path=skill_md))

    if not entries:
        msg = f"No SKILL.md files found under {skills_dir}"
        raise SphinxError(msg)

    entries.sort(key=lambda item: (0 if item.name == "litestar" else 1, item.name))
    return entries


def _picker_sort_key(entry: SkillEntry) -> tuple[int, str]:
    """Promote core stack skills to the visible top row of the stack picker."""
    if entry.name in PICKER_PRIORITY:
        return (PICKER_PRIORITY.index(entry.name), entry.name)
    return (len(PICKER_PRIORITY), entry.name)


def _render_checkbox(entry: SkillEntry) -> str:
    """Render one accessible skill checkbox label."""
    escaped_name = html.escape(entry.name, quote=True)
    checked = " checked" if entry.name == "litestar" else ""
    return (
        f'<label class="ls-option">'
        f'<input type="checkbox" name="skill" value="{escaped_name}"{checked}>'
        f"<span><code>{escaped_name}</code></span>"
        f"</label>"
    )


def _render_picker_html(entries: list[SkillEntry]) -> str:
    """Render the progressive-enhancement stack picker HTML."""
    ordered = sorted(entries, key=_picker_sort_key)
    primary = ordered[:4]
    secondary = ordered[4:]

    agent_radios = "".join(
        (
            f'<label class="ls-agent-option">'
            f'<input type="radio" name="agent" value="{html.escape(val, quote=True)}"'
            f"{' checked' if val == '' else ''}>"
            f"<span>{html.escape(label, quote=True)}</span>"
            f"</label>"
        )
        for val, label in AGENTS
    )
    primary_boxes = "".join(_render_checkbox(entry) for entry in primary)
    secondary_html = ""
    if secondary:
        secondary_boxes = "".join(_render_checkbox(entry) for entry in secondary)
        secondary_html = (
            '<details class="ls-more-skills">'
            "<summary>More skills</summary>"
            f'<div class="ls-option-grid">{secondary_boxes}</div>'
            "</details>"
        )

    return (
        '<div class="ls-picker" data-stack-picker>'
        '<p class="ls-picker-hint" data-picker-hint>'
        "Run this in your project. The installer lets you choose your agent and skills."
        "</p>"
        '<div class="ls-command-strip">'
        "<pre><code data-command>npx skills add litestar-org/litestar-skills</code></pre>"
        '<button type="button" class="ls-copy-btn" data-copy-btn hidden>Copy command</button>'
        "</div>"
        '<p class="ls-picker-status" data-picker-status role="status" aria-live="polite" hidden></p>'
        '<div class="ls-picker-controls" data-picker-controls hidden>'
        '<fieldset class="ls-fieldset">'
        "<legend>Agent</legend>"
        f'<div class="ls-agent-grid">{agent_radios}</div>'
        "</fieldset>"
        '<fieldset class="ls-fieldset">'
        "<legend>Skills</legend>"
        f'<div class="ls-option-grid">{primary_boxes}</div>'
        f"{secondary_html}"
        "</fieldset>"
        "</div>"
        "</div>"
    )


class StackPickerDirective(SphinxDirective):
    """Render the interactive ``npx skills add`` stack picker."""

    has_content = False

    def run(self) -> list[nodes.Node]:
        """Build the stack picker raw HTML node and register file dependencies."""
        self.env.note_dependency(str(SKILLS_DIR))
        entries = load_skills(SKILLS_DIR)
        for entry in entries:
            self.env.note_dependency(str(entry.path))
        markup = _render_picker_html(entries)
        return [nodes.raw("", markup, format="html")]


class SkillCatalogDirective(SphinxDirective):
    """Render the anchored skill catalog definition list from frontmatter."""

    has_content = False

    def run(self) -> list[nodes.Node]:
        """Build a definition list of all skills and register file dependencies."""
        self.env.note_dependency(str(SKILLS_DIR))
        entries = load_skills(SKILLS_DIR)
        dl = nodes.definition_list(classes=["ls-catalog"])
        for entry in entries:
            self.env.note_dependency(str(entry.path))
            item = nodes.definition_list_item(ids=[f"skill-{entry.name}"])
            term = nodes.term()
            ref = nodes.reference(
                "",
                "",
                refuri=f"{GITHUB_SKILLS_BASE}/{entry.name}/SKILL.md",
                classes=["ls-catalog-link"],
            )
            ref += nodes.literal(text=entry.name)
            term += ref
            definition = nodes.definition()
            definition += nodes.paragraph(text=entry.description)
            item += term
            item += definition
            dl += item
        return [dl]


def setup(app: Sphinx) -> dict[str, bool]:
    """Register the ``stack-picker`` and ``skill-catalog`` directives."""
    app.add_directive("stack-picker", StackPickerDirective)
    app.add_directive("skill-catalog", SkillCatalogDirective)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
