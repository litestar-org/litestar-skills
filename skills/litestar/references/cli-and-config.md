# CLI Discovery, Commands, Env Vars, and Config

## Autodiscovery

Without `--app` or `LITESTAR_APP`, `litestar` checks the working directory (or `--app-dir`) in order:

1. Paths: `app.py`, `app/__init__.py` (+ submodules), `application.py`, `application/__init__.py` (+ submodules).
2. Symbols: `app` or `application` (`Litestar` instance), any global `Litestar` instance, `create_app` callable, or any callable annotated `-> Litestar`.

For `src/` layouts, pass `--app` / `--app-dir` or set `LITESTAR_APP`:

```bash
export LITESTAR_APP="app.main:create_app"
litestar --app app.main:create_app --app-dir src info
```

If `python-dotenv` is installed, the CLI loads `.env` from cwd before resolving `LITESTAR_*`.

## Environment Variables

| Env Var | CLI Flag | Purpose |
| --- | --- | --- |
| `LITESTAR_APP` | `--app` | `module:attribute` import path. |
| `LITESTAR_APP_NAME` | — | CLI banner display name. |
| `LITESTAR_HOST` / `LITESTAR_PORT` | `-H` / `-p` | Bind host (`127.0.0.1`) and port (`8000`). |
| `LITESTAR_RELOAD` | `-r` / `--reload` | Dev auto-reload. |
| `LITESTAR_RELOAD_DIRS` / `_INCLUDES` / `_EXCLUDES` | `-R` / `-I` / `-E` | Reload watch directories and globs. |
| `LITESTAR_WEB_CONCURRENCY` / `WEB_CONCURRENCY` | `-W` / `--wc` | Worker count (default `1`). |
| `LITESTAR_DEBUG` / `LITESTAR_PDB` | `-d` / `-P` | Debug mode / drop into `pdb` on exception. |
| `LITESTAR_QUIET_CONSOLE` | — | Suppress non-essential Rich output. |
| `LITESTAR_FILE_DESCRIPTOR` / `LITESTAR_UNIX_DOMAIN_SOCKET` | `-F` / `-U` | Bind FD or Unix socket. |
| `LITESTAR_SSL_CERT_PATH` / `LITESTAR_SSL_KEY_PATH` | `--ssl-certfile` / `--ssl-keyfile` | TLS cert and key paths. |
| `LITESTAR_CREATE_SELF_SIGNED_CERT` | `--create-self-signed-cert` | Generate local self-signed TLS cert. |

## Built-in and Plugin Commands

| Command | Purpose |
| --- | --- |
| `litestar info` | Show Litestar version, debug flag, app path, and plugins. |
| `litestar run` | Run dev server (Uvicorn, or Granian when `GranianPlugin` is registered). |
| `litestar routes` | Print route table (`--schema`, `--exclude`). |
| `litestar version` | Print version (`-s` / `--short`). |
| `litestar schema openapi` | Export OpenAPI spec (`--output openapi_schema.json\|.yaml`). |
| `litestar schema typescript` | Export TS OpenAPI types (`--output`, `--namespace`). |
| `litestar sessions delete <id>` / `clear` | Manage server-side sessions in the configured store. |

First-party plugins attach subcommands automatically: `SQLAlchemyPlugin` / `SQLSpecPlugin` (`database`), `GranianPlugin` (`run`), `SAQPlugin` (`workers`), `QueuePlugin` (`queues`), `VitePlugin` (`assets`).

## `CLIPlugin` and `server_lifespan`

```python
from collections.abc import Iterator
from contextlib import contextmanager

import click
from litestar import Litestar
from litestar.config.app import AppConfig
from litestar.plugins import CLIPlugin, InitPlugin


class MaintenancePlugin(InitPlugin, CLIPlugin):
    """Attach a custom CLI command and wrap server startup."""

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        return app_config

    def on_cli_init(self, cli: click.Group) -> None:
        @cli.command(name="seed-reference-data")
        def seed_reference_data(app: Litestar) -> None:
            click.echo(f"Seeding data for {app.debug=}")

    @contextmanager
    def server_lifespan(self, app: Litestar) -> Iterator[None]:
        _ = app
        yield
```

## Project Config (`pyproject.toml` / `litestar.toml`)

Keep static layout metadata in `[tool.litestar]` (or `litestar.toml`) and runtime credentials/DSNs in `.env` + settings modules (see [settings.md](settings.md)):

```toml
[tool.litestar]
app = "app.asgi:create_app"

[tool.litestar.vite]
bundle_dir = "public"
resource_dir = "resources"
use_server_lifespan = true
```
