"""Structured JSON-safe logging with automatic secret redaction."""

from __future__ import annotations

import logging
import sys

from app.core.security import redact_secrets


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        raw = super().format(record)
        return redact_secrets(raw)


def configure_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        RedactingFormatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s")
    )
    root = logging.getLogger()
    root.setLevel(level)
    if not root.handlers:
        root.addHandler(handler)
    else:
        root.handlers = [handler]


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
