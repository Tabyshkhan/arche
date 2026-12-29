"""Unit tests for post-execution workspace artifact evaluator."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from arche.contracts import load_contract_bytes
from arche.contracts.models import Contract
from arche.evaluator import evaluate_artifacts, evaluate_contract
from arche.trace.models import (
    CategoriesCoverage,
    CategoryCoverageStatus,
    EvidenceCoverage,
    NormalizedEvent,
    NormalizedTrace,
    ParsingStatus,
    ProvenanceInfo,
    ProvenanceMeta,
    SnapshotEntry,
    SourceCaptureStatus,
    SourceCoverage,
    SourceRef,
    SourcesCoverage,
    TargetResolution,
    WorkspaceSnapshot,
)


def _contract(yaml_body: str) -> Contract:
    contract, _ = load_contract_bytes(yaml_body.encode("utf-8"))
    return contract


def _trace(
    events: list[NormalizedEvent] | None = None,
    *,
    ws_capture: SourceCaptureStatus = "captured",
    ws_parsing: ParsingStatus = "complete",
    artifact_cov: CategoryCoverageStatus = "complete",
) -> NormalizedTrace:
    return NormalizedTrace(
        run_id="run-art-1",
        session_id="sess-1",
        adapter="fixture",
        evidence_coverage=EvidenceCoverage(
            sources=SourcesCoverage(
                stream_json=SourceCoverage(file_capture="captured", parsing="complete"),
                otel_telemetry=SourceCoverage(file_capture="missing", parsing="failed"),
                workspace_fs=SourceCoverage(file_capture=ws_capture, parsing=ws_parsing),
            ),
            categories=CategoriesCoverage(
                activation="complete",
                tool_invocation="complete",
                tool_result="complete",
                token_usage="unavailable",
                approval_event="unavailable",
                artifact_event=artifact_cov,
            ),
        ),
        provenance=ProvenanceInfo(
            capability_digest="a" * 64,
            contract_digest="b" * 64,
        ),
        events=events or [],
    )


def _artifact_event(idx: int, path: str, operation: str) -> NormalizedEvent:
    return NormalizedEvent(
        event_id=f"evt-{idx + 1:04d}",
        event_type="artifact_event",
        sequence_index=idx,
        source_adapter="fixture",
        source_ref=SourceRef(
            source_type="workspace_fs",
            file="workspace",
            offset_or_line=None,
            raw_type="snapshot_diff",
        ),
        payload={"path": path, "operation": operation, "exists": operation not in {"deleted", "absent"}},
        evidence_status="observed",
        field_evidence={"path": "observed", "operation": "observed"},
        provenance_meta=ProvenanceMeta(confidence="direct", correlation_status="none"),
    )


def test_artifacts_json_yaml_toml_text_dot_paths_and_schema(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    (ws / "dist").mkdir(parents=True)

    manifest = {
        "service": "billing",
        "meta": {"version": "1.2.3", "retries": 2, "ratio": 0.5, "tags": ["a"]},
        "empty_str": "   ",
    }
    manifest_bytes = json.dumps(manifest).encode("utf-8")
    (ws / "dist" / "manifest.json").write_bytes(manifest_bytes)

    yaml_text = "active: yes\nnested:\n  env: staging\n"
    (ws / "config.yaml").write_text(yaml_text, encoding="utf-8")

    toml_text = '[package]\nname = "demo"\ncount = 3\n'
    (ws / "pyproject.toml").write_text(toml_text, encoding="utf-8")

    (ws / "notes.txt").write_text("deploy succeeded\nready", encoding="utf-8")

    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: art-formats, prompt: "go" }
expectations:
  artifacts:
    - path: dist/manifest.json
      must_exist: true
      format: json
      required_fields:
        service: { type: string, non_empty: true }
        meta.version: { type: string, pattern: "^\\\\d+\\\\.\\\\d+\\\\.\\\\d+$" }
        meta.retries: { type: integer, equals: 2 }
        meta.tags: { type: array, non_empty: true }
      optional_fields:
        empty_str: { type: string, non_empty: false }
        missing_opt: { type: string }
      json_schema:
        type: object
        required: [service, meta]
      contains: ["billing"]
    - path: config.yaml
      format: yaml
      required_fields:
        active: { type: string, equals: "yes" }
        nested.env: { type: string, enum: [staging, prod] }
    - path: pyproject.toml
      format: toml
      required_fields:
        package.name: { type: string, equals: "demo" }
        package.count: { type: integer, equals: 3 }
    - path: notes.txt
      format: text
      contains: ["deploy succeeded", "ready"]
    - path: forbidden.tmp
      must_exist: false
"""
    )

    snap = WorkspaceSnapshot(
        entries={
            "dist/manifest.json": SnapshotEntry(
                rel_path="dist/manifest.json",
                exists=True,
                sha256=hashlib.sha256(manifest_bytes).hexdigest(),
                size_bytes=len(manifest_bytes),
            ),
        }
    )
    trace = _trace(
        [
            _artifact_event(0, "dist/manifest.json", "created"),
            _artifact_event(1, "forbidden.tmp", "absent"),
        ]
    )

    report = evaluate_contract(contract, trace, snap, ws, timestamp_utc="2026-12-09T00:00:00Z")
    assert report.overall_status == "passed"
    assert len(report.artifacts) == 5
    assert report.artifacts[0].operation == "created"
    assert report.artifacts[0].sha256 == hashlib.sha256(manifest_bytes).hexdigest()
    assert report.artifacts[4].operation == "absent"
    assert report.artifacts[4].status == "passed"


