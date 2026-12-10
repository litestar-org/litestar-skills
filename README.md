# litestar-skills

> Opinionated, first-party agent skills, plugins, subagents, hooks, and rules for the **Litestar** framework and its ecosystem — published from a single-root repository across Google Antigravity, Claude Code, Codex CLI, Cursor, OpenCode, and VS Code / Copilot.

`litestar-skills` teaches AI coding agents how the Litestar team builds software. Dedicated package skills cover Litestar, SQLSpec, Advanced Alchemy, msgspec, Polyfactory, pytest-databases, Litestar Security, Litestar Autowire, Litestar Granian, Litestar SAQ, Litestar Queues, Litestar Vite, Litestar MCP, Litestar Email, Litestar HTMX, Litestar Docs (Sphinx & Zensical), Litestar Build, Litestar Deployment, Litestar Testing, and the Litestar Styleguide.

## Status

**v0.17.0** — Single-root multi-harness packaging, 20 skills, and 16 declarative Flow health rule packs. The plugin and namespace identifier is `litestar`. The Python package and repository remain `litestar-skills`.

## Host Artifacts

| Host | Entry Point |
| --- | --- |
| **Google Antigravity** | `plugin.json` + `hooks.json` + `rules/litestar-antigravity.md` + `agents/*.md` + `skills/` |
| **Claude Code** | `.claude-plugin/plugin.json` + `.claude-plugin/marketplace.json` + `hooks/hooks-claude.json` + `agents/*.md` + `skills/` |
| **Codex CLI** | `.codex-plugin/plugin.json` + `.agents/plugins/marketplace.json` + `hooks/hooks-codex.json` + `.codex/agents/*.toml` + `skills/` |
| **Cursor (Grok Build)** | `.cursor-plugin/plugin.json` + `hooks/hooks-cursor.json` + `agents/*.md` + `skills/` |
| **OpenCode V2** | `.opencode/plugins/litestar.js` (`exports` + `ctx.skill.transform` + `ctx.command.transform` + `AgentEditor`) + `skills/` |
| **VS Code / Copilot** | `skills/` + `hooks/hooks-claude.json` (`powershell` key) |

## Harness Names

| Concept | Canonical Value |
| --- | --- |
| Plugin / marketplace identity | `litestar` |
| Skill directory names | `skills/<skill-name>/SKILL.md`, e.g. `skills/sqlspec/SKILL.md` |
| Hook and policy namespace | `litestar:<skill-name>`, e.g. `litestar:sqlspec` |
| Reviewer subagent | `agents/litestar-reviewer.md` and `.codex/agents/litestar-reviewer.toml` |

| Harness | Skill Trigger | Reviewer Agent Trigger |
| --- | --- | --- |
| **Google Antigravity** | Bare skill names loaded from the `litestar` plugin or `.agents/skills/`. `SessionStart` in `hooks.json` and `rules/litestar-antigravity.md` inject detected skill names when project signals match. | `litestar-reviewer` from `agents/`. |
| **Claude Code** | `/litestar:litestar` for the hub skill; `/litestar:sqlspec` for focused skills. Plugin policy uses `Skill(litestar:<skill-name>)`. | `litestar-reviewer` from `agents/`. |
| **Codex CLI** | Force the hub with `$litestar:litestar` and focused skills with `$litestar:<skill-name>`, or use natural language. | `$agent litestar-reviewer` from `.codex/agents/`. |
| **Cursor (Grok Build)** | Bare skill names loaded from the `litestar` plugin with `SessionStart` context in `hooks/hooks-cursor.json` (editor-window chats; local symlinks outside `~/.cursor/plugins/local` are skipped). | `litestar-reviewer` from `agents/`. |
| **OpenCode V2** | `.opencode/plugins/litestar.js` registers all 20 bundled skills via `ctx.skill.transform` and `/<skill>` slash commands via `ctx.command.transform`, injects detected skill context, and registers `litestar-reviewer` via `AgentEditor`. | `litestar-reviewer` registered via `ctx.agent.transform`. |

## Install

### Google Antigravity

```bash
agy plugin install https://github.com/litestar-org/litestar-skills
```

### Claude Code

```bash
claude plugin marketplace add litestar-org/litestar-skills
claude plugin install litestar@litestar
```

### Codex CLI

```bash
codex plugin marketplace add litestar-org/litestar-skills
codex plugin add litestar@litestar
```

To install the optional reviewer subagent in Codex from the installed plugin cache:

```bash
mkdir -p ~/.codex/agents && cp ~/.codex/plugins/cache/litestar/litestar/*/.codex/agents/litestar-reviewer.toml ~/.codex/agents/
```

