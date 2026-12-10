# Policy & Permissions Reference

Per-host quick reference for restricting what the `litestar` plugin (and any other plugin) can do. Each host has different enforcement primitives — this page documents what each one supports today and what we ship as opinionated defaults.

> **Asymmetry warning.** Enforcement primitives differ across hosts. Claude Code provides an explicit allow/ask/deny grammar plus org-level managed settings. Antigravity enforces sandboxed shell policy via `commandExecutionPolicy`. OpenCode V2 supports per-agent permission rule arrays (`{ action, resource, effect }`). Codex CLI inherits the parent session sandbox (`sandbox_mode` in agent TOML is a no-op), Cursor plugin subagents ignore `readonly: true`, and VS Code reads explicit `tools` allowlists rather than `disallowedTools`.

## `litestar-reviewer` Read-Only Enforcement Matrix

`litestar-reviewer` is designed to run read-only `git diff` and optional `flow health scan --changed-only --format json` / `flow inspect fakes --format json` checks while blocking file edits, child subagent spawning, and network access:

| Host | Runtime-Enforced | Prompt-Enforced / Caveat | How to Tighten or Adjust |
| --- | --- | --- | --- |
| **Google Antigravity** | `commandExecutionPolicy: sandbox` (read-only sandboxed shell, no network/external writes), `inheritMcp: false` | `readonly` and `disallowedTools` are not enforced by Antigravity custom agent frontmatter | Set `commandExecutionPolicy: off` in a local override to block all shell execution |
| **Claude Code** | `disallowedTools` blocks `Agent`, `Write`, `Edit`, `MultiEdit`, `NotebookEdit`, `WebFetch`, `WebSearch` | Read-only `Bash` commands (`git diff*`, `flow health*`, `flow inspect*`) follow project/managed `permissions.allow` | Add `Bash(flow health *)` / `Bash(flow inspect *)` / `Bash(git diff *)` to `permissions.allow`, or deny `Bash` for zero-shell mode |
| **OpenCode V2** | V2 `permissions` rules deny `edit`, `webfetch`, `websearch`, and default `shell` (`*`), allowing only `git diff*`, `git status*`, `git log*`, `flow health*`, and `flow inspect*` | Enforced in `.opencode/plugins/litestar.js` via `editor.update` | Export `LITESTAR_REVIEWER_DENY_SHELL=1` to block all shell commands in `litestar-reviewer` |
| **Codex CLI** | Inherits parent session sandbox | Read-only and no-subagent rules live in `developer_instructions` (`sandbox_mode` in agent TOML does not override the parent session) | Launch Codex in `--sandbox read-only` for hard OS-level enforcement |
| **Cursor (Grok Build)** | Built-in workspace trust model | Plugin-shipped subagents ignore `readonly: true` (and `permissionMode: readonly` blocks MCP tools where enforced) | Rely on review approval or uninstall via `/remove-plugin` |
| **VS Code / Copilot** | Explicit `tools` allowlist when customized | Ignores `disallowedTools` frontmatter | Copy the agent locally with an explicit `tools` list if strict tool allowlisting is required |

---

## Claude Code

**Settings precedence (highest first):**

1. Managed settings (org-deployed JSON file or OS policy — see paths below)
2. CLI flags
3. `.claude/settings.local.json` (per-developer, gitignored)
4. `.claude/settings.json` (project, committed)
5. `~/.claude/settings.json` (user)

**Permission rule grammar** (`permissions.{allow,ask,deny}[]`):

| Rule form | Matches |
| --- | --- |
| `Bash(npm run *)` | `npm run` followed by anything |
| `Bash(curl *)` | any `curl` invocation |
| `Read(./.env)` | reading `.env` in cwd |
| `Read(./secrets/**)` | any file under `./secrets/` |
| `Read(~/.zshrc)` | absolute home path |
| `Edit(./build/*)` | edits inside `./build/` only |
| `WebFetch(domain:github.com)` | fetches scoped to `github.com` |
| `MCP(github)` | calls into the `github` MCP server |
| `Agent(name)` | the named subagent |
| `Skill(name)` | the named skill |
| `Skill(name *)` | skill plus any of its allowed-tool wildcards |

Evaluation order is **deny → ask → allow**, first match wins.

