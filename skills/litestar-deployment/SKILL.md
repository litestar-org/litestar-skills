---
name: litestar-deployment
description: "Package and deploy Litestar apps with uv_build, hatchling, PyApp, scie-jump, Docker, Cloud Run, GKE, Railway, or systemd. Use when building wheels or running apps in prod. Don't use for Vite config or Granian flag tuning."
license: MIT
user-invocable: false
disable-slash-command: true
---

# Litestar Packaging and Deployment

Build self-contained Litestar wheels or onefile binaries and deploy them across Docker, Cloud Run, GKE, Railway, and systemd.

## Rules

- Build compiled frontend assets inside the packaged Python module (`PathConfig.bundle_dir` / Vite `build.outDir`), never at repo-root `./dist/`, and run `uv build --wheel --clear` last so stale wheels never survive.
- Pick one wheel asset strategy: `uv_build` for pure-Python packages without hooks, Hatchling `force-include` for explicit `.gitignore`d asset folders, or Hatchling `ignore-vcs = true` for the whole package tree. Never mix `force-include` and `ignore-vcs = true`.
- Guard custom Hatchling `BuildHookInterface.initialize` hooks with `if version == "editable":` (warn to `sys.stderr`, create placeholder dir, return early) and `mkdir -p <bundle_dir>` before `uv sync` in CI lint/typecheck jobs so editable installs succeed before assets exist.
- Invoke PEP 723 bundler scripts via `uv run <script>.py`, not `uv run python <script>.py` (which ignores inline `/// script` dependencies).
- Treat `PYAPP_*` variables as compile-time inputs except runtime `PYAPP_INSTALL_DIR_<PROJECT_NAME>` and the runtime `PYAPP` marker. Use `PYAPP_DISTRIBUTION_PATH` for local tarballs and `PYAPP_DISTRIBUTION_SOURCE` for remote URLs.
- Build Linux PyApp binaries with `cargo zigbuild --release --target <arch>-unknown-linux-gnu.2.17` (`BZIP2_SYS_STATIC=1`, `LZMA_API_STATIC=1`), exporting `$(uv tool dir --bin)` and `$HOME/.cargo/bin` to `PATH`. Never fall back silently to host `cargo build --release` (binds host glibc).
- Default to `gcr.io/distroless/cc-debian13:nonroot` (UID `65532`) with writable `/tmp` (`65532:65532`, `chmod 1777`, `TMPDIR=/tmp`) so Granian temp logging configs work; use `python:slim` only when a shell is required.
- Set `UV_COMPILE_BYTECODE=1`, `UV_LINK_MODE=copy`, `DATABASE_POOL_DISABLED=true`, `SAQ_USE_SERVER_LIFESPAN=false`, and `SAQ_WEB_ENABLED=false` during image build steps so builds skip hardlinks and live connections.
- Run `tini` as PID 1 (`ENTRYPOINT ["tini", "--"]`), run Granian via `litestar run` on web containers (name `litestar-granian` for tuning), and set `terminationGracePeriodSeconds` above `--workers-kill-timeout + 5`s (`120s` for workers).
- Keep workers and migrators out of web containers: `litestar workers run` (`litestar-saq`), `litestar queues run` / `run-consumer` (`litestar-queues`), `litestar database upgrade --no-prompt` (`advanced-alchemy`), or `litestar db upgrade --no-prompt` (`sqlspec`).
- Expose unauthenticated `/health`, wire proxy headers explicitly (`LITESTAR_TRUSTED_PROXIES` with `litestar-vite` or `granian.utils.proxies.wrap_asgi_with_proxy_headers` on API-only apps), and match Cloud Run IAP audience format to the ingress path.
- Pre-extract containerized PyApp binaries with `HOME=/app` during build and invoke `/app/.app/runtime/bin/python -m ...` at runtime so `uv pip` shebangs stay valid under UID `65532`.
- Pin `ARG PYTHON_VERSION=3.13`, tag images by git SHA, clean `dist/.scratch` / tarballs before Docker steps, set `cancel-in-progress: false` on releases, and verify `manylinux_2_28`/`2_34` wheel tags before bundling.

## Minimal Packaging and Container Example

```toml
[build-system]
requires = ["uv_build>=0.13.0,<0.14.0"]
build-backend = "uv_build"

[tool.uv.build-backend]
module-root = "src/py"
module-name = "app"
source-exclude = ["**/tests/**"]
wheel-exclude = ["*.map", "fixtures/**"]
```

```dockerfile
ENTRYPOINT ["tini", "--"]
CMD ["litestar", "run", "--host", "0.0.0.0", "--port", "8000", "--workers-kill-timeout", "20"]
```

Sibling skills mentioned in prose: `litestar-granian` (ASGI flags and static offload), `litestar-vite` (asset config and TypeGen), `litestar-security` (`GoogleIAPConfig`), `litestar-queues` and `litestar-saq` (worker stacks), and `litestar` (settings and CLI).

## References

| File | Read when |
| --- | --- |
| [references/wheel-assets.md](references/wheel-assets.md) | Configuring `uv_build`, Hatchling `force-include` / `ignore-vcs`, `AssetBuildHook`, or multi-asset wheel builds |
| [references/pyapp.md](references/pyapp.md) | Building PyApp onefiles (`hatch-binary` or offline PBS + `cargo-zigbuild`), patching `src/app.rs`, or upgrading pins |
| [references/scie-bundler.md](references/scie-bundler.md) | Building Rust-free cross-platform executables with `a-scie/jump` (`lift.json` + SHA-256 verification) |
| [references/ci-release.md](references/ci-release.md) | Setting up GitHub Actions CI matrices, placeholder dirs, disk cleanup, or `v*` release pipelines |
| [references/litestar-app.md](references/litestar-app.md) | Wiring `LITESTAR_APP`, `/health`, reverse-proxy headers, Google Cloud IAP, or Vite/email build steps |
| [references/docker-distroless.md](references/docker-distroless.md) | Writing the 4-stage distroless Dockerfile or pre-extracted PyApp-in-distroless container |
| [references/docker-standard.md](references/docker-standard.md) | Building a `python:slim` multi-stage Dockerfile with BuildKit cache mounts |
| [references/docker-workers.md](references/docker-workers.md) | Deploying dedicated `litestar-saq` or `litestar-queues` worker and consumer containers |
| [references/docker-compose.md](references/docker-compose.md) | Running local or staging app, worker, migrator, Postgres, and Valkey stacks |
| [references/cloud-run.md](references/cloud-run.md) | Deploying Cloud Run Services, Jobs, Direct VPC Egress, `/work/tmp`, Cloud Tasks push workers, or IAP audiences |
| [references/kubernetes.md](references/kubernetes.md) | Configuring GKE/Kubernetes Deployments, Autopilot `Scale-Out`, ephemeral PVCs, HPAs, Ingress, or Workload Identity |
| [references/railway.md](references/railway.md) | Deploying web and non-sleeping worker services on Railway |
| [references/systemd.md](references/systemd.md) | Running Litestar and workers as hardened systemd units behind nginx |
