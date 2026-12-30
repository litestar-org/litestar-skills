# Wheel Build and Asset Bundling

- [Backend Selection](#backend-selection)
- [Pattern A: Hatchling force-include](#pattern-a-hatchling-force-include)
- [Pattern B: Hatchling ignore-vcs](#pattern-b-hatchling-ignore-vcs)
- [Pattern C: uv_build](#pattern-c-uv_build)
- [Vite Output Inside the Package](#vite-output-inside-the-package)
- [Editable-Safe Hatchling Build Hook](#editable-safe-hatchling-build-hook)
- [Build Chain and Verification](#build-chain-and-verification)
- [Common Mistakes](#common-mistakes)

Produce a single `.whl` containing Python code, SQL migrations, templates, and compiled Vite/Bun assets so container installs, PyApp onefiles, and air-gapped deploys require zero runtime JS builds.

## Backend Selection

| Requirement | Backend |
| --- | --- |
| Pure Python + built assets inside `module-root/module-name` | `uv_build` (fastest, minimal config) |
| Explicit inclusion of `.gitignore`d asset folders | `hatchling` + `force-include` |
| Ship whole `src/py/<pkg>` tree ignoring `.gitignore` | `hatchling` + `ignore-vcs = true` |
| Custom `BuildHookInterface` or `hatch build --target binary` | `hatchling` (`uv_build` lacks hooks and `hatch-binary`) |

## Pattern A: Hatchling `force-include`

Keep `.gitignore` authoritative and explicitly include built directories:

```toml
[build-system]
build-backend = "hatchling.build"
requires = ["hatchling"]

[tool.hatch.build.targets.wheel]
include = ["CHANGELOG.md", "/app/**/*.sql", "/app/db/**/*.ini"]
packages = ["app"]

[tool.hatch.build.targets.wheel.force-include]
"app/domain/web/public" = "app/domain/web/public"
```

## Pattern B: Hatchling `ignore-vcs`

Include every file under `packages` without per-directory `force-include` entries:

```toml
[build-system]
build-backend = "hatchling.build"
requires = ["hatchling"]

[tool.hatch.build]
dev-mode-dirs = ["src/py", "."]
ignore-vcs = true
sources = ["src/py"]

[tool.hatch.build.targets.wheel]
packages = ["src/py/app"]
```

Never combine `force-include` and `ignore-vcs = true`.

## Pattern C: `uv_build`

Astral's native PEP 517 backend for pure-Python packages with pre-built assets inside the package tree:

```toml
[build-system]
requires = ["uv_build>=0.13.0,<0.14.0"]
build-backend = "uv_build"

[tool.uv.build-backend]
module-root = "src/py"
module-name = "app"
source-include = ["docs/**/*.md"]
source-exclude = ["**/tests/**"]
wheel-exclude = ["*.map", "fixtures/**"]
```

Exclusions override inclusions, and `source-exclude` drops files from both `sdist` and `wheel`. `__pycache__`, `*.pyc`, and `*.pyo` are excluded automatically. Pin the minor range matching your installed `uv`.

## Vite Output Inside the Package

Emit compiled frontend assets inside a Python package directory included in the wheel, never repo-root `./dist/`. With `litestar-vite` v0.30+, `ViteConfig(paths=PathConfig(bundle_dir=...))` writes `.litestar.json`, runs TypeGen once (`LITESTAR_VITE_SKIP_BUILD_TYPEGEN=1`), and lets `vite.config.ts` stay minimal (`litestar({ input: [...] })`):

```python
from pathlib import Path
from litestar_vite.config import PathConfig, RuntimeConfig, ViteConfig


def get_vite_config(base_dir: Path, *, dev_mode: bool = False) -> ViteConfig:
    """Configure litestar-vite to emit compiled assets inside app/domain/web/public."""
    return ViteConfig(
        dev_mode=dev_mode,
        runtime=RuntimeConfig(executor="bun", trusted_proxies="*"),
        paths=PathConfig(
            root=base_dir.parent,
            bundle_dir=Path("app/domain/web/public"),
            resource_dir=Path("resources"),
        ),
    )
```

For manual `vite.config.ts` setups, point both `build.outDir` and `litestar({ bundleDir, hotFile })` to the package-internal directory. Gitignore `bundle_dir` outputs (`hot`, `hot.hmr`), `.litestar.json`, and `.vite`, keeping only `.gitkeep`.

## Editable-Safe Hatchling Build Hook

`uv sync` performs an editable install (`version == "editable"`) before `uv run app assets build` exists. Guard custom `BuildHookInterface.initialize` hooks so editable installs warn instead of failing, and exclude `tools/build` from `mypy`/`pyright` because `hatchling` lives only in `[build-system].requires`:

```python
from pathlib import Path
import sys
from typing import Any
from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class AssetBuildHook(BuildHookInterface):
    """Verify compiled assets on wheel builds while allowing editable installs."""

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        """Create placeholder bundle_dir on editable installs; fail release wheels if empty."""
        bundle_dir = Path(self.root) / "app" / "domain" / "web" / "public"
        has_assets = bundle_dir.is_dir() and any(
            path.name not in {".gitkeep", "hot", "hot.hmr"} for path in bundle_dir.iterdir()
        )
        if version == "editable":
            bundle_dir.mkdir(parents=True, exist_ok=True)
            if not has_assets:
                print(
                    f"Warning: frontend assets not found in {bundle_dir}; continuing editable install.",
                    file=sys.stderr,
                )
            return
        if not has_assets:
            msg = f"Compiled frontend assets missing in {bundle_dir}. Run `uv run app assets build` before `uv build`."
            raise ValueError(msg)
```

```toml
[tool.hatch.build.targets.wheel.hooks.custom]
path = "tools/build/hatch_build.py"

[tool.mypy]
exclude = ["tools/build"]

[tool.pyright]
exclude = ["tools/build"]
```

## Build Chain and Verification

Order asset builds, email templates, and license collection before `uv build --wheel --clear` (add `--no-build-isolation` for offline container builds):

```makefile
.PHONY: build-assets build-wheel
build-assets:
	@uv run app assets build

build-wheel: build-assets
	@uv build --wheel --clear
```

```bash
unzip -l dist/*.whl | grep -E '\.(js|css|html|svg|png|sql|j2)$' | head
uv venv /tmp/test-venv
uv pip install --python /tmp/test-venv/bin/python dist/*.whl
/tmp/test-venv/bin/python -c "import app; print(app.__file__)"
```

## Common Mistakes

- **Vite writes to `./dist`**: wheel contains `.py` only. Fix `bundle_dir` / `build.outDir`.
- **Mixing `force-include` and `ignore-vcs = true`**: duplicate-file warnings. Pick one.
- **Missing placeholder dir in CI lint jobs**: `uv sync` fails Hatchling's `force-include` check; run `mkdir -p <bundle_dir>` before `uv sync`.
- **Tracking built assets or `.litestar.json`**: noisy diffs; gitignore outputs and keep `.gitkeep`.
