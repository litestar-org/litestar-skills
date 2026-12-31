# Typed Settings and Lazy Config Initialization

Contents:

- [Stack Choice](#stack-choice)
- [Pattern A: `@dataclass(slots=True)` + `get_env()`](#pattern-a-dataclassslotstrue--get_env)
- [Pattern B: `pydantic_settings.BaseSettings`](#pattern-b-pydantic_settingsbasesettings)
- [Wiring into `app.state` and DI](#wiring-into-appstate-and-di)
- [PEP 562 Lazy `app/config.py`](#pep-562-lazy-appconfigpy)

## Stack Choice

Pick one settings pattern per repository — never mix both, never read `os.getenv()` inside handlers or services, and never use `msgspec.Struct` as an env loader:

| Project Stack | Pattern |
| --- | --- |
| Fresh Litestar / `msgspec` app (zero validation overhead) | Pattern A (`@dataclass(slots=True)` + `get_env()` + `@lru_cache`) |
| Pydantic-led app / FastAPI migration / nested `__` env parsing | Pattern B (`pydantic_settings.BaseSettings` + `@lru_cache`) |

## Pattern A: `@dataclass(slots=True)` + `get_env()`

`get_env(key, default)` returns a zero-argument callable for `field(default_factory=...)` so env lookup is deferred until `Settings.from_env()` runs after `.env` loads:

```python
from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

from dotenv import load_dotenv

TRUE_VALUES: Final[frozenset[str]] = frozenset({"true", "1", "yes", "y", "t"})


def get_env(key: str, default: Any = None) -> Callable[[], Any]:
    """Return a zero-argument factory reading and coercing ``key`` from env."""

    def _load() -> Any:
        raw = os.getenv(key)
        if raw is None:
            return default
        if isinstance(default, bool):
            return raw.lower() in TRUE_VALUES
        if isinstance(default, int):
            return int(raw)
        if isinstance(default, Path):
            return Path(raw)
        if isinstance(default, list):
            return json.loads(raw) if raw.startswith("[") else [p.strip() for p in raw.split(",")]
        if isinstance(default, dict):
            return json.loads(raw)
        return raw

    return _load


@dataclass(slots=True)
class AppSettings:
    NAME: str = field(default_factory=get_env("LITESTAR_APP_NAME", "My App"))
    DEBUG: bool = field(default_factory=get_env("LITESTAR_DEBUG", False))
    SECRET_KEY: str = field(default_factory=get_env("SECRET_KEY", ""))


@dataclass(slots=True)
class DatabaseSettings:
    URL: str = field(default_factory=get_env("DATABASE_URL", "postgresql+asyncpg://app:app@localhost:5432/app"))
    POOL_MAX_SIZE: int = field(default_factory=get_env("DATABASE_POOL_MAX_SIZE", 10))


@dataclass(slots=True)
class Settings:
    app: AppSettings = field(default_factory=AppSettings)
    db: DatabaseSettings = field(default_factory=DatabaseSettings)

    @classmethod
    @lru_cache(maxsize=1, typed=True)
    def from_env(cls, dotenv_filename: str = ".env") -> Settings:
        env_file = Path(dotenv_filename)
        if env_file.is_file():
            load_dotenv(env_file, override=True)
        settings = cls()
        os.environ.setdefault("LITESTAR_APP", "app.asgi:create_app")
        os.environ.setdefault("LITESTAR_APP_NAME", settings.app.NAME)
        return settings


def get_settings() -> Settings:
    return Settings.from_env()
```

Add `@overload` signatures if strict mypy/pyright inference is needed for `field(default_factory=...)`. For single-file services, `@dataclass(frozen=True, slots=True)` with inline `os.getenv` in `default_factory` is enough.

## Pattern B: `pydantic_settings.BaseSettings`

```python
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DATABASE_", frozen=True)
    url: str = "postgresql+asyncpg://localhost/app"
    pool_size: int = 10


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="APP_",
        env_nested_delimiter="__",
        env_file=".env",
        extra="ignore",
        frozen=True,
    )
    name: str = "My App"
    debug: bool = False
    secret_key: str = ""
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    return AppSettings()
```

`APP_DATABASE__URL` maps directly to `settings.database.url`.

## Wiring into `app.state` and DI

Pass `settings` at composition root (`create_app()`):

- **Native DI**: `state=State({"settings": settings})` and `dependencies={"settings": Provide(get_settings, sync_to_thread=False)}`.
- **Dishka**: `from_context(provides=Settings, scope=Scope.APP)` on your `Provider` and `context={Settings: settings}` in `make_async_container(...)`.

## PEP 562 Lazy `app/config.py`

Defer constructing DB pools, Redis clients, `ChannelsPlugin`, or queue plugins until first attribute access so Docker asset builds, CLI subcommands, and pytest `monkeypatch.setenv` work without import-time side effects:

```python
from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from litestar.channels import ChannelsPlugin

_initialized: bool = False
channels: ChannelsPlugin


def _initialize() -> None:
    global _initialized, channels
    from litestar.channels import ChannelsPlugin
    from litestar.channels.backends.memory import MemoryChannelsBackend

    channels = ChannelsPlugin(backend=MemoryChannelsBackend(history=60), arbitrary_channels_allowed=True)
    _initialized = True


def _reset() -> None:
    global _initialized
    globals().pop("channels", None)
    _initialized = False


def __getattr__(name: str) -> Any:
    if not _initialized:
        _initialize()
        if name in globals():
            return globals()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
```

Set `_initialized = True` **last** so failed startup retries cleanly, and call `_reset()` alongside `Settings.from_env.cache_clear()` in test fixtures that mutate env vars. Avoid top-level `from app.config import channels`; import `from app import config` and read `config.channels` inside functions. See [cli-and-config.md](cli-and-config.md) and [plugins.md](plugins.md).
