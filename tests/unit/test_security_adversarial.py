"""Security, privacy, redaction, and adversarial input tests for arche.redaction."""

from __future__ import annotations

import json
import time

import pytest

import arche.redaction as redaction_mod
from arche.redaction import (
    SENSITIVE_KEY_NAMES,
    TRUNCATION_MARKER,
    has_truncation_marker,
    redact_secrets,
    redact_value,
)


def _assert_idempotent(raw: str) -> tuple[str, bool]:
    first, changed_first = redact_secrets(raw)
    second, changed_second = redact_secrets(first)
    assert changed_second is False, f"Second pass mutated output: {first!r} -> {second!r}"
    assert second == first
    return first, changed_first


def test_frozen_exports_and_sensitive_key_names() -> None:
    assert set(redaction_mod.__all__) == {
        "SENSITIVE_KEY_NAMES",
        "TRUNCATION_MARKER",
        "has_truncation_marker",
        "redact_secrets",
        "redact_value",
    }
    expected_keys = {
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
    assert expected_keys.issubset(SENSITIVE_KEY_NAMES)
    assert isinstance(SENSITIVE_KEY_NAMES, frozenset)
    assert TRUNCATION_MARKER == "...[TRUNCATED: original length "


@pytest.mark.parametrize(
    "pem_text",
    [
        (
            "-----BEGIN PRIVATE KEY-----\n"
            "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7\n"
            "-----END PRIVATE KEY-----"
        ),
        (
            "-----BEGIN RSA PRIVATE KEY-----\n"
            "MIIEowIBAAKCAQEA1234567890abcdef\n"
            "-----END RSA PRIVATE KEY-----"
        ),
        (
            "-----BEGIN EC PRIVATE KEY-----\n"
            "MHcCAQEEIPsecretkeymaterial\n"
            "-----END EC PRIVATE KEY-----"
        ),
        (
            "-----BEGIN OPENSSH PRIVATE KEY-----\n"
            "b3BlbnNzaC1rZXktdjEAAAAABG5vbmU=\n"
            "-----END OPENSSH PRIVATE KEY-----"
        ),
        (
            "-----BEGIN ENCRYPTED PRIVATE KEY-----\n"
            "MIIFHDBOBgkqhkiG9w0BBQ0wQTApBgkqhkiG9w0BBQwwHAQI\n"
            "-----END ENCRYPTED PRIVATE KEY-----"
        ),
        '{"private_key": "-----BEGIN RSA PRIVATE KEY-----\\nMIIEowIBAAK\\n-----END RSA PRIVATE KEY-----"}',
    ],
)
def test_pem_private_key_blocks_redacted_and_idempotent(pem_text: str) -> None:
    redacted, changed = _assert_idempotent(f"prefix {pem_text} suffix")
    assert changed is True
    assert "BEGIN" not in redacted
    assert "END" not in redacted
    assert "[REDACTED]" in redacted


@pytest.mark.parametrize(
    "header_only",
    [
        "truncated: -----BEGIN PRIVATE KEY-----",
        "truncated: -----BEGIN RSA PRIVATE KEY-----",
        "truncated: -----BEGIN EC PRIVATE KEY-----",
        "truncated: -----BEGIN OPENSSH PRIVATE KEY-----",
        "truncated: -----BEGIN PKCS8 PRIVATE KEY-----",
    ],
)
def test_pem_truncated_headers_redacted_and_idempotent(header_only: str) -> None:
    redacted, changed = _assert_idempotent(header_only)
    assert changed is True
    assert "BEGIN" not in redacted
    assert redacted == "truncated: [REDACTED]"


def test_pem_multiple_blocks_do_not_bleed_intermediate_text() -> None:
    text = (
        "-----BEGIN RSA PRIVATE KEY-----\nAAA\n-----END RSA PRIVATE KEY-----\n"
        "keep_this_diagnostic_line\n"
        "-----BEGIN EC PRIVATE KEY-----\nBBB\n-----END EC PRIVATE KEY-----"
    )
    redacted, changed = _assert_idempotent(text)
    assert changed is True
    assert "keep_this_diagnostic_line" in redacted
    assert "AAA" not in redacted
    assert "BBB" not in redacted


@pytest.mark.parametrize(
    ("raw_url", "expected_url"),
    [
        (
            "https://alice:s3cr3tpass@example.com/api/v1",
            "https://[REDACTED]:[REDACTED]@example.com/api/v1",
        ),
        (
            "http://admin:s3cr3t%40pass@internal.local:8080",
            "http://[REDACTED]:[REDACTED]@internal.local:8080",
        ),
        (
            "postgres://dbuser:hunter2!@db.internal:5432/prod?sslmode=require",
            "postgres://[REDACTED]:[REDACTED]@db.internal:5432/prod?sslmode=require",
        ),
        (
            "postgresql+asyncpg://svc:mySecret99@10.0.0.5:5432/app",
            "postgresql+asyncpg://[REDACTED]:[REDACTED]@10.0.0.5:5432/app",
        ),
        (
            "redis://default:r3d1s_t0k3n@cache.local:6379/0",
            "redis://[REDACTED]:[REDACTED]@cache.local:6379/0",
        ),
    ],
)
def test_url_userinfo_redaction_and_idempotency(raw_url: str, expected_url: str) -> None:
    # Note: unescaped '@' inside password ('p@ssw0rd') is not valid RFC 3986 userinfo;
    # standard user:pass@ must be redacted and stay strictly idempotent.
    redacted, changed = _assert_idempotent(raw_url)
    assert redacted == expected_url
    if "[REDACTED]" in expected_url:
        assert changed is True
    else:
        assert changed is False


@pytest.mark.parametrize(
    "safe_url",
    [
        "https://[REDACTED]:[REDACTED]@example.com/path",
        "postgres://[REDACTED]:[REDACTED]@db.internal:5432/prod",
        "https://example.com:8080/users/@alice",
        "https://example.com/@bob",
        "https://alice@example.com/profile",
        "mailto:alice@example.com",
    ],
)
def test_url_userinfo_does_not_rematch_redacted_or_non_userinfo(safe_url: str) -> None:
    out, changed = _assert_idempotent(safe_url)
    assert changed is False
    assert out == safe_url


@pytest.mark.parametrize(
    "token",
    [
        "ya29.a0AfB_byC1234567890abcdef_GHIJK",
        "ya29.AbCdEf1234567890-._xyz",
        "npm_1234567890abcdefghij123456",
        "npm_AbCdEfGhIjKlMnOpQrStUvWxYz",
        "AIzaSyD1234567890abcdefghijklmno",
        "sk-ant-api03-1234567890abcdef",
        "sk-proj-1234567890abcdef1234",
        "ghp_1234567890abcdefghij1234",
        "ghs_1234567890abcdefghij1234",
        "github_pat_1234567890_abcdefghij1234",
        "AKIAIOSFODNN7EXAMPLE",
        "xoxb-1234567890-abcdef",
        "xoxp-1234567890-abcdef",
    ],
)
def test_specific_provider_tokens_and_token_key_preservation(token: str) -> None:
    # Keep "token" excluded from generic inline keys so token=<specific> -> token=[REDACTED]
    out, changed = _assert_idempotent(f"token={token}")
    assert changed is True
    assert out == "token=[REDACTED]"

    # Generic unpatterned token= must NOT be redacted by inline rule
    plain_out, plain_changed = _assert_idempotent("token=ordinary_word_token")
    assert plain_changed is False
    assert plain_out == "token=ordinary_word_token"


@pytest.mark.parametrize(
    "key",
    [
        "api_key",
        "apikey",
        "secret",
        "password",
        "passwd",
        "access_token",
        "refresh_token",
        "private_key",
        "client_secret",
        "auth_token",
        "gemini_api_key",
        "openai_api_key",
        "anthropic_api_key",
    ],
)
def test_inline_key_assignments_across_formats_and_idempotency(key: str) -> None:
    secret_val = "my-S3cr3t_val123"
    variants = [
        (f"{key}={secret_val}", f"{key}=[REDACTED]"),
        (f"{key.upper()} = {secret_val}", f"{key.upper()} = [REDACTED]"),
        (f'{key}="{secret_val}"', f'{key}="[REDACTED]"'),
        (f"{key}='{secret_val}'", f"{key}='[REDACTED]'"),
        (f'"{key}": "{secret_val}"', f'"{key}": "[REDACTED]"'),
        (f"'{key}': '{secret_val}'", f"'{key}': '[REDACTED]'"),
        (f"{key}: {secret_val}", f"{key}: [REDACTED]"),
        (f'{key}: "{secret_val}"', f'{key}: "[REDACTED]"'),
    ]
    for raw, expected in variants:
        out, changed = _assert_idempotent(raw)
        assert changed is True, f"Expected redaction for {raw!r}"
        assert out == expected


def test_inline_json_and_repr_mixed_cases() -> None:
    raw_json = json.dumps(
        {
            "api_key": "my-secret-value",
            "short": "abc",
            "password": "[REDACTED]",
            "client_secret": "cs_live_123456",
            "ok_flag": "true",
        }
    )
    out_json, changed = _assert_idempotent(raw_json)
    assert changed is True
    parsed = json.loads(out_json)
    assert parsed == {
        "api_key": "[REDACTED]",
        "short": "abc",
        "password": "[REDACTED]",
        "client_secret": "[REDACTED]",
        "ok_flag": "true",
    }

    # Python repr with single quotes and escaped quotes
    raw_repr = "{'api_key': 'my-secret', 'other': 'safe', 'passwd': '[REDACTED]'}"
    out_repr, changed_repr = _assert_idempotent(raw_repr)
    assert changed_repr is True
    assert out_repr == "{'api_key': '[REDACTED]', 'other': 'safe', 'passwd': '[REDACTED]'}"

    # Escaped quote inside JSON string value
    escaped_json = '{"api_key": "my\\"secret-123", "ok": true}'
    out_esc, changed_esc = _assert_idempotent(escaped_json)
    assert changed_esc is True
    assert out_esc == '{"api_key": "[REDACTED]", "ok": true}'


def test_inline_specific_token_precedence_and_bearer_idempotency() -> None:
    out1, c1 = _assert_idempotent("api_key=AIzaSyD1234567890abcdefghijklmno")
    assert c1 is True
    assert out1 == "api_key=[REDACTED]"

    out2, c2 = _assert_idempotent('{"api_key": "sk-proj-1234567890abcdef1234"}')
    assert c2 is True
    assert out2 == '{"api_key": "[REDACTED]"}'

    out3, c3 = _assert_idempotent("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc.def==")
    assert c3 is True
    assert out3 == "Authorization: Bearer [REDACTED]"

    out4, c4 = _assert_idempotent('{"auth_token": "Bearer my-jwt-token-12345"}')
    assert c4 is True
    assert out4 == '{"auth_token": "Bearer [REDACTED]"}'

    out5, c5 = _assert_idempotent("auth_token: Bearer my-jwt-token-12345")
    assert c5 is True
    assert out5 == "auth_token: Bearer [REDACTED]"

    # Artifact FieldSpec compatibility ("Bearer safe")
    out6, c6 = _assert_idempotent("expected 'Bearer safe', got '[REDACTED]'")
    assert c6 is True
    assert out6 == "expected 'Bearer [REDACTED]', got '[REDACTED]'"


@pytest.mark.parametrize(
    "placeholder_text",
    [
        'api_key="[REDACTED]"',
        "api_key='[REDACTED]'",
        '"api_key": "[REDACTED]"',
        "'api_key': '[REDACTED]'",
        "api_key=[REDACTED]",
        "api_key: [REDACTED]",
        'auth_token="Bearer [REDACTED]"',
        "auth_token: Bearer [REDACTED]",
        "api_key=<redacted>",
        'api_key="<redacted>"',
        "api_key=<unknown>",
        "api_key='<unknown>'",
        "api_key=true",
        "api_key=false",
        "api_key=null",
        "api_key=none",
        'api_key="true"',
        'api_key="false"',
        'api_key="null"',
        'api_key="none"',
        "api_key: true",
        "api_key: false",
        "api_key: null",
        "api_key: none",
        'api_key=""',
        'api_key="   "',
        "api_key=12345",
        'api_key="12345"',
    ],
)
def test_inline_placeholders_and_short_values_not_redacted(placeholder_text: str) -> None:
    out, changed = _assert_idempotent(placeholder_text)
    assert changed is False
    assert out == placeholder_text


@pytest.mark.parametrize(
    "prose_text",
    [
        "api_key: missing required field",
        "password: invalid format",
        "secret: expected string",
        "api_key: Missing required field",
        "Password: Invalid format",
        "Secret: Expected string",
        "Validation failed: api_key: missing",
        "Validation failed: password: invalid",
        "Schema error: secret: required",
        '{"error": "api_key: missing required field"}',
        "api_key:\nother_key: public_value_123",
        "non_secret=my_public_label_123",
        "secret_name: my-secret-resource-name",
    ],
)
def test_diagnostic_prose_and_non_secret_keys_not_corrupted(prose_text: str) -> None:
    out, changed = _assert_idempotent(prose_text)
    assert changed is False
    assert out == prose_text


def test_redact_value_expanded_sensitive_keys_and_empty_preservation() -> None:
    payload = {
        "X-API-Key": "custom-header-secret",
        "x_api_key": "snake-header-secret",
        "AUTH_TOKEN": "tok-value",
        "bearer_token": "bt-value",
        "session_token": "sess-value",
        "secret_key": "sk-custom",
        "gemini_api_key": "gem-plain",
        "openai_api_key": "oai-plain",
        "anthropic_api_key": "ant-plain",
        "credentials": "user:pass",
        "empty_credentials": "",
        "token": "",
        "nested": (
            {"Credentials": {"password": "inner", "empty": ""}},
            ["ya29.a0AfB_byC1234567890abcdef", "npm_1234567890abcdefghij123456"],
        ),
        "count": 42,
        "flag": False,
        "missing": None,
    }
    redacted, changed = redact_value(payload)
    assert changed is True
    for k in (
        "X-API-Key",
        "x_api_key",
        "AUTH_TOKEN",
        "bearer_token",
        "session_token",
        "secret_key",
        "gemini_api_key",
        "openai_api_key",
        "anthropic_api_key",
        "credentials",
    ):
        assert redacted[k] == "[REDACTED]"

    assert redacted["empty_credentials"] == ""
    assert redacted["token"] == ""
    assert redacted["nested"][0]["Credentials"] == {"password": "[REDACTED]", "empty": ""}
    assert redacted["nested"][1] == ["[REDACTED]", "[REDACTED]"]
    assert redacted["count"] == 42
    assert redacted["flag"] is False
    assert redacted["missing"] is None

    clean_obj, clean_changed = redact_value({"credentials": "", "note": "ok", "n": 1})
    assert clean_changed is False
    assert clean_obj == {"credentials": "", "note": "ok", "n": 1}


def test_adversarial_inputs_redos_resistance_and_unicode() -> None:
    # Adversarial long unclosed quotes/colons should complete in milliseconds (no catastrophic backtracking)
    adversarial = ('"api_key": "' + ("a" * 20000)) + "\n" + ("password: " * 2000)
    t0 = time.monotonic()
    out, changed = _assert_idempotent(adversarial)
    elapsed = time.monotonic() - t0
    assert elapsed < 1.0
    assert changed is False
    assert out == adversarial

    # Combined multi-vector payload
    combined = (
        "url=https://admin:topSecret9@svc.internal/run\n"
        "npm=npm_1234567890abcdefghij123456\n"
        "oauth=ya29.a0AfB_byC1234567890abcdef\n"
        '{"gemini_api_key": "plain-gem-key-123"}\n'
        "api_key: missing required field\n"
        "-----BEGIN PRIVATE KEY-----\nMIIE...\n-----END PRIVATE KEY-----\n"
        "note...[TRUNCATED: original length 50000]"
    )
    redacted, changed_combined = _assert_idempotent(combined)
    assert changed_combined is True
    for secret in (
        "admin",
        "topSecret9",
        "npm_1234567890abcdefghij123456",
        "ya29.a0AfB_byC1234567890abcdef",
        "plain-gem-key-123",
        "MIIE...",
    ):
        assert secret not in redacted
    assert "api_key: missing required field" in redacted
    assert has_truncation_marker(redacted) is True

    # NUL bytes and unicode surrounding secrets
    nul_and_unicode = "err\x00api_key=my_s3cr3t_key\u200b next"
    out_nu, changed_nu = _assert_idempotent(nul_and_unicode)
    assert changed_nu is True
    assert "my_s3cr3t_key" not in out_nu
    assert "[REDACTED]" in out_nu