**Example — minimal `.claude/settings.json` (project) that's strict by default but lets the litestar hooks run:**

```json
{
  "permissions": {
    "allow": [
      "Skill(litestar:*)",
      "Bash(make *)",
      "Bash(uv *)",
      "Bash(bun *)",
      "Bash(git diff *)",
      "Bash(git status *)",
      "Bash(git log *)",
      "Bash(flow health *)",
      "Bash(flow inspect *)"
    ],
    "ask": [
      "Bash(curl *)",
      "Bash(wget *)",
      "Bash(npm install *)"
    ],
    "deny": [
      "Bash(sudo *)",
      "Bash(rm -rf /*)",
      "Bash(rm -rf $HOME*)",
      "Bash(rm -rf ~*)",
      "Bash(curl * | sh)",
      "Bash(curl * | bash)",
      "Bash(wget * | sh)",
      "Bash(wget * | bash)",
      "Read(./.env)",
      "Read(./.env.*)",
      "Read(./secrets/**)"
    ]
  }
}
```

**Managed settings (org-wide, cannot be overridden):**

| OS | Path |
| --- | --- |
| macOS | `/Library/Application Support/ClaudeCode/managed-settings.json` |
| macOS (drop-in) | `/Library/Application Support/ClaudeCode/managed-settings.d/*.json` |
| macOS (MDM) | `com.anthropic.claudecode` plist via Jamf/Kandji/Mosyle/etc. |
| Linux / WSL | `/etc/claude-code/managed-settings.json` |
| Linux / WSL (drop-in) | `/etc/claude-code/managed-settings.d/*.json` |
| Windows | `C:\Program Files\ClaudeCode\managed-settings.json` |
| Windows (Group Policy) | `HKLM\SOFTWARE\Policies\ClaudeCode` or `HKCU\SOFTWARE\Policies\ClaudeCode` |

**Managed-only fields** (cannot be overridden by lower scopes):

- `allowManagedPermissionRulesOnly` — locks the rule set; user can't add their own.
- `allowManagedHooksOnly` — only hooks declared in managed scope run.
- `allowManagedMcpServersOnly` + `allowedMcpServers` / `deniedMcpServers`.
- `strictKnownMarketplaces` + `blockedMarketplaces` — pin which marketplaces can be added.
- `disableSkillShellExecution` — block any shell execution invoked by a skill.
- `pluginTrustMessage` — banner shown to users on plugin install.

A copy-pasteable starting point lives at [`templates/managed-settings/claude-code.json`](../templates/managed-settings/claude-code.json).

**To deny a specific litestar capability for an org:**

```json
{
  "permissions": {
    "deny": [
      "Skill(litestar:litestar-deployment)",
      "Skill(litestar:litestar-build)"
    ]
  },
  "allowManagedPermissionRulesOnly": true
}
```

Run `/status` in a Claude Code session to inspect the active layers.

---

## Google Antigravity

**Mechanism:** host-owned permission engine. The `litestar` plugin uses root `plugin.json` and `agents/litestar-reviewer.md` with `commandExecutionPolicy: sandbox` and `inheritMcp: false` so read-only `git diff` and `flow health` commands run inside the sandbox without network or write access. Antigravity custom agent frontmatter does not enforce `readonly` or `disallowedTools`; those fields remain for sibling harnesses.

**To restrict `litestar` on Google Antigravity:** remove `~/.gemini/config/plugins/litestar` or use host permission settings for per-action control.

---

## OpenCode

**Mechanism:** OpenCode V2 `AgentEditor` permission rule arrays in `.opencode/plugins/litestar.js`, tri-state `permission` blocks in `opencode.json` (`allow`, `ask`, `deny`), and managed-config layers for org enforcement.

By default, `.opencode/plugins/litestar.js` registers `litestar-reviewer` denying `edit`, `webfetch`, `websearch`, and default `shell` (`*`) while allowing read-only `git diff*`, `git status*`, `git log*`, `flow health*`, and `flow inspect*`. Set `LITESTAR_REVIEWER_DENY_SHELL=1` to deny all `shell` actions.

**Project-local example** (`opencode.json`):

