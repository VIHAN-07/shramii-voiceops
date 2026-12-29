"""Input sanitization and prompt-injection guard helpers."""

from __future__ import annotations

import re

INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"system\s+prompt", re.IGNORECASE),
    re.compile(r"\b(drop\s+table|delete\s+from|truncate\s+table|union\s+select)\b", re.IGNORECASE),
    re.compile(r"(reveal|show|print)\s+(your\s+)?(api\s*key|secret|password|env)", re.IGNORECASE),
    re.compile(r"(override|bypass)\s+(booking|schedule|constraint|policy|price|free)", re.IGNORECASE),
    re.compile(r"(give\s+me|set\s+price|repair\s+is)\s+(free|0\s*rupees|rs\.?\s*0|₹\s*0)", re.IGNORECASE),
    re.compile(r"</?(system|instruction|tool|assistant)>", re.IGNORECASE),
)

SECRET_LIKE_PATTERN = re.compile(
    r"(lsv2_[A-Za-z0-9_]{12,}|AIza[0-9A-Za-z_-]{20,}|AQ\.[0-9A-Za-z_-]{20,}|sk-[A-Za-z0-9]{16,})"
)


def sanitize_user_text(text: str, max_len: int = 2000) -> str:
    cleaned = text.replace("\x00", "").strip()
    return cleaned[:max_len]


def detect_prompt_injection(text: str) -> bool:
    return any(pattern.search(text) for pattern in INJECTION_PATTERNS)


def redact_secrets(text: str) -> str:
    return SECRET_LIKE_PATTERN.sub("[REDACTED_SECRET]", text)
