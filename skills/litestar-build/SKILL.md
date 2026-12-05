---
name: litestar-build
description: "Use when working with uv build, uv_build, hatch build, PyApp, scie-jump, PYAPP_*, wheel assets, GitHub release matrices, cargo-zigbuild, or python-build-standalone. Not for runtime deployment."
---

# litestar-build

Build-side packaging patterns for Litestar applications: producing a self-contained wheel (`uv_build` or `hatchling`) with embedded Vite/Bun frontend assets, wrapping it in a **PyApp** or **`scie-jump`** onefile binary, and wiring **GitHub Actions** CI/release pipelines.

Counterpart to [litestar-deployment](../litestar-deployment/SKILL.md) — build produces artifacts; deployment runs them.

## Core Architecture: Self-Contained Wheel

A release wheel bundles Python code (`src/py/app/` or `app/`), SQL migrations, Jinja templates, and compiled Vite/Bun assets so container installs, PyApp onefiles, and PyPI uploads require zero runtime `bun run build`.

| Property | Bundled in Wheel | External CDN |
| --- | --- | --- |
| Artifacts & alignment | 1 `.whl` or binary; atomic API + UI lockstep | 2+ artifacts; skew risk |
| PyApp onefile / air-gapped | Required; works offline | Cannot bundle or run air-gapped |
| Frontend-only deploys | Rebuild + redeploy wheel | Push to CDN only |

Rule: **Vite's `build.outDir` and `ViteConfig(paths=PathConfig(bundle_dir=...))` must target a directory inside the packaged Python module** (`app/domain/web/public` or `src/py/app/server/static/web`), never `./dist/` at the repo root. In `litestar-vite` v0.30+, `ViteConfig` writes `.litestar.json` so `vite.config.ts` needs only `litestar({ input: [...] })` while `litestar assets build` exports metadata, runs TypeGen once (`LITESTAR_VITE_SKIP_BUILD_TYPEGEN=1`), and emits assets into `bundle_dir`.

## Code Style Rules

- Emit compiled frontend bundles (`PathConfig.bundle_dir` / `build.outDir`) inside a Python package directory included by `uv_build` or `hatchling`.
- Pick one wheel asset strategy: `uv_build`, Hatchling `force-include`, or Hatchling `ignore-vcs = true` — never mix `force-include` and `ignore-vcs = true`.
- Guard custom Hatchling hooks (`BuildHookInterface.initialize`) with `if version == "editable":` (warn to `sys.stderr`, create placeholder dir, return early) so `uv sync` succeeds before assets build, and exclude `tools/build` from `mypy`/`pyright`.
- Run PEP 723 scripts via `uv run <script>.py` (isolated `/// script` deps), reserving `uv run python <script>.py` for scripts using the project `.venv`.
- Run asset builds, templates, and license collection before `uv build --wheel --clear`.
- Treat `PYAPP_*` variables as compile-time inputs (except runtime `PYAPP_INSTALL_DIR_<PROJECT_NAME>` and runtime `PYAPP` marker); distinguish `PYAPP_DISTRIBUTION_PATH` (local tarball) from `PYAPP_DISTRIBUTION_SOURCE` (remote URL).
- Build portable Linux PyApp binaries with `cargo zigbuild --release --target <arch>-unknown-linux-gnu.2.17` (`BZIP2_SYS_STATIC=1`, `LZMA_API_STATIC=1`), adding `$(uv tool dir --bin)` and `$HOME/.cargo/bin` to `PATH`/`$GITHUB_PATH`.

## Quick Reference

| Topic | Reference | Key Commands / Config |
| --- | --- | --- |
| Wheel build + asset bundling | [references/wheel-assets.md](references/wheel-assets.md) | `uv build --wheel --clear`, `uv_build`, `hatchling` |
| PyApp — Simple (`hatch-binary`) | [references/pyapp-simple.md](references/pyapp-simple.md) | `hatch build --target binary` |
| PyApp — Advanced (offline, glibc 2.17) | [references/pyapp-advanced.md](references/pyapp-advanced.md) | `uv run tools/bundler.py build`, `cargo zigbuild` |
| Standalone onefile (`scie-jump`) | [references/scie-bundler.md](references/scie-bundler.md) | `uv export`, `uv pip install --target`, `scie-jump` |
| GitHub Actions CI | [references/github-ci.md](references/github-ci.md) | `astral-sh/setup-uv@v10.3.3`, `oven-sh/setup-bun@v2` |
| GitHub Actions Release | [references/github-release.md](references/github-release.md) | Multi-platform matrix, `gh release create` |
| Upgrading Python / PyApp | [references/upgrading.md](references/upgrading.md) | Synced version pins |

### Build Backend Comparison (`uv_build` vs `hatchling`)