def test_artifacts_bool_exclusion_non_dict_root_and_parse_errors(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    # JSON list root instead of dict -> must fail cleanly, never AttributeError
    (ws / "list.json").write_text("[1, 2, 3]", encoding="utf-8")
    # JSON with bool for integer field -> must fail!
    (ws / "bool.json").write_text('{"count": true, "flag": 1}', encoding="utf-8")
    # Invalid UTF-8
    (ws / "bad.txt").write_bytes(b"\xff\xfe\xfd")
    # Duplicate YAML key -> StrictYamlLoader rejects
    (ws / "dup.yaml").write_text("a: 1\na: 2\n", encoding="utf-8")
    # Invalid TOML
    (ws / "bad.toml").write_text("not = [valid", encoding="utf-8")

    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: art-fail, prompt: "go" }
expectations:
  artifacts:
    - path: list.json
      format: json
      required_fields:
        foo: { type: string }
    - path: bool.json
      format: json
      required_fields:
        count: { type: integer }
        flag: { type: boolean, equals: true }
    - path: bad.txt
      format: text
      contains: ["hello"]
    - path: dup.yaml
      format: yaml
      required_fields:
        a: { type: integer }
    - path: bad.toml
      format: toml
"""
    )

    assertions, artifacts = evaluate_artifacts(contract, _trace(), WorkspaceSnapshot(), ws)
    by_id = {a.assertion_id: a for a in assertions}
    for i in range(5):
        assert by_id[f"artifacts[{i}].existence"].status == "passed"
        assert by_id[f"artifacts[{i}].content"].status == "failed"
        assert artifacts[i].status == "failed"


def test_artifacts_unreadable_and_inaccessible_dirs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = tmp_path / "ws"
    (ws / "ok").mkdir(parents=True)
    (ws / "ok" / "secret.txt").write_text("Bearer sk-proj-1234567890abcdef1234", encoding="utf-8")
    (ws / "ok" / "any.bin").write_bytes(b"\x00\x01")

    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: art-perms, prompt: "go" }
expectations:
  artifacts:
    - path: ok/any.bin
      must_exist: true
      format: any
    - path: ok/secret.txt
      must_exist: true
      format: text
      contains: ["hello"]
    - path: restricted/missing.txt
      must_exist: true
    - path: ok/missing_sibling.txt
      must_exist: true
"""
    )

    # Mark ok/any.bin and ok/secret.txt unreadable via SnapshotEntry,
    # and restricted/ in inaccessible_dirs (with partial workspace_fs).
    snap = WorkspaceSnapshot(
        entries={
            "ok/any.bin": SnapshotEntry(rel_path="ok/any.bin", exists=True, readable=False),
            "ok/secret.txt": SnapshotEntry(rel_path="ok/secret.txt", exists=True, readable=False),
        },
        inaccessible_dirs=["restricted"],
        parsing="partial",
    )
    trace = _trace(ws_parsing="partial", artifact_cov="partial")
    assertions, artifacts = evaluate_artifacts(contract, trace, snap, ws)
    by_id = {a.assertion_id: a for a in assertions}

    # Unreadable + format=any + no content rules -> existence passed, NO content assertion
    assert by_id["artifacts[0].existence"].status == "passed"
    assert "artifacts[0].content" not in by_id
    assert artifacts[0].status == "passed"

    # Unreadable + content check -> existence passed, content inconclusive
    assert by_id["artifacts[1].existence"].status == "passed"
    assert by_id["artifacts[1].content"].status == "inconclusive"
    assert artifacts[1].status == "inconclusive"

    # Inaccessible ancestor -> inconclusive
    assert by_id["artifacts[2].existence"].status == "inconclusive"
    assert artifacts[2].status == "inconclusive"

    # Accessible sibling on same partial snapshot -> still conclusively failed!
    assert by_id["artifacts[3].existence"].status == "failed"
    assert artifacts[3].status == "failed"

    # Also verify OSError during read_bytes yields inconclusive
    real_read_bytes = Path.read_bytes

    def fail_read(self: Path) -> bytes:
        if self.name == "secret.txt":
            raise PermissionError("denied")
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", fail_read)
    snap2 = WorkspaceSnapshot()
    assertions2, _ = evaluate_artifacts(contract, _trace(), snap2, ws)
    by_id2 = {a.assertion_id: a for a in assertions2}
    assert by_id2["artifacts[1].content"].status == "inconclusive"


