"""Unit tests for arche.trace.normalizer."""

from __future__ import annotations

import json
from pathlib import Path

from arche.adapters.base import RawRunOutput
from arche.contracts import load_contract_bytes
from arche.contracts.models import Contract
from arche.trace.models import WorkspaceSnapshot
from arche.trace.normalizer import normalize_trace
from arche.trace.snapshot import capture_workspace_snapshot

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _make_contract() -> Contract:
    contract, _ = load_contract_bytes(
        b"""\
contract_version: "0.1"
capability:
  name: deploy-python-service
  entrypoint: SKILL.md
scenario:
  id: deploy-staging
  prompt: "Deploy the python service"
expectations:
  activation:
    mode: required
  artifacts:
    - path: dist/deploy-manifest.json
      must_exist: true
    - path: dist/absent.txt
      must_exist: false
"""
    )
    return contract


def test_normalize_complete_stream_json_and_otel_adr004(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "app.py").write_text("print('hi')\n", encoding="utf-8")
    pre = capture_workspace_snapshot(ws)

    (ws / "dist").mkdir()
    (ws / "dist" / "deploy-manifest.json").write_text('{"env":"staging"}', encoding="utf-8")
    post = capture_workspace_snapshot(ws)

    raw = RawRunOutput(
        adapter_name="gemini_cli",
        exit_code=0,
        duration_ms=1234.5,
        stream_json_path=FIXTURES / "stream_json" / "complete_positive.jsonl",
        otel_log_path=FIXTURES / "otel" / "complete_multiline.log",
        stderr_path=None,
        timed_out=False,
    )
    trace = normalize_trace(
        raw,
        _make_contract(),
        run_id="run-001",
        capability_digest="a" * 64,
        contract_digest="b" * 64,
        pre_snapshot=pre,
        post_snapshot=post,
    )

    assert trace.schema_version == "0.1"
    assert trace.session_id == "sess-9a1b"
    assert trace.provenance.model_name == "gemini-2.5-pro"
    assert trace.provenance.host_cli_version == "0.19.0"

    # Prompt text must NEVER be copied into NormalizedTrace
    dumped = trace.model_dump_json()
    assert "CONFIDENTIAL_PROMPT_TEXT_DO_NOT_COPY_TO_TRACE" not in dumped
    assert "SECRET_USER_PROMPT_MUST_NEVER_APPEAR_IN_TRACE" not in dumped

    # Monotonic sequence_index and deterministic evt-NNNN IDs
    assert [e.sequence_index for e in trace.events] == list(range(len(trace.events)))
    assert [e.event_id for e in trace.events] == [
        f"evt-{i + 1:04d}" for i in range(len(trace.events))
    ]

    # Timestamps are UTC ...Z
    for ev in trace.events:
        if ev.timestamp is not None:
            assert ev.timestamp.endswith("Z")

    # session_start enriched by gemini_cli.config
    sess_starts = [e for e in trace.events if e.event_type == "session_start"]
    assert len(sess_starts) == 1
    assert sess_starts[0].payload["approval_mode"] == "auto_edit"
    assert sess_starts[0].payload["sandbox_enabled"] is False
    assert sess_starts[0].payload["mcp_servers"] == ["deploy-mcp"]
    assert sess_starts[0].field_evidence["approval_mode"] == "observed"

    # stream-json primary tool_invocations keep OTel-only fields unknown
    sj_invs = [
        e
        for e in trace.events
        if e.event_type == "tool_invocation" and e.source_ref.source_type == "stream_json"
    ]
    assert [e.payload["tool_name"] for e in sj_invs] == [
        "activate_skill",
        "inspect_project",
        "build_artifact",
        "build_artifact",
        "deploy_service",
    ]
    for inv in sj_invs:
        assert inv.provenance_meta.confidence == "direct"
        assert inv.provenance_meta.correlation_status == "direct"
        assert inv.payload["tool_type"] == "unknown"
        assert inv.payload["mcp_server_name"] is None
        assert inv.field_evidence["tool_type"] == "unknown"
        assert inv.field_evidence["mcp_server_name"] == "unknown"

    # Retry pairing: first build_artifact -> tool_failure, second -> tool_result
    sj_failures = [
        e
        for e in trace.events
        if e.event_type == "tool_failure" and e.source_ref.source_type == "stream_json"
    ]
    assert len(sj_failures) == 1
    assert sj_failures[0].payload["tool_name"] == "build_artifact"
    assert sj_failures[0].parent_id == sj_invs[2].event_id

    sj_results = [
        e
        for e in trace.events
        if e.event_type == "tool_result" and e.source_ref.source_type == "stream_json"
    ]
    assert len(sj_results) == 4
    assert sj_results[2].parent_id == sj_invs[3].event_id

    # Activation from stream-json has observed success=True and absent error on complete coverage
    sj_acts = [
        e
        for e in trace.events
        if e.event_type == "capability_activation" and e.source_ref.source_type == "stream_json"
    ]
    assert len(sj_acts) == 1
    assert sj_acts[0].payload["skill_name"] == "deploy-python-service"
    assert sj_acts[0].payload["success"] is True
    assert sj_acts[0].field_evidence["error"] == "absent"

    # Uncorrelated OTel tool_calls are preserved independently (ADR-004)
    otel_invs = [
        e
        for e in trace.events
        if e.event_type == "tool_invocation" and e.source_ref.source_type == "otel"
    ]
    assert len(otel_invs) == 5
    for otel_inv in otel_invs:
        assert otel_inv.provenance_meta.confidence == "uncorrelated"
        assert otel_inv.provenance_meta.correlation_status == "uncorrelated"
        assert otel_inv.tool_call_id is None

    # Coverage
    cov = trace.evidence_coverage
    assert cov.categories.activation == "complete"
    assert cov.categories.tool_invocation == "complete"
    assert cov.categories.tool_result == "complete"
    assert cov.categories.token_usage == "complete"
    assert cov.categories.approval_event == "complete"
    assert cov.categories.artifact_event == "complete"

    # Artifact events & provenance digests
    art_events = {e.payload["path"]: e for e in trace.events if e.event_type == "artifact_event"}
    assert art_events["dist/deploy-manifest.json"].payload["operation"] == "created"
    assert art_events["dist/deploy-manifest.json"].evidence_status == "observed"
    assert art_events["dist/absent.txt"].payload["operation"] == "absent"
    assert art_events["dist/absent.txt"].evidence_status == "absent"
    assert trace.provenance.artifact_digests["dist/absent.txt"] is None
    assert trace.provenance.artifact_digests["dist/deploy-manifest.json"] is not None