| Requirement | Backend & Config |
| --- | --- |
| Pure Python + built assets inside `module-root/module-name` | `uv_build>=0.13.0,<0.14.0` (`[tool.uv.build-backend]`: `module-root`, `module-name`, `source-include`, `source-exclude`, `wheel-exclude`; exclusions override inclusions, and `source-exclude` drops files from both `sdist` and `wheel`) |
| `.gitignore`d asset folders included explicitly | `hatchling` + `[tool.hatch.build.targets.wheel.force-include]` (`litestar-fullstack-inertia`) |
| Ship entire `src/py/<pkg>` tree ignoring `.gitignore` | `hatchling` + `ignore-vcs = true` (`litestar-fullstack`) |
| Custom `BuildHookInterface` or `hatch build --target binary` | `hatchling` (`uv_build` does not support Python build hooks or `hatch-binary`) |

See [references/wheel-assets.md](references/wheel-assets.md) for full `pyproject.toml`, multi-asset `Makefile`, `uv build --wheel --no-build-isolation --clear` offline builds, and `AssetBuildHook` configurations.

<workflow>

## Workflow

1. **Point Vite output inside the Python package**: Set `PathConfig(bundle_dir=...)` (or Vite `build.outDir` + `litestar({ bundleDir, hotFile })`) inside the packaged Python module.
2. **Select the build backend**: Use `uv_build` (`[tool.uv.build-backend]` `module-root`, `module-name`, `source-exclude`, `wheel-exclude`) for fast pure-Python builds without hooks, or `hatchling` (`force-include` OR `ignore-vcs = true`, plus editable-safe `BuildHookInterface` or `hatch-binary`).
3. **Wire the ordered build chain**: Run `install` → `build-assets` (`uv run app assets build`) → `build-wheel` (`uv build --wheel --clear`) so stale wheels never survive in `dist/`.
4. **Add a onefile bundler (if needed)**:
   - **PyApp Simple**: Configure `[tool.hatch.build.targets.binary]`, export `PYAPP_PROJECT_PATH`, `PYAPP_DISTRIBUTION_EMBED=1`, `PYAPP_FULL_ISOLATION=1`, `PYAPP_UV_ENABLED=1`, and run `hatch build --target binary`.
   - **PyApp Advanced**: Run `uv run tools/bundler.py build` (PEP 723 script) targeting `x86_64-manylinux_2_28` / `manylinux_2_34` (verifying wheel glibc tags), set `PYAPP_DISTRIBUTION_PATH` + `PYAPP_SKIP_INSTALL=true`, patch `src/app.rs`, and compile via `cargo zigbuild --target <arch>-unknown-linux-gnu.2.17`. For pre-extracted containers, extract with `HOME=/app` during build and invoke the extracted interpreter directly at runtime to avoid `uv pip` shebang breakage.
   - **`scie-jump`**: Stage `uv export` + wheel via `uv pip install --target` into `python-build-standalone`, render `lift.json`, and assemble with `<host-scie-jump> --scie-jump <target-scie-jump> lift.json`.
5. **Wire GitHub Actions CI & Releases**: Create placeholder `bundle_dir` dirs before `uv sync` in non-build CI jobs, upload coverage from one Python matrix cell, clean up `dist/.scratch` / host extractions before Docker builds, and gate releases on CI.

</workflow>

<guardrails>

## Guardrails

- **Build assets inside the Python package and run `uv build --wheel --clear` last** — `./dist/` at repo root is excluded from the wheel; pick either `force-include` or `ignore-vcs = true`, never both.
- **Make editable installs succeed without built assets** — guard `BuildHookInterface.initialize` with `if version == "editable":` and `mkdir -p <bundle_dir>` in CI lint/typecheck jobs before `uv sync`.
- **Use `uv run <script>.py` for PEP 723 scripts** — `uv run python <script>.py` ignores `/// script` inline metadata and runs against the project `.venv`.
- **Verify Linux wheel glibc tags and `PYAPP_DISTRIBUTION_*`** — check `manylinux_2_28` vs `manylinux_2_34` tags on bundled wheels; use `PYAPP_DISTRIBUTION_PATH` for local tarballs and `PYAPP_DISTRIBUTION_SOURCE` for remote URLs; treat all `PYAPP_*` vars except `PYAPP_INSTALL_DIR_<PROJECT_NAME>` as build-time inputs.
- **Enforce `cargo-zigbuild` on Linux and clean runner disk** — never fall back silently to host `cargo build --release` (which binds host `GLIBC_2.39+`); add `$(uv tool dir --bin)` and `$HOME/.cargo/bin` to `PATH`, set `BZIP2_SYS_STATIC=1` + `LZMA_API_STATIC=1`, and delete `dist/.scratch`, `dist/python-dist.tar.gz`, and host extractions before container steps.
- **Pre-extracted PyApp containers** — set `HOME=/app` during image extraction and invoke the extracted Python interpreter directly at runtime so `uv pip` shebang paths stay valid under non-root UID `65532`.
- **Gitignore build artifacts and `.litestar.json`** — exclude `bundle_dir` outputs (`hot`, `hot.hmr`) and `.litestar.json` from git, pin exact `uv`/`bun` versions in CI, and upload coverage from one Python version only.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] `uv build --wheel --clear` succeeds after asset build and `unzip -l dist/*.whl` includes compiled `.js`/`.css`/`.html` assets
- [ ] Fresh `uv venv` + `uv pip install dist/*.whl` imports and serves assets with no build step; `.gitignore` excludes `bundle_dir` (`hot`, `hot.hmr`) and `.litestar.json`
- [ ] Custom Hatchling hooks pass `uv sync` when `version == "editable"`; CI lint jobs create placeholder `bundle_dir`
- [ ] PyApp binaries (`>= 50 MB`) show only `libc`/`libm`/`libpthread` via `ldd` and pass `docker run --rm --network=none gcr.io/distroless/cc-debian13:nonroot /opt/dist/<app> --help`
- [ ] Bundled Linux wheels match the target `manylinux_2_28` / `2_34` floor; pre-extracted containers extract with `HOME=/app` and invoke the interpreter directly
- [ ] CI pins `uv`/`bun`, uploads coverage once, and cleans PyApp scratch artifacts before Docker steps

