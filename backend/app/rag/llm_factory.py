"""LangChain ChatGoogleGenerativeAI factory with controllable fault injection for LangSmith tests."""

from __future__ import annotations

import os
from typing import Any, Literal

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import redact_secrets

logger = get_logger(__name__)

FAULT_ENV_VAR = "SHRAMII_INJECT_LLM_FAULT"


def _is_env_fault_enabled() -> bool:
    return os.getenv(FAULT_ENV_VAR, "").strip().lower() in {"1", "true", "yes", "on"}


def resolve_llm_mode(llm_mode: str | None = None) -> Literal["gemini", "mock"]:
    """Resolve effective LLM mode ('gemini' or 'mock') respecting explicit override or settings."""
    settings = get_settings()
    if llm_mode is None:
        return settings.effective_llm_mode
    normalized = llm_mode.strip().lower()
    if normalized == "mock":
        return "mock"
    if normalized == "gemini":
        return "gemini"
    raise ValueError(f"Unsupported llm_mode {llm_mode!r}; expected 'gemini' or 'mock'")


def _build_fault_runnable(message: str | None = None) -> Any:
    """Return a real LangChain Runnable that intentionally fails for LangSmith failed-trace verification."""
    from langchain_core.runnables import RunnableLambda

    err_msg = message or (
        "Intentional fault injection: simulated Gemini structured-output failure "
        "(malformed schema / upstream error) for LangSmith failed-trace verification."
    )

    def _raise_fault(_payload: Any) -> Any:
        raise RuntimeError(err_msg)

    return RunnableLambda(_raise_fault).with_config(
        {
            "run_name": "gemini_fault_injected_call",
            "tags": ["fault-injection", "test-lab", "shramii-voiceops"],
        }
    )


def get_llm(
    llm_mode: str | None = None,
    inject_fault: bool = False,
    fault_message: str | None = None,
    temperature: float = 0.0,
) -> Any:
    """Return a configured LangChain ChatGoogleGenerativeAI model, fault Runnable, or None (mock mode).

    Args:
        llm_mode: Optional explicit override ('gemini' or 'mock'). Defaults to settings.effective_llm_mode.
        inject_fault: When True (or SHRAMII_INJECT_LLM_FAULT=true), returns a LangChain Runnable
            that intentionally raises a controlled error so LangSmith captures a genuine failed trace.
        fault_message: Optional custom message for fault-injection testing.
        temperature: Sampling temperature (default 0.0 for deterministic extraction).
    """
    if inject_fault or _is_env_fault_enabled():
        logger.warning("Fault injection active in llm_factory.get_llm (for Test Lab / LangSmith verification)")
        return _build_fault_runnable(fault_message)

    settings = get_settings()
    resolved = resolve_llm_mode(llm_mode)
    if resolved == "mock":
        return None

    api_key = settings.gemini_api_key.strip()
    if not api_key:
        raise RuntimeError(
            "LLM_MODE=gemini requested, but GEMINI_API_KEY is not configured in environment/.env."
        )

    try:
        from langchain_google_genai import ChatGoogleGenerativeAI
    except ImportError as exc:
        raise RuntimeError(
            "langchain-google-genai package is required for gemini mode and is not installed."
        ) from exc

    model_kwargs: dict[str, Any] = {
        "model": settings.gemini_model,
        "google_api_key": api_key,
        "timeout": settings.llm_timeout_seconds,
        "max_retries": settings.llm_max_retries,
    }
    # Gemini 3.5+ models use fixed sampling defaults and emit warnings if temperature is supplied.
    if not settings.gemini_model.startswith(("gemini-3.5", "gemini-3.")):
        model_kwargs["temperature"] = temperature
    return ChatGoogleGenerativeAI(**model_kwargs)


def get_llm_status() -> dict[str, Any]:
    """Return safe LLM configuration metadata without ever exposing API keys."""
    settings = get_settings()
    return {
        "configured_mode": settings.llm_mode,
        "effective_mode": settings.effective_llm_mode,
        "model": settings.gemini_model if settings.effective_llm_mode == "gemini" else "deterministic-mock-v1",
        "gemini_model": settings.gemini_model,
        "api_key_present": bool(settings.gemini_api_key.strip()),
        "timeout_seconds": settings.llm_timeout_seconds,
        "max_retries": settings.llm_max_retries,
        "fault_injection_env": _is_env_fault_enabled(),
    }


def safe_error_text(exc: Exception) -> str:
    """Redact any secret-like strings from exception text before logging or returning."""
    return redact_secrets(str(exc))