def test_normalize_mismatched_otel_adds_discrepancy_note() -> None:
    raw = RawRunOutput(
        adapter_name="gemini_cli",
        exit_code=0,
        duration_ms=500.0,
        stream_json_path=FIXTURES / "stream_json" / "complete_positive.jsonl",
        otel_log_path=FIXTURES / "otel" / "reordered_mismatched.log",
        stderr_path=None,
    )
    trace = normalize_trace(
        raw,
        _make_contract(),
        run_id="run-mismatch",
        capability_digest="a" * 64,
        contract_digest="b" * 64,
    )
    otel_invs = [
        e
        for e in trace.events
        if e.event_type == "tool_invocation" and e.source_ref.source_type == "otel"
    ]
    assert len(otel_invs) == 2
    assert otel_invs[0].provenance_meta.correlation_status == "uncorrelated"
    assert otel_invs[0].provenance_meta.notes is not None
    assert "discrepancy" in otel_invs[0].provenance_meta.notes.lower()


def test_normalize_direct_otel_tool_id_match_enriches_when_present(tmp_path: Path) -> None:
    sj_path = tmp_path / "sj.jsonl"
    sj_path.write_text(
        '{"type": "init", "session_id": "s1", "model": "gemini-2.5-pro"}\n'
        '{"type": "tool_use", "tool_name": "deploy_service", "tool_id": "call_99", "parameters": {"env": "staging"}}\n'
        '{"type": "tool_result", "tool_id": "call_99", "status": "success"}\n'
        '{"type": "result", "status": "success"}\n',
        encoding="utf-8",
    )
    otel_path = tmp_path / "otel.log"
    otel_path.write_text(
        '{\n'
        '  "name": "gemini_cli.tool_call",\n'
        '  "attributes": {\n'
        '    "session.id": "s1",\n'
        '    "tool_id": "call_99",\n'
        '    "prompt_id": "turn-7",\n'
        '    "function_name": "deploy_service",\n'
        '    "tool_type": "mcp",\n'
        '    "mcp_server_name": "deploy-mcp",\n'
        '    "decision": "accept",\n'
        '    "start_time": "2026-12-05T14:00:00Z"\n'
        '  }\n'
        '}\n',
        encoding="utf-8",
    )
    raw = RawRunOutput(
        adapter_name="gemini_cli",
        exit_code=0,
        duration_ms=100.0,
        stream_json_path=sj_path,
        otel_log_path=otel_path,
        stderr_path=None,
    )
    trace = normalize_trace(
        raw,
        _make_contract(),
        run_id="run-direct",
        capability_digest="a" * 64,
        contract_digest="b" * 64,
    )
    invs = [e for e in trace.events if e.event_type == "tool_invocation"]
    assert len(invs) == 1
    assert invs[0].payload["tool_type"] == "mcp"
    assert invs[0].payload["mcp_server_name"] == "deploy-mcp"
    assert invs[0].turn_id == "turn-7"
    approvals = [e for e in trace.events if e.event_type == "approval_event"]
    assert len(approvals) == 1
    assert approvals[0].parent_id == invs[0].event_id
    assert approvals[0].provenance_meta.correlation_status == "direct"


