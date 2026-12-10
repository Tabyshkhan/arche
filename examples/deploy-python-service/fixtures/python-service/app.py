"""Minimal sample Python service used by the deploy-python-service example."""

from __future__ import annotations


def health_check() -> dict[str, str]:
    """Return service health metadata."""
    return {"service": "python-service", "status": "ok"}
