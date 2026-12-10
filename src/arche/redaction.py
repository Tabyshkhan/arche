"""Best-effort secret redaction and truncation detection helpers."""

from __future__ import annotations

import re
from typing import Any

TRUNCATION_MARKER = "...[TRUNCATED: original length "

SENSITIVE_KEY_NAMES: frozenset[str] = frozenset(
    {
        "api_key",
        "apikey",
        "secret",
        "password",
        "passwd",
        "authorization",
        "access_token",
        "refresh_token",
        "private_key",
        "client_secret",
        "token",
    }
)

_SECRET_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "[REDACTED]"),
    (re.compile(r"sk-ant-[0-9A-Za-z\-_]{16,}"), "[REDACTED]"),
    (re.compile(r"sk-(?:proj-|live-|test-)?[0-9A-Za-z\-_]{16,}"), "[REDACTED]"),
    (re.compile(r"(?:ghp|gho|ghu|ghs|ghr)_[0-9A-Za-z]{20,}"), "[REDACTED]"),
    (re.compile(r"github_pat_[0-9A-Za-z_]{20,}"), "[REDACTED]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED]"),
    (re.compile(r"xox[baprs]-[0-9A-Za-z\-]{10,}"), "[REDACTED]"),
    (re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED]"),
)


def has_truncation_marker(text: str) -> bool:
    """Return True if Gemini CLI's telemetry truncation marker is present."""
    return TRUNCATION_MARKER in text


def redact_secrets(text: str) -> tuple[str, bool]:
    """Scan text for known secret/token patterns and redact matches.

    Returns (redacted_text, was_redacted). Best-effort only.
    """
    redacted = text
    was_redacted = False
    for pattern, replacement in _SECRET_REPLACEMENTS:
        updated, count = pattern.subn(replacement, redacted)
        if count > 0:
            redacted = updated
            was_redacted = True
    return redacted, was_redacted


def redact_value(value: Any, *, key_name: str | None = None) -> tuple[Any, bool]:
    """Recursively redact secrets in dicts, lists, and strings.

    Sensitive dict key names replace non-empty scalar string values with "[REDACTED]".
    Returns (redacted_value, was_redacted).
    """
    if isinstance(value, str):
        if key_name is not None and key_name.lower() in SENSITIVE_KEY_NAMES and value != "":
            return "[REDACTED]", True
        return redact_secrets(value)

    if isinstance(value, dict):
        result: dict[Any, Any] = {}
        any_redacted = False
        for k, v in value.items():
            child_key = k if isinstance(k, str) else str(k)
            redacted_v, item_redacted = redact_value(v, key_name=child_key)
            result[k] = redacted_v
            if item_redacted:
                any_redacted = True
        return result, any_redacted

    if isinstance(value, list):
        items: list[Any] = []
        any_redacted = False
        for item in value:
            redacted_item, item_redacted = redact_value(item, key_name=None)
            items.append(redacted_item)
            if item_redacted:
                any_redacted = True
        return items, any_redacted

    if isinstance(value, tuple):
        items_t: list[Any] = []
        any_redacted = False
        for item in value:
            redacted_item, item_redacted = redact_value(item, key_name=None)
            items_t.append(redacted_item)
            if item_redacted:
                any_redacted = True
        return tuple(items_t), any_redacted

    return value, False


__all__ = [
    "SENSITIVE_KEY_NAMES",
    "TRUNCATION_MARKER",
    "has_truncation_marker",
    "redact_secrets",
    "redact_value",
]
