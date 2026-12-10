---
trigger: model_decision
description: Repository conventions when editing litestar-skills itself (skills, subagents, hooks, manifests, packs, and validation).
---

# `litestar-skills` Workspace Conventions

- Follow [`CONTRIBUTING.md`](../../CONTRIBUTING.md) for skill authoring rules, single-root multi-harness architecture, subagent rules, health packs, and release steps.
- Style baseline for every skill: [`skills/litestar-styleguide/SKILL.md`](../../skills/litestar-styleguide/SKILL.md).
- Keep plugin root free of `AGENTS.md` and `CLAUDE.md` so Antigravity `plugin validate --strict` stays warning-free without injecting contributor notes globally.
- Run canonical verification via `make`: `make lint`, `make type-check`, `make test`, `make validate`, `make check`.