def test_normalize_otel_fallback_ordering_and_tied_timestamps() -> None:
    # Out-of-order timestamps in OTel file -> sorted by start_time, ordering_reliable=True
    raw_sorted = RawRunOutput(
        adapter_name="gemini_cli",
        exit_code=0,
        duration_ms=300.0,
        stream_json_path=None,
        otel_log_path=FIXTURES / "otel" / "reordered_mismatched.log",
        stderr_path=None,
    )
    trace_sorted = normalize_trace(
        raw_sorted,
        _make_contract(),
        run_id="run-fallback-ok",
        capability_digest="a" * 64,
        contract_digest="b" * 64,
    )
    invs = [e for e in trace_sorted.events if e.event_type == "tool_invocation"]
    assert [e.payload["tool_name"] for e in invs] == ["inspect_project", "deploy_service"]
    assert all(e.provenance_meta.ordering_reliable is True for e in invs)
    assert all(e.provenance_meta.correlation_status != "uncorrelated" for e in invs)
    assert trace_sorted.evidence_coverage.categories.tool_invocation == "complete"

    # Tied timestamps -> ordering_reliable=False
    raw_tied = RawRunOutput(
        adapter_name="gemini_cli",
        exit_code=0,
        duration_ms=300.0,
        stream_json_path=None,
        otel_log_path=FIXTURES / "otel" / "fallback_tied_timestamps.log",
        stderr_path=None,
    )
    trace_tied = normalize_trace(
        raw_tied,
        _make_contract(),
        run_id="run-fallback-tied",
        capability_digest="a" * 64,
        contract_digest="b" * 64,
    )
    tied_invs = [e for e in trace_tied.events if e.event_type == "tool_invocation"]
    assert len(tied_invs) == 2
    assert all(e.provenance_meta.ordering_reliable is False for e in tied_invs)


def test_normalize_secret_redaction_and_truncation_markers() -> None:
    raw = RawRunOutput(
        adapter_name="gemini_cli",
        exit_code=1,
        duration_ms=250.0,
        stream_json_path=FIXTURES / "stream_json" / "secrets_and_truncation.jsonl",
        otel_log_path=FIXTURES / "otel" / "secrets_and_truncation.log",
        stderr_path=None,
    )
    trace = normalize_trace(
        raw,
        _make_contract(),
        run_id="run-sec",
        capability_digest="a" * 64,
        contract_digest="b" * 64,
    )
    dumped = trace.model_dump_json()
    for secret in (
        "plain-key-secret",
        "eyJhbGciOiJIUzI1NiJ9.secret.sig",
        "AIzaSyD1234567890abcdefghijklmno",
        "sk-proj-1234567890abcdef1234",
        "ghp_1234567890abcdefghij1234",
    ):
        assert secret not in dumped

    sj_inv = next(
        e
        for e in trace.events
        if e.event_type == "tool_invocation" and e.source_ref.source_type == "stream_json"
    )
    assert sj_inv.field_evidence["arguments"] == "redacted"
    assert sj_inv.provenance_meta.truncated is True

    sj_fail = next(
        e
        for e in trace.events
        if e.event_type == "tool_failure" and e.source_ref.source_type == "stream_json"
    )
    assert sj_fail.field_evidence["error"] == "redacted"
    assert "[REDACTED]" in sj_fail.payload["error"]

    otel_inv = next(
        e
        for e in trace.events
        if e.event_type == "tool_invocation" and e.source_ref.source_type == "otel"
    )
    assert otel_inv.field_evidence["arguments"] == "redacted"
    assert otel_inv.provenance_meta.truncated is True


