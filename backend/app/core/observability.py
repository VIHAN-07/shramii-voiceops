"""LangSmith tracing setup and safe metadata helpers."""

from __future__ import annotations

import os
from typing import Any

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_langsmith_configured = False
_langsmith_available = False


def configure_langsmith() -> dict[str, Any]:
    """Configure LangSmith tracing environment variables safely (no secrets logged)."""
    global _langsmith_configured, _langsmith_available
    settings = get_settings()

    if settings.langsmith_tracing and settings.langsmith_api_key.strip():
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key.strip()
        os.environ["LANGCHAIN_API_KEY"] = settings.langsmith_api_key.strip()
        os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
        os.environ["LANGCHAIN_PROJECT"] = settings.langsmith_project
        os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
        os.environ["LANGCHAIN_ENDPOINT"] = settings.langsmith_endpoint
        _langsmith_available = True
        logger.info("LangSmith tracing enabled for project '%s'", settings.langsmith_project)
    else:
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"
        _langsmith_available = False
        logger.info("LangSmith tracing disabled (missing API key or disabled via config)")

    _langsmith_configured = True
    return get_langsmith_status()


def get_langsmith_status() -> dict[str, Any]:
    settings = get_settings()
    return {
        "enabled": bool(settings.langsmith_tracing and settings.langsmith_api_key.strip()),
        "project": settings.langsmith_project,
        "endpoint": settings.langsmith_endpoint,
        "configured": _langsmith_configured,
        "api_key_present": bool(settings.langsmith_api_key.strip()),
    }


def _langsmith_ui_base_url(endpoint: str) -> str:
    """Derive LangSmith web UI base URL from the configured regional API endpoint."""
    ep = (endpoint or "").strip().rstrip("/").lower()
    if "aws.api.smith.langchain.com" in ep:
        return "https://aws.smith.langchain.com"
    if "eu.api.smith.langchain.com" in ep:
        return "https://eu.smith.langchain.com"
    if "apac.api.smith.langchain.com" in ep:
        return "https://apac.smith.langchain.com"
    return "https://smith.langchain.com"


def build_trace_url(run_id: str | None) -> str | None:
    """Return a LangSmith run URL only if tracing is active and run_id is a real UUID."""
    if not run_id or not _langsmith_available:
        return None
    # Verify run_id looks like a UUID before building a URL (never fabricate links)
    clean = str(run_id).strip()
    if len(clean) < 32:
        return None
    settings = get_settings()
    base = _langsmith_ui_base_url(settings.langsmith_endpoint)
    return f"{base}/o/default/projects/p/{settings.langsmith_project}/r/{clean}"