def test_artifacts_symlinks_and_secret_redaction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "real.txt").write_text("sk-proj-1234567890abcdef1234", encoding="utf-8")

    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: art-links, prompt: "go" }
expectations:
  artifacts:
    - path: ext_link.txt
      must_exist: false
    - path: broken_int.txt
      must_exist: false
    - path: real.txt
      format: text
      contains: ["expected-token"]
"""
    )

    import arche.evaluator.artifacts as art_mod

    def fake_resolve(workspace_root: Path, rel_path: str) -> TargetResolution:
        if rel_path == "ext_link.txt":
            return TargetResolution(
                rel_path="ext_link.txt",
                exists=None,
                symlink_violation=True,
                error="Symlink escapes workspace root",
            )
        if rel_path == "broken_int.txt":
            return TargetResolution(
                rel_path="broken_int.txt",
                exists=False,
                symlink_violation=False,
                is_broken_symlink=True,
                dangling_entry_exists=True,
            )
        return TargetResolution(
            rel_path="real.txt",
            exists=True,
            resolved_path=(ws / "real.txt").resolve(),
            symlink_violation=False,
        )

    monkeypatch.setattr(art_mod, "resolve_workspace_target", fake_resolve)
    assertions, artifacts = evaluate_artifacts(contract, _trace(), WorkspaceSnapshot(), ws)
    by_id: dict[str, Any] = {a.assertion_id: a for a in assertions}

    # External symlink fails even with must_exist=false
    assert by_id["artifacts[0].existence"].status == "failed"
    assert artifacts[0].symlink_violation is True
    assert artifacts[0].operation == "unknown"

    # Broken internal symlink fails must_exist=false because dangling entry exists on disk
    assert by_id["artifacts[1].existence"].status == "failed"

    # Secret in actual/message is redacted
    content_res = by_id["artifacts[2].content"]
    assert content_res.status == "failed"
    assert "sk-proj-1234567890abcdef1234" not in (content_res.actual or "")
    assert "[REDACTED]" in (content_res.actual or "")


def test_artifacts_redact_before_slice_straddling_200_boundary(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    prefix = "a" * 192
    secret_openai = "sk-proj-1234567890abcdef1234"
    secret_google = "AIzaSyD1234567890abcdefghijklmno"
    (ws / "straddle.txt").write_text(f"{prefix}{secret_openai} tail", encoding="utf-8")
    (ws / "straddle.json").write_text(f'{{"note": "{prefix[:-10]}{secret_google}"', encoding="utf-8")
    (ws / "straddle.yaml").write_text(f"note: '{prefix[:-6]}{secret_openai}\n", encoding="utf-8")
    (ws / "straddle.toml").write_text(f'note = "{prefix[:-8]}{secret_google}', encoding="utf-8")

    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: art-straddle, prompt: "go" }
expectations:
  artifacts:
    - path: straddle.txt
      format: text
      contains: ["never-present"]
    - path: straddle.json
      format: json
    - path: straddle.yaml
      format: yaml
    - path: straddle.toml
      format: toml
"""
    )
    assertions, _ = evaluate_artifacts(contract, _trace(), WorkspaceSnapshot(), ws)
    by_id = {a.assertion_id: a for a in assertions}

    for idx in range(4):
        res = by_id[f"artifacts[{idx}].content"]
        assert res.status == "failed"
        actual = res.actual or ""
        assert "sk-proj-" not in actual
        assert "AIzaSy" not in actual
        assert "[REDACTED]" in actual