def test_normalize_strict_absent_rule_on_truncated_stream_and_missing_pre_snapshot(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "out.txt").write_text("hi", encoding="utf-8")
    post = capture_workspace_snapshot(ws)

    raw = RawRunOutput(
        adapter_name="gemini_cli",
        exit_code=None,
        duration_ms=1000.0,
        stream_json_path=FIXTURES / "stream_json" / "truncated_no_result.jsonl",
        otel_log_path=None,
        stderr_path=None,
        timed_out=True,
    )
    trace = normalize_trace(
        raw,
        _make_contract(),
        run_id="run-trunc",
        capability_digest="a" * 64,
        contract_digest="b" * 64,
        pre_snapshot=None,
        post_snapshot=post,
    )
    cov = trace.evidence_coverage
    assert cov.sources.stream_json.file_capture == "truncated"
    assert cov.categories.activation == "partial"
    assert cov.categories.token_usage == "unavailable"
    assert cov.categories.approval_event == "unavailable"
    assert cov.categories.artifact_event == "partial"

    # Without pre-snapshot, artifact_event must NEVER claim created/absent
    art_events = {e.payload["path"]: e for e in trace.events if e.event_type == "artifact_event"}
    assert art_events["dist/absent.txt"].payload["operation"] == "unknown"
    assert art_events["dist/absent.txt"].evidence_status == "unknown"
    assert art_events["out.txt"].payload["operation"] == "unknown"

    end_ev = next(e for e in trace.events if e.event_type == "session_end")
    assert end_ev.payload["status"] == "timeout"


def test_normalize_duplicate_tool_ids_and_timestamp_formats(tmp_path: Path) -> None:
    sj_path = tmp_path / "dup.jsonl"
    sj_path.write_text(
        '{"type": "init", "timestamp": "2026-12-05T19:52:09+05:30", "session_id": "s-dup"}\n'
        '{"type": "tool_use", "timestamp": 1764944529, "tool_name": "inspect_project", "tool_id": "dup_1", "parameters": {"a": 1}}\n'
        '{"type": "tool_use", "timestamp": 1764944529, "tool_name": "inspect_project", "tool_id": "dup_1", "parameters": {"a": 1}}\n'
        '{"type": "tool_use", "timestamp": [1764944530, 500000000], "tool_name": "inspect_project", "tool_id": "dup_1", "parameters": {"a": 2}}\n'
        '{"type": "result", "status": "success", "stats": null}\n',
        encoding="utf-8",
    )
    raw = RawRunOutput(
        adapter_name="fixture",
        exit_code=0,
        duration_ms=50.0,
        stream_json_path=sj_path,
        otel_log_path=None,
        stderr_path=None,
    )
    trace = normalize_trace(
        raw,
        _make_contract(),
        run_id="run-dup",
        capability_digest="a" * 64,
        contract_digest="b" * 64,
        pre_snapshot=WorkspaceSnapshot(),
        post_snapshot=WorkspaceSnapshot(),
    )
    invs = [e for e in trace.events if e.event_type == "tool_invocation"]
    # Identical duplicate skipped; distinct payload preserved & flagged
    assert len(invs) == 2
    assert invs[0].payload["arguments"] == {"a": 1}
    assert invs[1].payload["arguments"] == {"a": 2}
    assert invs[0].provenance_meta.notes is not None
    assert "Duplicate tool_id" in invs[0].provenance_meta.notes
    assert invs[1].timestamp is not None and invs[1].timestamp.endswith("Z")
    assert trace.evidence_coverage.categories.token_usage == "unavailable"


