# Contributing to `litestar-skills`

See [`docs/roadmap.md`](docs/roadmap.md) for deferred candidates and graduation triggers.

## Adding or Updating a Skill

1. Create `skills/<your-skill-name>/SKILL.md` (and optional `skills/<your-skill-name>/references/*.md`).
2. Populate `SKILL.md` YAML frontmatter:
   - `name` — kebab-case, must match directory name, ≤64 characters.
   - `description` — trigger-only; starts with `Use when`, ≤500 characters, names concrete file/import/API signals, ends with `Not for X`, and avoids forbidden terms (`Auto-activate`, `Produces`, `Expert knowledge`, `Comprehensive`).
3. Keep `SKILL.md` strictly under **24,000 bytes** (`< 24 KB`). Extract deep-dive reference material into `references/*.md`.
4. Author the body in this XML-tagged section order:
   - Code Style Rules → Quick Reference → `<workflow>` → `<guardrails>` → `<validation>` → `<example>` → References Index → Official References → Shared Styleguide Baseline (linking to [`skills/litestar-styleguide/`](skills/litestar-styleguide/SKILL.md)).
5. Apply the Litestar-first-party bias and match-your-stack neutrality where multiple first-party or supported tools exist.
6. Run `make validate` and `make check` before opening a PR.

## Single-Root Multi-Harness Architecture

`litestar-skills` uses a single-root layout with 7 version-synced manifests (plus the minimal Codex marketplace descriptor) and zero duplicate plugin trees:

| Manifest | Purpose |
| --- | --- |
| `pyproject.toml` | Canonical Python package & `bump-my-version` configuration |
| `package.json` | JavaScript/Bun tooling metadata (`exports`: `"."` and `"./server"`) |
| `plugin.json` | Google Antigravity plugin manifest (`logo`, `suggestedPrompts`) |
| `.claude-plugin/plugin.json` | Claude Code plugin manifest (`hooks: "./hooks/hooks-claude.json"`) |
| `.claude-plugin/marketplace.json` | Claude Code marketplace (`source: "./"`) |
| `.codex-plugin/plugin.json` | Codex CLI plugin manifest (`skills: "./skills/"`, `hooks: "./hooks/hooks-codex.json"`) |
| `.cursor-plugin/plugin.json` | Cursor plugin manifest (`hooks: "./hooks/hooks-cursor.json"`, `logo`) |
| `.agents/plugins/marketplace.json` | Minimal Codex marketplace descriptor (`path: "./"`, no duplicate `version`) |

Repository contributor guidance lives here and in workspace-scoped [`.agents/rules/litestar-project.md`](.agents/rules/litestar-project.md) rather than root `AGENTS.md` so Antigravity `plugin validate --strict` passes without warnings.

## Subagent Maintenance

Subagents live in two synchronized files:

1. `agents/<name>.md` — shared Markdown subagent consumed by Google Antigravity, Claude Code, and Cursor. Must declare `name`, `description`, `model: inherit`, `mainAgent: false`, `subagent: true`, `readonly: true`, `inheritMcp: false`, `commandExecutionPolicy: sandbox`, YAML lists for `disallowedTools` (including `Agent`) and `skills`, and `#` H1 section headings in the Markdown body (never `##` H2+).
2. `.codex/agents/<name>.toml` — Codex CLI TOML subagent declaring `name`, `description`, and `developer_instructions` (never a top-level `tools` array or no-op `sandbox_mode`).

Both files are validated by `tools/validate.py`.

## Declarative Health Packs (`packs/*.toml`)

Pure-TOML packs under `packs/` register dependency-gated rules (`[pack].detect_dependencies`), retired upstream tokens (`retired_symbols`), and official test doubles (`[fakes]`) for `flow health` without adding runtime dependencies. `tools/validate.py` validates every pack's syntax, allowed keys, rule levels, and `[fakes]` entries.

## Hooks Maintenance

- `hooks/session-start.sh` — pure POSIX `sh` + `awk` detector and JSON envelope emitter (`--harness agy|claude|codex|cursor|json`, skips subagent turns via `parentConversationId`, scopes `pyproject.toml` detection to dependency/tool tables).
- `hooks/session-start.ps1` — native Windows PowerShell equivalent (`-Harness agy|claude|codex|cursor|json`) wired via `commandWindows` (`${PLUGIN_ROOT}`) in `hooks/hooks-codex.json` and `powershell` (`${CLAUDE_PLUGIN_ROOT}`) in `hooks/hooks-claude.json`.
- `hooks/hooks-cursor.json` — invokes `sh "${CURSOR_PLUGIN_ROOT:-.}/hooks/session-start.sh" --harness cursor`.
- `.opencode/plugins/litestar.js` — in-process Node (`node:fs` / `node:path`) OpenCode V2 plugin registering bundled skills via `ctx.skill.transform`, slash commands via `ctx.command.transform`, and `litestar-reviewer` via `AgentEditor`.

## Version Sync Rule

All 7 versioned manifests are tracked in `[[tool.bumpversion.files]]` in `pyproject.toml`. `uv run python tools/validate.py` verifies version parity across all 7 files (and checks `.agents/plugins/marketplace.json` omits duplicate `version`) on every run.

## Releasing

```bash
make release bump=patch      # or minor, major
git push origin HEAD --tags
```

## Code Style

- **Python 3.11+**, PEP 604 unions (`T | None`), Google-style docstrings, zero inline `#` comments in repository Python code.
- **Canonical commands via Make**: `make install`, `make lint`, `make type-check`, `make test`, `make validate`, `make check`.
- **Linting:** `ruff` + `oxlint` + `markdownlint-cli2` (`make lint`).
- **Type-checking:** `mypy` + `pyright` (`make type-check`).
- **Validation:** `tools/validate.py` + `tools/check-upstream-imports.py` + `tools/check-sample-kwargs.py` + `tools/check-skill-snippets.py` (`make validate`).