def test_artifacts_sensitive_leaf_keys_masked_in_failure_messages(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    payload = {
        "api_key": "plain-unpatterned-key",
        "password": "plain-password-value",
        "secret": "plain-secret-value",
        "token": "plain-token-value",
        "nested": {"api_key": "nested-plain-key"},
        "auth": "Bearer sk-proj-1234567890abcdef1234",
    }
    (ws / "creds.json").write_text(json.dumps(payload), encoding="utf-8")

    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: art-sensitive-keys, prompt: "go" }
expectations:
  artifacts:
    - path: creds.json
      format: json
      required_fields:
        api_key: { type: string, equals: expected-placeholder }
        password: { type: string, enum: [one, two] }
        secret: { type: string, pattern: "^safe-[0-9]+$" }
        token: { type: integer }
        nested.api_key: { type: string, equals: expected-nested }
        auth: { type: string, equals: "Bearer safe" }
      json_schema:
        type: object
        properties:
          token: { type: integer }
"""
    )
    assertions, _ = evaluate_artifacts(contract, _trace(), WorkspaceSnapshot(), ws)
    by_id = {a.assertion_id: a for a in assertions}
    content_res = by_id["artifacts[0].content"]
    assert content_res.status == "failed"

    for secret in (
        "plain-unpatterned-key",
        "plain-password-value",
        "plain-secret-value",
        "plain-token-value",
        "nested-plain-key",
        "sk-proj-1234567890abcdef1234",
    ):
        assert secret not in content_res.message
        assert secret not in (content_res.actual or "")

    assert "[REDACTED]" in content_res.message
    assert "field 'token' expected type 'integer', got str" in content_res.message


def test_artifacts_oversized_and_memory_error_handled_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import arche.evaluator.artifacts as art_mod

    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "big.txt").write_text("x" * 2048, encoding="utf-8")
    (ws / "mem.txt").write_text("small", encoding="utf-8")

    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: art-oversized, prompt: "go" }
expectations:
  artifacts:
    - path: big.txt
      format: text
      contains: ["x"]
    - path: mem.txt
      format: text
      contains: ["small"]
"""
    )

    monkeypatch.setattr(art_mod, "MAX_ARTIFACT_BYTES", 1024)
    real_read_bytes = Path.read_bytes

    def fail_mem(self: Path) -> bytes:
        if self.name == "mem.txt":
            raise MemoryError("oom")
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", fail_mem)

    assertions, artifacts = evaluate_artifacts(contract, _trace(), WorkspaceSnapshot(), ws)
    by_id = {a.assertion_id: a for a in assertions}

    assert by_id["artifacts[0].existence"].status == "passed"
    assert by_id["artifacts[0].content"].status == "inconclusive"
    assert by_id["artifacts[0].content"].actual == "<too_large>"
    assert artifacts[0].status == "inconclusive"

    assert by_id["artifacts[1].existence"].status == "passed"
    assert by_id["artifacts[1].content"].status == "inconclusive"
    assert by_id["artifacts[1].content"].actual == "<unreadable>"
    assert artifacts[1].status == "inconclusive"


def test_artifacts_optional_fields_non_empty_and_yaml_toml_field_schema_failures(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()

    (ws / "opt_fail.json").write_text(
        json.dumps(
            {
                "opt_enum": "invalid",
                "blank": "   ",
                "empty_list": [],
                "empty_dict": {},
                "non_empty_str": "still-here",
                "api_key": "plain-secret-pattern-fail",
            }
        ),
        encoding="utf-8",
    )
    (ws / "empty_pass.json").write_text(
        json.dumps({"empty_list": [], "empty_dict": {}}),
        encoding="utf-8",
    )
    (ws / "cfg.yaml").write_text("service:\n  name: bad\n", encoding="utf-8")
    (ws / "cfg.toml").write_text('[service]\nport = "not-an-int"\n', encoding="utf-8")

    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: art-opt-yaml-toml, prompt: "go" }