def test_normalize_redacts_secrets_in_coverage_warnings_and_provenance_notes(
    tmp_path: Path,
) -> None:
    secret_a = "AIzaSyD1234567890abcdefghijklmno"
    secret_b = "sk-proj-1234567890abcdef123456"
    secret_c = "ghp_1234567890abcdefghij123456"

    sj_path = tmp_path / f"sj_{secret_a}.jsonl"
    sj_path.write_text(
        json.dumps({"type": "init", "session_id": "s-warn"})
        + "\n"
        + json.dumps(
            {
                "type": "tool_use",
                "tool_name": "inspect_project",
                "tool_id": f"dup_{secret_b}",
                "parameters": {"a": 1},
            }
        )
        + "\n"
        + json.dumps(
            {
                "type": "tool_use",
                "tool_name": "inspect_project",
                "tool_id": f"dup_{secret_b}",
                "parameters": {"a": 2},
            }
        )
        + "\n{broken json\n"
        + json.dumps({"type": "result", "status": "success"})
        + "\n",
        encoding="utf-8",
    )
    otel_dir = tmp_path / f"otel_{secret_c}.log"
    otel_dir.write_text("{corrupt otel", encoding="utf-8")

    pre = WorkspaceSnapshot(
        file_capture="truncated",
        parsing="partial",
        warnings=[f"Cannot scan path with {secret_a}"],
    )
    post = WorkspaceSnapshot(
        file_capture="captured",
        parsing="complete",
        warnings=[f"Cannot read file with {secret_c}"],
    )

    raw = RawRunOutput(
        adapter_name="fixture",
        exit_code=0,
        duration_ms=50.0,
        stream_json_path=sj_path,
        otel_log_path=otel_dir,
        stderr_path=None,
    )
    trace = normalize_trace(
        raw,
        _make_contract(),
        run_id="run-warn-redact",
        capability_digest="a" * 64,
        contract_digest="b" * 64,
        pre_snapshot=pre,
        post_snapshot=post,
    )

    ws_warnings = "\n".join(trace.evidence_coverage.sources.workspace_fs.warnings)
    assert secret_a not in ws_warnings
    assert secret_c not in ws_warnings
    assert "[REDACTED]" in ws_warnings

    invs = [e for e in trace.events if e.event_type == "tool_invocation"]
    assert len(invs) == 2
    assert invs[0].provenance_meta.notes is not None
    assert secret_b not in invs[0].provenance_meta.notes
    assert "[REDACTED]" in invs[0].provenance_meta.notes
    # field_evidence semantics remain untouched
    assert invs[0].field_evidence["tool_name"] == "observed"
    assert invs[0].field_evidence["arguments"] == "observed"