```json
{
  "permission": {
    "edit": "ask",
    "shell": {
      "*": "ask",
      "make *": "allow",
      "uv *": "allow",
      "bun *": "allow",
      "flow health*": "allow",
      "flow inspect*": "allow",
      "rm -rf *": "deny",
      "sudo *": "deny",
      "curl * | sh": "deny",
      "curl * | bash": "deny"
    }
  }
}
```

**Managed-config layer:** deployed via `ai.opencode.managed` PayloadType (macOS `.mobileconfig` — Jamf, Kandji, FleetDM). Loaded last; highest precedence. Cannot be overridden.

---

## Codex CLI

**Public deny grammar:** none documented as of Codex CLI 0.125. The `interface.capabilities` array on plugin manifests is metadata, not enforcement.

**To restrict `litestar` on Codex:** uninstall the plugin (`codex plugin remove litestar@litestar`) and remove its marketplace (`codex plugin marketplace remove litestar`), or omit it from your marketplace allowlist. There is no per-plugin tool denylist.

---

## Cursor (Grok Build)

Cursor documentation redirects to Grok Build (`docs.grok.com`).

**Public deny grammar:** none documented. Cursor relies on its built-in trust model and manual marketplace review. Note that Cursor skips local plugin symlinks targeting directories outside `~/.cursor/plugins/local`, executes Windows hooks via PowerShell (requiring `sh` on `PATH` for `hooks/hooks-cursor.json`), and does not yet fire plugin `sessionStart` hooks in the rewritten Agents Window (editor-window chats run them).

**To restrict `litestar` on Cursor:** uninstall the plugin via the Cursor command palette (`/remove-plugin`), or — for Team/Enterprise installs — use a private team marketplace with central governance.

---

## Windows Hook Compatibility Notes

- **Claude Code on Windows:** `hooks/hooks-claude.json` runs shell-form `command` via Git Bash (falling back to PowerShell when Git for Windows is absent, where `sh` fails). Install Git for Windows so `SessionStart` runs `hooks/session-start.sh`.
- **Codex CLI on Windows:** `hooks/hooks-codex.json` uses `commandWindows` with exact `${PLUGIN_ROOT}` expansion (`hooks/session-start.ps1 --harness codex`).
- **VS Code on Windows:** Reads the sibling `powershell` command key in `hooks/hooks-claude.json` (`hooks/session-start.ps1 --harness claude`).
- **Cursor on Windows:** Runs `hooks/hooks-cursor.json` (`sh "${CURSOR_PLUGIN_ROOT:-.}/hooks/session-start.sh" --harness cursor`) via PowerShell; ensure POSIX `sh` (Git for Windows) is available on `PATH` if using editor-window hooks.

---

## Cross-host policy bootstrap pattern

Each host has knobs only the user can flip — there's no plugin-author hook for default permissions outside the per-host manifests. The recommended pattern for project-local policy bootstrapping is an **opt-in `/setup`-style flow** that detects installed hosts and prompts to merge recommended settings.

| Host | Target file | Merge keys |
| --- | --- | --- |
| Claude Code | `.claude/settings.local.json` (per-developer, gitignored) | `permissions.allow`, `permissions.deny` |
| OpenCode | `opencode.json` | `permission`, `instructions` |
| Codex | `~/.codex/config.toml` (global) — **DO NOT auto-write**; recommend the trust prompt instead | n/a |
| Antigravity CLI | host settings / permission prompts — **DO NOT auto-write** from this plugin | n/a |

**Critical rules for any merge step**:

1. ALWAYS back up to `.bak` before editing.
2. ALWAYS merge — never overwrite user keys.
3. Use `jq` when available; fall back to a Python helper.
4. Prompt opt-in (Yes / Skip), not default-yes-with-undo.
5. Reruns must be idempotent (`unique` on arrays).
6. Never auto-write Codex config — Codex's trust prompt is the right surface.

---

## Enterprise managed-settings pack

A production-ready `docs/enterprise/managed-settings.json` for org-wide rollouts — with `allowManagedPermissionRulesOnly: true`, MCP server allowlists, marketplace pinning, and Jamf / Group Policy deployment guides — is on the roadmap but not yet shipped. If you need it for an enterprise rollout, open an issue describing the scope you need covered and we'll prioritize.
