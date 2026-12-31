<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/_static/banner-inline-dark.svg">
    <img src="docs/_static/banner-inline-light.svg" alt="Litestar Skills" width="640">
  </picture>
</h1>

Give your coding agent examples and guidance for building, testing, and reviewing Litestar apps.

## Install

Run this in your project, then choose your agent and the skills you want.

```bash
npx skills add litestar-org/litestar-skills#release
```

Start with `litestar` for routes and tests. Add skills for the packages you use.

This works with Codex, Claude Code, Antigravity, OpenCode, Cursor, and VS Code through Agent Skills.

Update installed skills:

```bash
npx skills update
```

Remove a skill with `npx skills remove <name>`.

<details>
<summary>Use a native plugin instead</summary>

### Codex

Install:

```bash
codex plugin marketplace add litestar-org/litestar-skills --ref release
codex plugin add litestar@litestar
```

Codex Desktop syncs on startup. To update from the CLI, run:

```bash
codex plugin marketplace upgrade litestar
```

Uninstall:

```bash
codex plugin remove litestar@litestar && codex plugin marketplace remove litestar
```

### Claude Code

Install:

```bash
claude plugin marketplace add litestar-org/litestar-skills#release
claude plugin install litestar@litestar
```

Turn on auto-update in `/plugin` under **Marketplaces**, or run:

```bash
claude plugin marketplace update litestar && claude plugin update litestar@litestar
```

Uninstall:

```bash
claude plugin uninstall litestar
```

### Antigravity

Run this to install or update:

```bash
agy plugin install https://github.com/litestar-org/litestar-skills/tree/release
```

Uninstall:

```bash
agy plugin uninstall litestar
```

### OpenCode

Install:

```bash
opencode plugin add github:litestar-org/litestar-skills#release
```

OpenCode checks for updates daily. To update now, run:

```bash
opencode plugin update
```

Uninstall:

```bash
opencode plugin remove github:litestar-org/litestar-skills#release
```

</details>

## Try it

Ask your agent in plain language:

> Add `GET /books/{book_id:int}` to my Litestar app. Look up the book by ID and return only its title and author. Test both a match and a missing book.

## Skills

| Task | Skills |
| --- | --- |
| Routes, dependencies, tests, and code review | `litestar` |
| SQL queries and SQLAlchemy repositories | `sqlspec`, `advanced-alchemy` |
| Validation and serialization | `msgspec` |
| Authentication and permissions | `litestar-security` |
| Background jobs | `litestar-queues`, `litestar-saq` |
| Frontend assets and HTML fragments | `litestar-vite`, `litestar-htmx` |
| Running the app with Granian | `litestar-granian` |
| MCP servers, email, and route discovery | `litestar-mcp`, `litestar-email`, `litestar-autowire` |
| Documentation | `litestar-docs` |
| Builds and deployment | `litestar-deployment` |
| Test databases and fixtures | `pytest-databases`, `polyfactory` |

[Documentation](https://litestar-org.github.io/litestar-skills/) · [MIT license](LICENSE)
