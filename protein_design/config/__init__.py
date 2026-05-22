from __future__ import annotations
"""Configuration templates and settings."""

from pathlib import Path

TEMPLATE_DIR = Path(__file__).parent / "templates"


def list_templates() -> list[str]:
    """List available design templates."""
    if not TEMPLATE_DIR.exists():
        return []
    return sorted(p.stem for p in TEMPLATE_DIR.glob("*.yaml"))
