# Contributing to `litestar-skills`

`litestar-skills` ships 17 self-contained skills and one read-only reviewer agent from a single repository root across four harnesses: Codex, Claude Code, Antigravity, and OpenCode.

## Skill Format and Rules

Every skill lives at `skills/<name>/SKILL.md` with optional flat reference files at `skills/<name>/references/*.md`. `tools/validate.py` enforces these rules:

| Rule | Requirement |
| --- | --- |
| `name` | Kebab-case, matches directory name, 64 characters or fewer |
| `description` | Single-line quoted string, 240 characters or fewer. State what it does, include `Use when`, end with `Don't use for` |
| `license` | Set `license: MIT` |
| Slash flags | Include both `user-invocable: false` and `disable-slash-command: true` |
| `SKILL.md` size | Strictly under 7,500 bytes |
| Reference files | Flat under `references/`, each 12,000 bytes or fewer, every file linked from `SKILL.md` |
| Long references | Files over 100 lines start with a contents list linking to section anchors |
| Self-contained links | Never link into another skill directory (`../other-skill/...`); name sibling skills in prose |

Keep instructions imperative, concise, and free of version-history tables, generic Python boilerplate, and phrases such as `Auto-activate`, `Produces`, `Expert knowledge`, or `Comprehensive`. Give one default and one escape hatch; pair hard constraints with a short rationale explaining why.

For `SKILL.md`, use a one-line purpose statement, rules that change model behavior, one minimal copy-pasteable example, and a table telling the agent when to read each reference file.

## Authoring Standards

- Prefer `ruff format` and `ruff check` as the single Python formatter and linter.
- Require Python 3.11+, PEP 604 unions (`T | None`), async I/O, and Google-style docstrings.
- Avoid inline `#` comments in repository Python code; put explanations in docstrings.
- Test public seams with `@pytest.mark.parametrize` and official fakes rather than mock-echo tests.
- When documenting code that is only in a prerelease or intentionally shows a legacy/anti-pattern example, mark the fenced block with `# pragma: prerelease-example`, `# pragma: legacy-example`, or `# pragma: anti-pattern-example`.

## Supported Harnesses

| Manifest | Purpose |
| --- | --- |
| `pyproject.toml` | Python package, validation extras, docs dependency group, and `bump-my-version` config |
| `package.json` | OpenCode plugin entry point and Markdown linting |
| `plugin.json` | Google Antigravity plugin manifest |
| `.claude-plugin/plugin.json` | Claude Code plugin manifest (no hooks) |
| `.claude-plugin/marketplace.json` | Claude Code marketplace pointing to `./` |
| `.codex-plugin/plugin.json` | Codex CLI plugin manifest (`skills: "./skills/"`, no hooks) |
| `.agents/plugins/marketplace.json` | Minimal Codex marketplace descriptor (`path: "./"`, no duplicate `version`) |
| `.opencode/plugins/litestar.js` | OpenCode V2 plugin registering skills and `litestar-reviewer` (no slash commands, no session hook) |

Keep the repository root free of `AGENTS.md` and `CLAUDE.md` so Antigravity `plugin validate --strict` stays warning-free. Contributor rules live here and in `.agents/rules/litestar-project.md`.

## Reviewer Agent

`agents/litestar-reviewer.md` is the single read-only reviewer definition used by Antigravity, Claude Code, and OpenCode. Use `#` H1 headings only (required by Antigravity), `model: inherit`, `mainAgent: false`, `subagent: true`, `readonly: true`, `inheritMcp: false`, `commandExecutionPolicy: sandbox`, and YAML lists for `disallowedTools` (including `Agent`) and `skills`. Detailed criteria live in `skills/litestar/references/review.md`.

## Health Packs

Pure-TOML rule packs under `packs/*.toml` expose retired upstream symbols and official test doubles via the `flow.health_packs` entry point (`tools.packs:get_packs_dir`). `tools/validate.py` checks every pack's schema.

## Checks and Releases

```bash
make check               # ruff, markdownlint, mypy, pyright, pytest, validate, check-skills
make docs                # sphinx-build -W -b html docs docs/_build/html
make check-upstream-releases
make release bump=minor  # bumps all 6 versioned manifests atomically
```

All 6 versioned manifests stay synced in `[[tool.bumpversion.files]]` in `pyproject.toml`. Users track the moving `release` branch rather than `main`; after verifying `make check` and `make docs`, trigger `.github/workflows/release.yml` (by pushing a signed `v*` tag or running `workflow_dispatch`) and approve the `release` environment to create the GitHub Release, fast-forward `release`, and deploy the docs site.
