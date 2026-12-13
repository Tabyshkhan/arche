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
        "x-api-key",
        "x_api_key",
        "auth_token",
        "bearer_token",
        "session_token",
        "secret_key",
        "gemini_api_key",
        "openai_api_key",
        "anthropic_api_key",
        "credentials",
    }
)

_INLINE_SENSITIVE_KEYS = (
    "api_key|apikey|secret|password|passwd|access_token|refresh_token|"
    "private_key|client_secret|auth_token|gemini_api_key|openai_api_key|"
    "anthropic_api_key"
)

_INLINE_PLACEHOLDERS = (
    r"(?:Bearer[ \t]+)?\[REDACTED\]|<redacted>|<unknown>|"
    r"true|false|null|none|undefined"
)

_INLINE_DIAGNOSTIC_WORDS = (
    r"missing|invalid|required|expected|unknown|unavailable|undefined|redacted|omitted|empty"
)

_SECRET_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    # PEM private key blocks and truncated/single-line headers
    (
        re.compile(
            r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----[\s\S]*?"
            r"-----END (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"
        ),
        "[REDACTED]",
    ),
    (re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"), "[REDACTED]"),
    # URL userinfo credentials (scheme://user:pass@ -> scheme://[REDACTED]:[REDACTED]@)
    (
        re.compile(
            r"(?<![a-zA-Z0-9+.-])([a-zA-Z][a-zA-Z0-9+.-]{0,31}://)"
            r"(?!\[REDACTED\]:\[REDACTED\]@)"
            r"([^\s/@:]+):([^\s/@]+)@"
        ),
        r"\1[REDACTED]:[REDACTED]@",
    ),
    # Specific provider/service token formats
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "[REDACTED]"),
    (re.compile(r"sk-ant-[0-9A-Za-z\-_]{16,}"), "[REDACTED]"),
    (re.compile(r"sk-(?:proj-|live-|test-)?[0-9A-Za-z\-_]{16,}"), "[REDACTED]"),
    (re.compile(r"(?:ghp|gho|ghu|ghs|ghr)_[0-9A-Za-z]{20,}"), "[REDACTED]"),
    (re.compile(r"github_pat_[0-9A-Za-z_]{20,}"), "[REDACTED]"),
    (re.compile(r"ya29\.[0-9A-Za-z\-_.]{16,}"), "[REDACTED]"),
    (re.compile(r"npm_[0-9A-Za-z]{20,}"), "[REDACTED]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED]"),
    (re.compile(r"xox[baprs]-[0-9A-Za-z\-]{10,}"), "[REDACTED]"),
    (re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED]"),
    # Inline KEY=secret / KEY: secret assignments (run AFTER specific token patterns)
    (
        re.compile(
            rf"""(["']?)\b((?i:{_INLINE_SENSITIVE_KEYS}))\b\1([ \t]*[:=][ \t]*)(["'])"""
            rf"""(?!(?:[ \t]*(?i:{_INLINE_PLACEHOLDERS})[ \t]*)\4)"""
            rf"""(?=[ \t]*\S)(?:\\[^\r\n]|(?!\4)[^\\\r\n]){{6,}}+\4"""
        ),
        r"\1\2\1\3\4[REDACTED]\4",
    ),
    (
        re.compile(
            rf"""\b((?i:{_INLINE_SENSITIVE_KEYS}))([ \t]*=[ \t]*)"""
            rf"""(?!(?:(?i:{_INLINE_PLACEHOLDERS}|{_INLINE_DIAGNOSTIC_WORDS}))(?:$|[\s,;'"`)\]}}]))"""
            rf"""(?!(?i:Bearer)[ \t]+\[REDACTED\])"""
            rf"""([^\s,;'"`)\]}}]{{6,}})"""
        ),
        r"\1\2[REDACTED]",
    ),
    (
        re.compile(
            rf"""\b((?i:{_INLINE_SENSITIVE_KEYS}))([ \t]*:[ \t]*)"""
            rf"""(?!(?:(?i:{_INLINE_PLACEHOLDERS}|{_INLINE_DIAGNOSTIC_WORDS}))(?:$|[\s,;'"`)\]}}]))"""
            rf"""(?!(?i:Bearer)[ \t]+\[REDACTED\])"""
            rf"""(?=[^\s,;'"`)\]}}]*(?:[0-9_\-+/=.!@#$%^&*~]|[^\s,;'"`)\]}}][A-Z]))"""
            rf"""([^\s,;'"`)\]}}]{{6,}})"""
        ),
        r"\1\2[REDACTED]",
    ),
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
