"""Folder path normalization shared by storage and services."""

from __future__ import annotations


def normalize_folder_path(path: str | None) -> str:
    """Single source of truth for folder path normalization."""
    parts = [part.strip() for part in (path or "").split("/") if part.strip()]
    return "/".join(parts)[:500] or "inbox"
