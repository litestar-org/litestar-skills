"""Entry-point locator for declarative Litestar ecosystem code-health rule packs."""

from __future__ import annotations

from pathlib import Path

__all__ = ("get_packs_dir",)


def get_packs_dir() -> Path:
    """Return the directory containing bundled ``packs/*.toml`` rule manifests."""
    return Path(__file__).resolve().parent.parent / "packs"
