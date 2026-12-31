# PyApp Onefile Packaging

- [Simple vs Advanced](#simple-vs-advanced)
- [Simple Flavor (hatch-binary)](#simple-flavor-hatch-binary)
- [Advanced Offline Bundling](#advanced-offline-bundling)
- [Install-Dir Patch for src/app.rs](#install-dir-patch-for-srcapprs)
- [Environment Variable Reference](#environment-variable-reference)
- [Portable glibc with cargo-zigbuild](#portable-glibc-with-cargo-zigbuild)
- [Pre-Extracted Containers and Verification](#pre-extracted-containers-and-verification)
- [Version Sync-Point Matrix](#version-sync-point-matrix)

Package a built Litestar wheel into a single-file **PyApp** executable, either online (`hatch-binary`) or fully offline with pre-staged `python-build-standalone` dependencies and portable glibc.

## Simple vs Advanced

| Need | Flavor |
| --- | --- |
| Users have PyPI access, default XDG install dir, recent OS | Simple (`hatch-binary`) |
| Air-gapped installs, custom compiled-in install dir, glibc < 2.28, or platform wheels | Advanced (PEP 723 `bundler.py` + `cargo-zigbuild`) |

For Rust-free cross-platform assembly without `self update`, see [scie-bundler.md](scie-bundler.md).

## Simple Flavor (`hatch-binary`)

```toml
[build-system]
build-backend = "hatchling.build"
requires = ["hatchling"]

[project.scripts]
app = "app.__main__:run"

[tool.hatch.build.targets.binary]
pyapp-version = "0.31.0"
python-version = "3.13"
scripts = ["app"]
```

Hatchling's binary builder inherits `PYAPP_*` from the process environment (it does **not** set `PYAPP_PROJECT_PATH` automatically or read a `[tool.hatch.build.targets.binary.env]` table):

```bash
uv build --wheel --clear
PYAPP_PROJECT_PATH="$(realpath dist/app-*.whl)" \
PYAPP_DISTRIBUTION_EMBED=1 \
PYAPP_FULL_ISOLATION=1 \
PYAPP_UV_ENABLED=1 \
  uvx hatch build --target binary
```

Output lands at `dist/binary/<script>-<version>` (or `-<CARGO_BUILD_TARGET>` when cross-compiling).

## Advanced Offline Bundling

Invoke PEP 723 bundler scripts via `uv run tools/bundler.py build ...` — never `uv run python tools/bundler.py ...` (which ignores `/// script` dependencies and runs inside `.venv`).

1. Clone `https://github.com/ofek/pyapp` at a pinned tag (`v0.31.0`).
2. Build the wheel and export locked runtime requirements:

```bash
uv build --wheel --clear
uv export --frozen --no-dev --no-editable --no-hashes --no-header --no-emit-project > dist/requirements.txt
echo "$(realpath dist/app-*.whl)" >> dist/requirements.txt
```

1. Run `tools/bundler.py build` to download `python-build-standalone` (`install_only_stripped`), install wheels into `site-packages` with `--python-platform` (`x86_64-manylinux_2_28` or `2_34`; verify resolved wheel tags so a `2_34` wheel never slips into a `2_28` bundle), patch `src/app.rs`, and pack `dist/python-dist.tar.gz`.
2. Compile PyApp with `PYAPP_DISTRIBUTION_PATH` and `PYAPP_SKIP_INSTALL=true`, then delete `dist/.scratch` and `dist/python-dist.tar.gz` before Docker steps:

```bash
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
export BZIP2_SYS_STATIC=1 LZMA_API_STATIC=1
export PYAPP_PROJECT_PATH="$(realpath dist/app-*.whl)"
export PYAPP_DISTRIBUTION_PATH="$(realpath dist/python-dist.tar.gz)"
export PYAPP_DISTRIBUTION_EMBED=true
export PYAPP_DISTRIBUTION_PYTHON_PATH="python/bin/python3"
export PYAPP_SKIP_INSTALL=true
export PYAPP_FULL_ISOLATION=true
export PYAPP_ALLOW_UPDATES=true
unset PYAPP_PROJECT_DEPENDENCY_FILE

cd dist/.scratch
cargo zigbuild --release --target x86_64-unknown-linux-gnu.2.17
cp target/x86_64-unknown-linux-gnu.2.17/release/pyapp ../../dist/app
cd ../.. && chmod +x dist/app && rm -rf dist/.scratch dist/python-dist.tar.gz
```

In PyApp `v0.29.0`–`v0.31.0`, `bzip2 = "0.6.0"` uses pure-Rust `libbz2-rs-sys` by default and there is no `xz`/`lzma` dependency; keeping `BZIP2_SYS_STATIC=1` / `LZMA_API_STATIC=1` protects older pins.

## Install-Dir Patch for `src/app.rs`

PyApp `v0.29.0`–`v0.31.0` resolves the extraction path in `initialize()` via `platform_dirs().data_local_dir().join(project_name()).join(distribution_id()).join(project_version())`. To bake in a relocatable `$HOME`-relative default (such as `~/.myapp/runtime`), patch `src/app.rs` before `cargo zigbuild`:

```python
import contextlib
import re
from pathlib import Path


def _rust_str(value: str) -> str:
    """Format a Python string as an escaped Rust string literal."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def patch_pyapp_install_dir(pyapp_dir: Path, install_dir: Path) -> None:
    """Patch PyApp src/app.rs to replace the default installation directory."""
    app_rs = pyapp_dir / "src" / "app.rs"
    content = app_rs.read_text(encoding="utf-8")
    resolved = install_dir.expanduser().resolve()
    replacement = f"std::path::PathBuf::from({_rust_str(str(resolved))})"
    with contextlib.suppress(ValueError):
        rel = resolved.relative_to(Path.home().resolve())
        expr = 'directories::BaseDirs::new().expect("could not find base directories").home_dir()'
        for part in rel.parts:
            expr += f".join({_rust_str(part)})"
        replacement = expr
    pattern = re.compile(
        r"platform_dirs\(\)\s*\.data_local_dir\(\)\s*"
        r"\.join\(project_name\(\)\)\s*"
        r"\.join\(distribution_id\(\)\)\s*"
        r"\.join\(project_version\(\)\)"
    )
    app_rs.write_text(pattern.sub(replacement, content, count=1), encoding="utf-8")
```

For runtime-only overrides without patching, set `PYAPP_INSTALL_DIR_<PROJECT_NAME>=/custom/path` (uppercased `PYAPP_PROJECT_NAME`, `-` → `_`; keep it set for `self remove` and `self restore`).

## Environment Variable Reference

| Variable | Phase | Effect |
| --- | --- | --- |
| `PYAPP_PROJECT_PATH` | Build | Local wheel path to embed (required with `hatch-binary` to avoid fetching from PyPI) |
| `PYAPP_PROJECT_NAME` / `PYAPP_PROJECT_VERSION` | Build | Baked-in project identity |
| `PYAPP_PYTHON_VERSION` | Build | Target Python major.minor |
| `PYAPP_DISTRIBUTION_PATH` | Build | Local pre-built tarball (never pass an HTTPS URL) |
| `PYAPP_DISTRIBUTION_SOURCE` | Build | Remote URL for a custom distribution archive |
| `PYAPP_DISTRIBUTION_EMBED` | Build | Embed archive inside binary (~50-500 MB, offline) |
| `PYAPP_DISTRIBUTION_PYTHON_PATH` | Build | Interpreter path inside tarball (`python/bin/python3` or `python\python.exe`) |
| `PYAPP_DISTRIBUTION_VARIANT_GIL` | Build | Set `freethreaded` on Python 3.13+ for no-GIL PBS builds |
| `PYAPP_SKIP_INSTALL` | Build | Skip first-run `uv pip install` when deps are pre-staged |
| `PYAPP_FULL_ISOLATION` / `PYAPP_UV_ENABLED` | Build | Isolated venv per version; use `uv pip` when installing |
| `PYAPP_ALLOW_UPDATES` | Build | Enable `<binary> self update` |
| `PYAPP_INSTALL_DIR_<PROJECT_NAME>` | Runtime | Override extraction directory at runtime |
| `PYAPP` | Runtime | Set to `1` (or binary path with `PYAPP_PASS_LOCATION=1`) inside spawned Python |

## Portable glibc with `cargo-zigbuild`

Plain `cargo build --release` on Ubuntu 24.04 binds `GLIBC_2.39`, breaking Debian Bookworm / distroless (`GLIBC_2.36`) and older distros. Require `cargo-zigbuild` on Linux and fail hard if missing:

```bash
ZIG_VERSION="0.15.2"
mkdir -p ~/.local/zig
curl -fsSL "https://ziglang.org/download/${ZIG_VERSION}/zig-x86_64-linux-${ZIG_VERSION}.tar.xz" \
  | tar -xJ --strip-components=1 -C ~/.local/zig
uv tool install cargo-zigbuild
echo "$HOME/.local/zig" >> "$GITHUB_PATH"
echo "$(uv tool dir --bin)" >> "$GITHUB_PATH"
echo "$HOME/.cargo/bin" >> "$GITHUB_PATH"
```

## Pre-Extracted Containers and Verification

Pre-extract inside a Debian builder with `HOME=/app /usr/local/bin/app --help`, `chown -R 65532:65532 /app`, and invoke `/app/.app/runtime/bin/python -m ...` directly in `CMD` (see [docker-distroless.md](docker-distroless.md)).

```bash
ldd dist/app
docker run --rm --network=none -v "$PWD/dist:/opt/dist:ro" \
  gcr.io/distroless/cc-debian13:nonroot /opt/dist/app --help
```

## Version Sync-Point Matrix

Keep these files aligned on every bump (simple `hatch-binary` needs only `pyproject.toml` + `release.yml`):

| File | Python ver | PyApp ver | PBS URL | Install dir |
| --- | :---: | :---: | :---: | :---: |
| `pyproject.toml` | ✓ | ✓ | — | — |
| `tools/scripts/build-onefile-package.sh` | ✓ | ✓ | — | ✓ |
| `tools/bundler.py` | ✓ | — | ✓ | — |
| `.github/workflows/release.yml` | ✓ | ✓ | — | — |
| `.github/workflows/ci.yml` | ✓ | — | — | — |
| `.github/actions/setup-python/action.yml` | ✓ | — | — | — |
| App CLI default (`--install-dir`) | — | — | — | ✓ |

When bumping PyApp, verify the `src/app.rs` regex still matches and re-run the offline Docker smoke test. Roll back via `git revert` on one-bump-per-PR commits.
