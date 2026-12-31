---
trigger: model_decision
description: Repository conventions when editing litestar-skills itself (skills, subagent, OpenCode plugin, manifests, packs, docs, and validation).
---

# `litestar-skills` Workspace Conventions

- Follow [`CONTRIBUTING.md`](../../CONTRIBUTING.md) for skill format rules, the 4-harness layout, reviewer agent rules, health packs, and release steps.
- Keep plugin root free of `AGENTS.md` and `CLAUDE.md` so Antigravity `plugin validate --strict` stays warning-free.
- Keep every skill self-contained (zero cross-skill relative links), under 7,500 bytes in `SKILL.md`, with single-line descriptions under 240 chars and both `user-invocable: false` and `disable-slash-command: true`.
- Run canonical checks via `make`: `make lint`, `make type-check`, `make test`, `make validate`, `make docs`, `make check`.
