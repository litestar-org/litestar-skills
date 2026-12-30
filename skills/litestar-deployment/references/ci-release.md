# GitHub Actions CI and Release Pipelines

- [CI Job Essentials](#ci-job-essentials)
- [Placeholder Asset Directory](#placeholder-asset-directory)
- [Release Pipeline Shape](#release-pipeline-shape)
- [Multi-Platform Matrix and Publish](#multi-platform-matrix-and-publish)
- [Common Pitfalls](#common-pitfalls)

GitHub Actions defaults for Litestar wheel builds, PyApp/scie onefiles, container packaging, and `v*` releases.

## CI Job Essentials

- Pin `astral-sh/setup-uv@v10.3.3` (avoid moving `@v10` tags) and `oven-sh/setup-bun@v2`; install Python via `uv python install <version>`.
- Run `coverage` on exactly one Python matrix cell so Codecov uploads do not overwrite each other.
- Set `timeout-minutes` per job and `concurrency.cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}` on CI (`false` on releases).
- Prefer `pytest-databases` containers for portable integration tests across `ubuntu-latest` and self-hosted runners.
- Add an `all-checks-complete` sentinel job (`if: always()`, checking `contains(needs.*.result, 'failure')`) as a single branch-protection gate.

## Placeholder Asset Directory

Every CI job that runs `uv sync` (including lint, `mypy`, and `pyright`) fails Hatchling's `force-include` check if `bundle_dir` is missing:

```yaml
- run: mkdir -p app/domain/web/public
- run: uv sync --all-extras --dev
```

Combine this with an editable-safe `AssetBuildHook` (see [wheel-assets.md](wheel-assets.md)).

## Release Pipeline Shape

Trigger on `v*` tags, validate strict semver (`^v[0-9]+\.[0-9]+\.[0-9]+$`), gate on lint/tests/docs, build **one** wheel in `build-wheel` and pass it as an artifact to matrix onefile jobs, then wrap into distroless container images and publish via `gh release create`:

```yaml
concurrency:
  group: release-${{ github.ref }}
  cancel-in-progress: false
```

Always set `if-no-files-found: error` on `actions/upload-artifact@v7` in release jobs.

## Multi-Platform Matrix and Publish

GitHub retired `macos-13`; use `macos-15-intel` for `x86_64-apple-darwin` and `macos-15` for `aarch64-apple-darwin`:

```yaml
build-binary:
  needs: build-wheel
  strategy:
    fail-fast: false
    matrix:
      include:
        - { target: x86_64-unknown-linux-gnu, runner: ubuntu-latest }
        - { target: aarch64-unknown-linux-gnu, runner: ubuntu-24.04-arm }
        - { target: x86_64-apple-darwin, runner: macos-15-intel }
        - { target: aarch64-apple-darwin, runner: macos-15 }
  runs-on: ${{ matrix.runner }}
  steps:
    - uses: actions/checkout@v7
    - uses: astral-sh/setup-uv@v10.3.3
    - run: uv python install 3.13
    - uses: dtolnay/rust-toolchain@stable
      with:
        targets: ${{ matrix.target }}
    - uses: actions/download-artifact@v8
      with:
        name: wheel
        path: dist/
    - run: mkdir -p app/domain/web/public
    - run: uv sync --all-extras --dev
    - env:
        PYAPP_DISTRIBUTION_EMBED: "1"
        PYAPP_FULL_ISOLATION: "1"
        PYAPP_UV_ENABLED: "1"
      run: |
        export PYAPP_PROJECT_PATH="$(realpath dist/*.whl)"
        uvx hatch build --target binary
    - run: |
        mv dist/binary/app-* dist/binary/app-${{ matrix.target }}
        chmod +x dist/binary/app-${{ matrix.target }}
    - uses: actions/upload-artifact@v7
      with:
        name: binary-${{ matrix.target }}
        path: dist/binary/app-${{ matrix.target }}
        if-no-files-found: error
```

In the `publish` job, pass `with: fetch-depth: 0` to `actions/checkout@v7` when generating `CHANGELOG.md` from `git log <prev-tag>..<tag>`, and upload flattened artifacts with `gh release create "$TAG" --notes-file CHANGELOG.md dist/*`.

## Common Pitfalls

- **Missing `$(uv tool dir --bin)` / `$HOME/.cargo/bin` on `$GITHUB_PATH`**: `cargo-zigbuild` is not found and Linux builds link host glibc. Export both paths and fail hard if missing (see [pyapp.md](pyapp.md)).
- **Runner disk exhaustion before Docker builds**: delete `dist/.scratch`, `dist/python-dist*.tar.gz`, and host runtime extraction dirs immediately after linking or smoke testing.
- **Rebuilding wheels per matrix cell**: breaks artifact parity; build once in `build-wheel` and download via `actions/download-artifact@v8`.
- **Missing `fetch-depth: 0`**: `git describe --tags` / `git log` fails in changelog generation.