</validation>

<example>

## Example

**Task:** Package a `uv_build` Litestar app with Vite assets inside the package, plus a `hatchling` + `hatch-binary` PyApp configuration.

```toml
# Option A: uv_build (pure Python + Vite assets under src/py/app/server/static/web)
[build-system]
requires = ["uv_build>=0.13.0,<0.14.0"]
build-backend = "uv_build"

[tool.uv.build-backend]
module-root = "src/py"
module-name = "app"
source-exclude = ["**/tests/**"]
wheel-exclude = ["*.map", "fixtures/**"]
```

```toml
# Option B: hatchling force-include + PyApp simple binary (litestar-fullstack-inertia style)
[build-system]
build-backend = "hatchling.build"
requires = ["hatchling"]

[tool.hatch.build.targets.wheel]
packages = ["app"]

[tool.hatch.build.targets.wheel.force-include]
"app/domain/web/public" = "app/domain/web/public"

[tool.hatch.build.targets.binary]
pyapp-version = "0.31.0"
python-version = "3.13"
scripts = ["app"]
```

```bash
make build-assets && uv build --wheel --clear
PYAPP_PROJECT_PATH="$(realpath dist/*.whl)" PYAPP_DISTRIBUTION_EMBED=1 PYAPP_FULL_ISOLATION=1 PYAPP_UV_ENABLED=1 \
  hatch build --target binary
```

Canonical references: [litestar-fullstack-inertia](https://github.com/litestar-org/litestar-fullstack-inertia) (`force-include` + `hatch-binary`) and [litestar-fullstack](https://github.com/litestar-org/litestar-fullstack) (`ignore-vcs = true`).

</example>

## References Index

- [Wheel Build + Asset Bundling](references/wheel-assets.md) — `uv_build`, `hatchling` (`force-include` / `ignore-vcs`), `AssetBuildHook`, multi-asset `Makefile`.
- [PyApp — Simple (hatch-binary)](references/pyapp-simple.md) — `[tool.hatch.build.targets.binary]` and 4-platform release matrix.
- [PyApp — Advanced](references/pyapp-advanced.md) — Offline PBS bundling, `manylinux_2_28`/`2_34`, `PYAPP_DISTRIBUTION_PATH` vs `SOURCE`, containerized PyApp, `cargo-zigbuild`.
- [Standalone Onefiles (`scie-jump`)](references/scie-bundler.md) — Cross-platform `lift.json` assembly without Rust/Zig.
- [GitHub Actions — CI](references/github-ci.md) — Matrix tests, placeholder dirs, disk cleanup, sentinel gates.
- [GitHub Actions — Release](references/github-release.md) — Tag triggers, binary matrix, `gh release create`.
- [Upgrading Python / PyApp](references/upgrading.md) — Files to update in sync.

## Official References

- <https://ofek.dev/pyapp/> — PyApp documentation
- <https://github.com/a-scie/jump> — `scie-jump` launcher and `lift.json` spec
- <https://hatch.pypa.io/latest/config/build/> — Hatchling build config
- <https://docs.astral.sh/uv/concepts/build-backend/> — `uv_build` backend configuration
- <https://docs.astral.sh/uv/guides/scripts/> — PEP 723 inline script dependencies
- <https://github.com/rust-cross/cargo-zigbuild> — `cargo-zigbuild` for portable glibc

## Cross-References

- [litestar-deployment](../litestar-deployment/SKILL.md) — runtime deployment consuming built wheels and PyApp artifacts
- [litestar-vite](../litestar-vite/SKILL.md) — Vite pipeline, TypeGen, and HMR
- [litestar-granian](../litestar-granian/SKILL.md) — Granian ASGI server

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [CI/CD](../litestar-styleguide/references/ci-cd.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
