"""Repository exports for Shramii VoiceOps (lazy-loaded to avoid optional driver issues)."""

from __future__ import annotations

from typing import Any

__all__ = [
    "review_repo",
    "scheduling_repo",
    "visit_repo",
    "mongo_repo",
]


def __getattr__(name: str) -> Any:
    if name in {"visit_repo", "scheduling_repo", "review_repo", "mongo_repo"}:
        module = __import__(f"app.repositories.{name}", fromlist=[name])
        return module
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
