# Standalone Onefiles with `scie-jump`

- [PyApp vs scie-jump](#pyapp-vs-scie-jump)
- [Target Matrix](#target-matrix)
- [Build and Stage Pipeline](#build-and-stage-pipeline)
- [Manifest and Assembly](#manifest-and-assembly)
- [Guardrails](#guardrails)

Build self-contained executables using [`a-scie/jump`](https://github.com/a-scie/jump) (`v1.13.0`), `python-build-standalone`, and `uv`-staged `site-packages` with zero Rust or Zig toolchain.

## PyApp vs `scie-jump`

| Dimension | PyApp (`ofek/pyapp`) | `scie-jump` (`a-scie/jump`) |
| --- | --- | --- |
| Build toolchain | Rust (`cargo`) + `cargo-zigbuild` on Linux | Prebuilt `scie-jump` stub binaries |
| Dependency staging | First-run install unless pre-staged tarball | Build-time `uv pip install --target` |
| Cross-OS assembly | Host toolchain per target | Single host via `--scie-jump <target>` |
| Runtime cache | `~/.<app>/runtime` (`PYAPP_INSTALL_DIR_<PROJECT_NAME>`) | `~/.cache/nce` (`SCIE_BASE`) |
| Self-management | `self update` / `remove` / `restore` | Replace binary (`SCIE=inspect`) |

## Target Matrix

| Target | `scie-jump` `v1.13.0` asset | PBS triple | `uv --python-platform` | Archive |
| --- | --- | --- | --- | --- |
| Linux x86_64 | `scie-jump-linux-x86_64` | `x86_64-unknown-linux-gnu` | `x86_64-manylinux_2_17` | `.tar.gz` |
| Linux aarch64 | `scie-jump-linux-aarch64` | `aarch64-unknown-linux-gnu` | `aarch64-manylinux_2_17` | `.tar.gz` |
| macOS arm64 | `scie-jump-macos-aarch64` | `aarch64-apple-darwin` | `aarch64-apple-darwin` | `.tar.gz` |
| macOS Intel | `scie-jump-macos-x86_64` | `x86_64-apple-darwin` | `x86_64-apple-darwin` | `.tar.gz` |
| Windows x86_64 | `scie-jump-windows-x86_64.exe` | `x86_64-pc-windows-msvc` | `x86_64-pc-windows-msvc` | `.zip` |

Always verify downloaded `scie-jump` stubs and `python-build-standalone` (`install_only_stripped`) archives against pinned SHA-256 digests.

## Build and Stage Pipeline

1. Build the wheel and export frozen runtime requirements:

```bash
uv build --wheel --clear
uv export --format requirements.txt --color never --no-annotate \
  --frozen --no-dev --no-editable --no-hashes --no-header --no-emit-project \
  -o dist/.scratch/requirements.txt
```

1. Verify SHA-256 and extract `python-build-standalone` safely with `filter="data"`:

```python
import hashlib
import tarfile
from pathlib import Path


def verify_sha256(path: Path, expected_hex: str) -> None:
    """Verify file integrity against an expected SHA-256 digest."""
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected_hex.lower():
        msg = f"SHA-256 mismatch for {path.name}: expected {expected_hex}, got {actual}"
        raise ValueError(msg)


def safe_extract_tar(archive: Path, dest: Path) -> None:
    """Extract a tar.gz archive safely with path-traversal filtering."""
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tf:
        tf.extractall(dest, filter="data")
```

1. Stage dependencies and wheel into `site-packages` (`python/lib/python3.13/site-packages` on POSIX, `python/Lib/site-packages` on Windows):

```bash
# Same-host build:
uv pip install \
  --target dist/.scratch/staging/python/lib/python3.13/site-packages \
  --python dist/.scratch/staging/python/bin/python3 \
  --compile-bytecode --reinstall \
  -r dist/.scratch/requirements.txt dist/my_app-*.whl

# Cross-platform build (requires binary wheels for target):
uv pip install \
  --target dist/.scratch/staging/python/Lib/site-packages \
  --python-platform x86_64-pc-windows-msvc --python-version 3.13 \
  --reinstall -r dist/.scratch/requirements.txt dist/my_app-*.whl
```

Pack `<staging>/python/` into `dist/.scratch/python-dist.tar.gz` (preserving `+x` on `python/bin/*`) or `python-dist.zip` (Windows).

## Manifest and Assembly

Write `dist/.scratch/lift.json`:

```json
{
  "scie": {
    "jump": { "size": 1731520, "version": "1.13.0" },
    "lift": {
      "name": "my-app",
      "description": "Self-contained my-app executable",
      "load_dotenv": false,
      "base": "{scie.env.SCIE_BASE}",
      "files": [
        {
          "name": "python-dist.tar.gz",
          "key": "python-dist",
          "size": 52428800,
          "hash": "<sha256-of-python-dist.tar.gz>",
          "type": "tar.gz"
        }
      ],
      "boot": {
        "commands": {
          "": {
            "exe": "{python-dist}/python/bin/python3",
            "args": ["-s", "-m", "my_app"],
            "env": {
              "=PYTHONNOUSERSITE": "1",
              "=PYTHONPATH": "",
              "SSL_CERT_FILE": "{python-dist}/python/lib/python3.13/site-packages/certifi/cacert.pem"
            }
          }
        }
      }
    }
  }
}
```

For Windows, switch to `"type": "zip"`, `"exe": "{python-dist}/python/python.exe"`, and `Lib/site-packages/certifi/cacert.pem`. Prefixing `=` overrides host `PYTHONNOUSERSITE` and `PYTHONPATH`; `"load_dotenv": false` prevents loading arbitrary `.env` files from the caller's cwd.

```bash
./bin/scie-jump-linux-x86_64 \
  --scie-jump ./bin/scie-jump-windows-x86_64.exe \
  dist/.scratch/lift.json
sha256sum dist/my-app-windows-x86_64.exe > dist/my-app-windows-x86_64.exe.sha256
```

## Guardrails

- Include `certifi` in runtime dependencies whenever setting `SSL_CERT_FILE` to `certifi/cacert.pem`.
- Keep `-s` alongside `=PYTHONNOUSERSITE: "1"` to isolate user site-packages.
- Cross-staging fails on sdists without target wheels; build those on a native runner or wheelhouse.
- Clean `dist/.scratch` and `~/.cache/nce` (`$SCIE_BASE`) before downstream Docker builds.