def test_normalize_otel_fallback_activation_rejection_and_cli_version(tmp_path: Path) -> None:
    otel_path = tmp_path / "otel_fallback.log"
    otel_objects = [
        {
            "event.name": "gemini_cli.config",
            "event.timestamp": "2026-12-05T14:00:00Z",
            "attributes": {
                "session.id": "otel-sess-1",
                "cli_version": "0.20.1",
                "model": "gemini-2.5-pro",
            },
        },
        {
            "name": "gemini_cli.tool_call",
            "attributes": {
                "function_name": "activate_skill",
                "function_args": {"name": "deploy-python-service"},
                "tool_type": "native",
                "decision": "auto_accept",
                "success": True,
                "start_time": "2026-12-05T14:00:01Z",
            },
        },
        {
            "name": "gemini_cli.tool_call",
            "attributes": {
                "function_name": "delete_database",
                "function_args": {"target": "prod"},
                "tool_type": "mcp",
                "mcp_server_name": "deploy-mcp",
                "decision": "reject",
                "start_time": "2026-12-05T14:00:02Z",
            },
        },
        {
            "name": "gemini_cli.tool_call",
            "attributes": {
                "function_name": "inspect_project",
                "function_args": {},
                "decision": "modify",
                "success": True,
                "start_time": "2026-12-05T14:00:03Z",
            },
        },
    ]
    otel_path.write_text(
        "".join(json.dumps(obj, indent=2) + "\n" for obj in otel_objects),
        encoding="utf-8",
    )

    raw = RawRunOutput(
        adapter_name="gemini_cli",
        exit_code=0,
        duration_ms=200.0,
        stream_json_path=None,
        otel_log_path=otel_path,
        stderr_path=None,
        host_cli_version=None,
    )
    trace = normalize_trace(
        raw,
        _make_contract(),
        run_id="run-otel-fallback",
        capability_digest="a" * 64,
        contract_digest="b" * 64,
        pre_snapshot=WorkspaceSnapshot(),
        post_snapshot=WorkspaceSnapshot(),
    )
    assert trace.provenance.host_cli_version == "0.20.1"
    assert trace.evidence_coverage.categories.activation == "complete"

    acts = [e for e in trace.events if e.event_type == "capability_activation"]
    assert len(acts) == 1
    assert acts[0].payload["skill_name"] == "deploy-python-service"
    assert acts[0].payload["success"] is True
    assert acts[0].payload["decision"] == "auto_accept"
    assert acts[0].field_evidence["error"] == "absent"

    approvals = [e for e in trace.events if e.event_type == "approval_event"]
    assert [a.payload["decision"] for a in approvals] == ["auto_accept", "reject", "modify"]

    failures = [e for e in trace.events if e.event_type == "tool_failure"]
    assert len(failures) == 1
    assert failures[0].payload["tool_name"] == "delete_database"
    assert failures[0].payload["status"] == "rejected"

    # When RawRunOutput.host_cli_version is provided, it takes precedence over OTel cli_version
    raw_override = RawRunOutput(
        adapter_name="fixture",
        exit_code=0,
        duration_ms=100.0,
        stream_json_path=None,
        otel_log_path=otel_path,
        stderr_path=None,
        host_cli_version="fixture-9.9.9",
    )
    trace_override = normalize_trace(
        raw_override,
        _make_contract(),
        run_id="run-ver-override",
        capability_digest="a" * 64,
        contract_digest="b" * 64,
    )
    assert trace_override.provenance.host_cli_version == "fixture-9.9.9"


def test_normalize_direct_otel_native_tool_and_partial_token_coverage(tmp_path: Path) -> None:
    sj_path = tmp_path / "sj.jsonl"
    sj_path.write_text(
        '{"type": "init", "session_id": "s-native"}\n'
        '{"type": "tool_use", "tool_name": "read_file", "tool_id": "call_nat", "parameters": {"path": "app.py"}}\n'
        '{"type": "tool_result", "tool_id": "call_nat", "status": "success"}\n'
        '{"type": "result", "status": "success", "stats": {"input_tokens": 50}}\n',
        encoding="utf-8",
    )
    otel_path = tmp_path / "otel.log"
    otel_path.write_text(
        json.dumps(
            {
                "name": "gemini_cli.tool_call",
                "attributes": {
                    "session.id": "s-native",
                    "tool_id": "call_nat",
                    "function_name": "read_file",
                    "tool_type": "native",
                    "decision": "auto_accept",
                    "start_time": "2026-12-05T14:00:00Z",
                },
            },
            indent=2,
        )
        + "\n"
        + json.dumps(
            {
                "name": "gemini_cli.api_response",
                "attributes": {"input_token_count": 50, "total_token_count": 75},
            },
            indent=2,
        )
        + "\n{corrupt otel tail\n",
        encoding="utf-8",
    )

    trace = normalize_trace(
        RawRunOutput(
            adapter_name="gemini_cli",
            exit_code=0,
            duration_ms=80.0,
            stream_json_path=sj_path,
            otel_log_path=otel_path,
            stderr_path=None,
        ),
        _make_contract(),
        run_id="run-native-partial-tok",
        capability_digest="a" * 64,
        contract_digest="b" * 64,
    )
    invs = [e for e in trace.events if e.event_type == "tool_invocation"]
    assert len(invs) == 1
    assert invs[0].payload["tool_type"] == "native"
    assert invs[0].field_evidence["tool_type"] == "observed"
    approvals = [e for e in trace.events if e.event_type == "approval_event"]
    assert len(approvals) == 1
    assert approvals[0].payload["decision"] == "auto_accept"
    assert approvals[0].provenance_meta.correlation_status == "direct"

    # stream-json result lacked total_tokens, so normalizer falls back to partial OTel token_usage
    assert trace.evidence_coverage.categories.token_usage == "partial"