expectations:
  artifacts:
    - path: opt_fail.json
      format: json
      required_fields:
        blank: { non_empty: true }
        empty_list: { non_empty: true }
        empty_dict: { non_empty: true }
        non_empty_str: { non_empty: false }
        api_key: { type: string, pattern: "^safe-[0-9]+$" }
      optional_fields:
        opt_enum: { type: string, enum: [ok, warn] }
      contains: ["must-appear"]
    - path: empty_pass.json
      format: json
      required_fields:
        empty_list: { type: array, non_empty: false }
        empty_dict: { type: object, non_empty: false }
    - path: cfg.yaml
      format: yaml
      required_fields:
        service.name: { type: string, equals: expected-svc }
      json_schema:
        type: object
        required: [service, version]
    - path: cfg.toml
      format: toml
      required_fields:
        service.port: { type: integer }
      json_schema:
        type: object
        properties:
          service:
            type: object
            properties:
              port: { type: integer }
"""
    )

    assertions, artifacts = evaluate_artifacts(contract, _trace(), WorkspaceSnapshot(), ws)
    by_id = {a.assertion_id: a for a in assertions}

    c0 = by_id["artifacts[0].content"]
    assert c0.status == "failed"
    assert "opt_enum" in c0.message
    assert "blank" in c0.message
    assert "empty_list" in c0.message
    assert "empty_dict" in c0.message
    assert "non_empty_str" in c0.message
    assert "missing required substring 'must-appear'" in c0.message
    assert "plain-secret-pattern-fail" not in c0.message
    assert "plain-secret-pattern-fail" not in (c0.actual or "")

    assert by_id["artifacts[1].content"].status == "passed"
    assert artifacts[1].status == "passed"

    assert by_id["artifacts[2].content"].status == "failed"
    assert "service.name" in by_id["artifacts[2].content"].message
    assert "json_schema" in by_id["artifacts[2].content"].message

    assert by_id["artifacts[3].content"].status == "failed"
    assert "service.port" in by_id["artifacts[3].content"].message
    assert "json_schema" in by_id["artifacts[3].content"].message


def test_artifacts_streaming_hash_fallback_and_oserror(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import arche.evaluator.artifacts as art_mod

    ws = tmp_path / "ws"
    ws.mkdir()
    payload = b"artifact-streaming-hash-bytes"
    (ws / "out.bin").write_bytes(payload)
    (ws / "err.bin").write_bytes(b"cannot-hash")

    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: art-hash-fallback, prompt: "go" }
expectations:
  artifacts:
    - path: out.bin
      must_exist: true
      format: any
    - path: err.bin
      must_exist: true
      format: any
"""
    )

    # Empty WorkspaceSnapshot forces _hash_file_streaming fallback on out.bin
    snap = WorkspaceSnapshot(
        entries={
            "out.bin": SnapshotEntry(rel_path="out.bin", exists=True, readable=True, sha256=None),
            "err.bin": SnapshotEntry(rel_path="err.bin", exists=True, readable=True, sha256=None),
        }
    )
    real_hash = art_mod._hash_file_streaming

    def fake_hash(path: Path) -> tuple[str, int]:
        if path.name == "err.bin":
            raise OSError("disk read failure")
        return real_hash(path)

    monkeypatch.setattr(art_mod, "_hash_file_streaming", fake_hash)

    trace = _trace(
        [
            _artifact_event(0, "out.bin", "created"),
            _artifact_event(1, "err.bin", "created"),
        ]
    )
    assertions, artifacts = evaluate_artifacts(contract, trace, snap, ws)
    assert all(a.status == "passed" for a in assertions)
    assert artifacts[0].sha256 == hashlib.sha256(payload).hexdigest()
    assert artifacts[0].size_bytes == len(payload)
    assert artifacts[0].operation == "created"

    assert artifacts[1].sha256 is None
    assert artifacts[1].size_bytes is None
    assert artifacts[1].operation == "unknown"
