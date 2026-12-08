"""Small, dependency-free helpers shared across layers (routes, services, storage)."""

from .clock import utc_now

__all__ = ["utc_now"]