### OpenCode V2

```bash
opencode plugin add litestar-org/litestar-skills
```

### Windows & Read-Only Reviewer Notes

- **Claude Code & VS Code on Windows**: Claude Code requires Git for Windows (`sh` on `PATH`) for `hooks/hooks-claude.json`. VS Code uses the sibling `powershell` key in `hooks/hooks-claude.json` to run `hooks/session-start.ps1`.
- **Codex CLI on Windows**: Uses `commandWindows` with `${PLUGIN_ROOT}` in `hooks/hooks-codex.json` to run `hooks/session-start.ps1`.
- **Cursor (Grok Build, `docs.grok.com`)**: Skips local plugin symlinks outside `~/.cursor/plugins/local`, runs Windows hooks via PowerShell, and does not yet fire plugin `sessionStart` hooks in the Agents Window.
- **Read-only `litestar-reviewer` enforcement**: Runtime-enforced via Antigravity `commandExecutionPolicy: sandbox`, Claude Code `disallowedTools`, and OpenCode V2 `AgentEditor` permission rules (`LITESTAR_REVIEWER_DENY_SHELL=1` disables shell completely). Codex CLI inherits the parent session sandbox, Cursor ignores `readonly: true` on plugin subagents, and VS Code reads explicit `tools` allowlists — see [`docs/policy.md`](docs/policy.md) for the full matrix.

## Optional: Declarative Code-Health Rule Packs (`packs/*.toml`)

`litestar-skills` ships 16 pure-TOML rule and official test-double manifests under `packs/` (`litestar`, `msgspec`, `sqlspec`, `advanced-alchemy`, `litestar-queues`, `litestar-saq`, `litestar-security`, `litestar-mcp`, `litestar-vite`, `litestar-email`, `litestar-granian`, `litestar-htmx`, `litestar-autowire`, `pytest-databases`, `polyfactory`, `skills-docs`) with zero runtime dependencies. Multi-language scanners such as `flow health` discover them via depth-1 plugin `packs/` directories (Antigravity) or the `flow.health_packs` Python entry point (install `litestar-skills` for versioned Claude/Codex plugin caches), activating each pack only when its matching `detect_dependencies` appear in the target workspace.

## Optional: Google Developer Knowledge MCP

Google publishes an MCP server returning Firebase, Google Cloud, Android, and Maps documentation at `developerknowledge.googleapis.com`.

```bash
claude mcp add google-dev-knowledge --transport http \
  https://developerknowledge.googleapis.com/mcp \
  --header "X-Goog-Api-Key: YOUR_API_KEY"
```

Full reference: [`skills/litestar-styleguide/references/google-developer-knowledge-mcp.md`](skills/litestar-styleguide/references/google-developer-knowledge-mcp.md).

## Uninstall

- **Google Antigravity**: `agy plugin uninstall litestar` (or `rm -rf ~/.gemini/config/plugins/litestar`)
- **Claude Code**: `claude plugin uninstall litestar`
- **Codex CLI**: `codex plugin remove litestar@litestar && codex plugin marketplace remove litestar`
- **OpenCode V2**: `opencode plugin remove litestar-org/litestar-skills`

## Skill Catalog

20 skills with focused reference guides:

| Category | Skills |
| --- | --- |
| **Core** | `litestar` (routing, DTOs, OpenAPI, DI/Dishka, guards, middleware, exceptions, plugins, Channels/SSE/WebSockets, settings, data services, filters & pagination) |
| **Foundation** | `litestar-styleguide` |
| **Data & Serialization** | `sqlspec`, `advanced-alchemy`, `msgspec` |
| **Security & Auth** | `litestar-security` |
| **Tasks & Queues** | `litestar-queues`, `litestar-saq` |
| **Frontend** | `litestar-vite` (Vite + Inertia), `litestar-htmx` |
| **Server** | `litestar-granian` |
| **Integrations & Protocols** | `litestar-mcp`, `litestar-email`, `litestar-autowire` |
| **Documentation** | `litestar-docs` (Sphinx & Zensical) |
| **Packaging & Deployment** | `litestar-build`, `litestar-deployment` |
| **Testing** | `litestar-testing`, `pytest-databases`, `polyfactory` |

## Project Documents

- [Roadmap](docs/roadmap.md) — deferred items with explicit graduation triggers.
- [Policy & permissions](docs/policy.md) — per-host allow/ask/deny grammar and managed-settings paths. Drop-in template at [templates/managed-settings/claude-code.json](templates/managed-settings/claude-code.json).

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for skill authoring conventions, manifest sync rules, and validation gates.

## License

MIT — see [`LICENSE`](LICENSE).
