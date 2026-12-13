"""Unit tests for M1 foundation modules: errors, redaction, adapters.base, trace.models, reports.models."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

import arche
import arche.adapters as adapters_pkg
import arche.reports as reports_pkg
import arche.trace as trace_pkg
from arche.adapters.base import AdapterRunContext, RawRunOutput, terminate_process_tree
from arche.contracts import CapabilityConfig, load_contract_bytes
from arche.errors import (
    AdapterError,
    ArcheError,
    CliUsageError,
    ContractError,
    ReportError,
    RunnerError,
)
from arche.redaction import has_truncation_marker, redact_secrets, redact_value
from arche.reports.models import (
    ArtifactResult,
    AssertionResult,
    ContractSummary,
    EvaluationReport,
    EvidenceRef,
    RunOutcome,
    SummaryCounts,
)
from arche.trace.models import (
    CategoriesCoverage,
    EvidenceCoverage,
    NormalizedEvent,
    NormalizedTrace,
    ProvenanceInfo,
    ProvenanceMeta,
    SourceCoverage,
    SourceRef,
    SourcesCoverage,
    resolve_workspace_target,
)


def _can_create_symlink(tmp_path: Path) -> bool:
    target = tmp_path / "_probe_target.txt"
    target.write_text("ok", encoding="utf-8")
    link = tmp_path / "_probe_link.txt"
    try:
        os.symlink(target, link)
    except OSError:
        return False
    return True


def _sample_coverage() -> EvidenceCoverage:
    return EvidenceCoverage(
        sources=SourcesCoverage(
            stream_json=SourceCoverage(file_capture="captured", parsing="complete"),
            otel_telemetry=SourceCoverage(file_capture="missing", parsing="failed"),
            workspace_fs=SourceCoverage(file_capture="captured", parsing="complete"),
        ),
        categories=CategoriesCoverage(
            activation="complete",
            tool_invocation="complete",
            tool_result="complete",
            token_usage="unavailable",
            approval_event="unavailable",
            artifact_event="complete",
        ),
    )


def test_version_and_m1_package_exports() -> None:
    assert arche.__version__ == "0.1.0"
    assert set(adapters_pkg.__all__) == {
        "AdapterRunContext",
        "HostAdapter",
        "RawRunOutput",
        "terminate_process_tree",
    }
    assert "resolve_workspace_target" in trace_pkg.__all__
    assert "EvaluationReport" in reports_pkg.__all__
    assert "RunOutcome" in reports_pkg.__all__


def test_error_hierarchy_and_exit_codes() -> None:
    assert ArcheError.exit_code == 3
    assert ContractError.exit_code == 2
    assert CliUsageError.exit_code == 2
    assert AdapterError.exit_code == 3
    assert RunnerError.exit_code == 3
    assert ReportError.exit_code == 3

    c_err = ContractError("bad", details=[{"location": "a.b", "message": "invalid"}])
    assert c_err.details == [{"location": "a.b", "message": "invalid"}]

    raw = RawRunOutput(
        adapter_name="fixture",
        exit_code=None,
        duration_ms=10.0,
        stream_json_path=None,
        otel_log_path=None,
        stderr_path=None,
        timed_out=True,
    )
    a_err = AdapterError("timed out", partial_output=raw)
    assert a_err.partial_output is raw


def test_redaction_patterns_truncation_and_recursive_values() -> None:
    samples = [
        "AIzaSyD1234567890abcdefghijklmno",
        "sk-proj-1234567890abcdef1234",
        "sk-ant-api03-1234567890abcdef",
        "ghp_1234567890abcdefghij1234",
        "github_pat_1234567890_abcdefghij1234",
        "AKIAIOSFODNN7EXAMPLE",
        "xoxb-1234567890-abcdef",
    ]
    for token in samples:
        out, changed = redact_secrets(f"token={token}")
        assert changed is True
        assert token not in out
        assert "[REDACTED]" in out

    bearer_out, bearer_changed = redact_secrets("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc.def==")
    assert bearer_changed is True
    assert bearer_out == "Authorization: Bearer [REDACTED]"
    # Idempotent on already-redacted Bearer string
    bearer_again, bearer_again_changed = redact_secrets(bearer_out)
    assert bearer_again_changed is False
    assert bearer_again == bearer_out

    clean, clean_changed = redact_secrets("normal output without secrets")
    assert clean_changed is False
    assert clean == "normal output without secrets"

    assert has_truncation_marker("abc...[TRUNCATED: original length 12000]") is True
    assert has_truncation_marker("normal text") is False

    nested = {
        "API_KEY": "my-plain-secret",
        "empty_token": "",
        "nested": [{"Authorization": "custom-value"}, "ghp_1234567890abcdefghij1234"],
        "count": 3,
    }
    redacted_obj, was_redacted = redact_value(nested)
    assert was_redacted is True
    assert redacted_obj["API_KEY"] == "[REDACTED]"
    assert redacted_obj["empty_token"] == ""
    assert redacted_obj["nested"][0]["Authorization"] == "[REDACTED]"
    assert redacted_obj["nested"][1] == "[REDACTED]"
    assert redacted_obj["count"] == 3


def test_adapter_context_and_terminate_process_tree(tmp_path: Path) -> None:
    contract, _ = load_contract_bytes(
        b"""\
contract_version: "0.1"
capability:
  name: demo
  entrypoint: SKILL.md
scenario:
  id: demo-run
  prompt: "Hello"
expectations: {}
"""
    )
    ctx = AdapterRunContext(
        workspace_root=tmp_path,
        contract=contract,
        contract_dir=tmp_path,
        raw_output_dir=tmp_path / "raw",
        timeout_seconds=10,
    )
    assert ctx.timeout_seconds == 10

    popen_kwargs: dict[str, object] = {}
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **popen_kwargs,  # type: ignore[arg-type]
    )
    assert proc.poll() is None
    terminate_process_tree(proc)
    assert proc.poll() is not None


def test_resolve_workspace_target_cases(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "sub").mkdir()
    real_file = ws / "sub" / "hello.txt"
    real_file.write_text("hello", encoding="utf-8")

    ok = resolve_workspace_target(ws, "sub\\hello.txt")
    assert ok.exists is True
    assert ok.symlink_violation is False
    assert ok.resolved_path == real_file.resolve()

    missing = resolve_workspace_target(ws, "sub/missing.txt")
    assert missing.exists is False
    assert missing.symlink_violation is False

    under_file = resolve_workspace_target(ws, "sub/hello.txt/child.txt")
    assert under_file.exists is False
    assert under_file.inaccessible is False

    dir_res = resolve_workspace_target(ws, "sub")
    assert dir_res.exists is False
    assert dir_res.symlink_violation is False

    for bad_path in ("", "/etc/passwd", "C:\\foo", "../outside.txt", "a\x00b"):
        res = resolve_workspace_target(ws, bad_path)
        assert res.exists is None
        assert res.symlink_violation is True


def test_resolve_workspace_target_symlinks_and_permissions_mocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import stat as stat_mod
    from types import SimpleNamespace

    ws = tmp_path / "ws"
    ws.mkdir()
    real_file = ws / "real.txt"
    real_file.write_text("ok", encoding="utf-8")
    outside_file = tmp_path / "outside.txt"
    outside_file.write_text("secret", encoding="utf-8")

    internal_link = ws / "internal.txt"
    broken_internal = ws / "dangling.txt"
    external_link = ws / "ext.txt"
    broken_external = ws / "broken_ext.txt"
    denied = ws / "denied" / "file.txt"

    real_lstat = os.lstat
    real_resolve = Path.resolve
    real_exists = Path.exists
    real_is_dir = Path.is_dir

    def fake_lstat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> object:
        p = Path(path)
        if p in (internal_link, broken_internal, external_link, broken_external):
            return SimpleNamespace(st_mode=stat_mod.S_IFLNK | 0o777)
        if p == ws / "denied":
            raise PermissionError("access denied")
        return real_lstat(path)

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == internal_link:
            return real_file.resolve()
        if self == broken_internal:
            return (ws / "missing_target.txt").resolve(strict=False)
        if self == external_link:
            return outside_file.resolve()
        if self == broken_external:
            return (tmp_path / "missing_outside.txt").resolve(strict=False)
        return real_resolve(self, strict=strict)

    def fake_exists(self: Path) -> bool:
        if self == internal_link:
            return True
        if self == broken_internal:
            return False
        return real_exists(self)

    def fake_is_dir(self: Path) -> bool:
        if self == internal_link:
            return False
        return real_is_dir(self)

    monkeypatch.setattr(os, "lstat", fake_lstat)
    monkeypatch.setattr(Path, "resolve", fake_resolve)
    monkeypatch.setattr(Path, "exists", fake_exists)
    monkeypatch.setattr(Path, "is_dir", fake_is_dir)

    res_int = resolve_workspace_target(ws, "internal.txt")
    assert res_int.exists is True
    assert res_int.symlink_violation is False
    assert res_int.resolved_path == real_file.resolve()

    res_broken_int = resolve_workspace_target(ws, "dangling.txt")
    assert res_broken_int.exists is False
    assert res_broken_int.symlink_violation is False
    assert res_broken_int.is_broken_symlink is True
    assert res_broken_int.dangling_entry_exists is True

    res_ext = resolve_workspace_target(ws, "ext.txt")
    assert res_ext.exists is None
    assert res_ext.symlink_violation is True
    assert res_ext.is_broken_symlink is False

    res_broken_ext = resolve_workspace_target(ws, "broken_ext.txt")
    assert res_broken_ext.exists is None
    assert res_broken_ext.symlink_violation is True
    assert res_broken_ext.is_broken_symlink is True

    res_perm = resolve_workspace_target(ws, str(denied.relative_to(ws)))
    assert res_perm.exists is None
    assert res_perm.inaccessible is True
    assert res_perm.error is not None


def test_resolve_workspace_target_symlinks_os(tmp_path: Path) -> None:
    if not _can_create_symlink(tmp_path):
        pytest.skip("OS does not permit unprivileged symlink creation")

    ws = tmp_path / "ws"
    ws.mkdir()
    real_file = ws / "real.txt"
    real_file.write_text("hello", encoding="utf-8")

    # Valid internal symlink
    internal_link = ws / "internal.txt"
    os.symlink(real_file, internal_link)
    res_int = resolve_workspace_target(ws, "internal.txt")
    assert res_int.exists is True
    assert res_int.symlink_violation is False
    assert res_int.resolved_path == real_file.resolve()

    # Broken internal symlink
    broken_int = ws / "dangling.txt"
    os.symlink(ws / "does_not_exist.txt", broken_int)
    res_broken_int = resolve_workspace_target(ws, "dangling.txt")
    assert res_broken_int.exists is False
    assert res_broken_int.symlink_violation is False
    assert res_broken_int.is_broken_symlink is True
    assert res_broken_int.dangling_entry_exists is True

    # External symlink (existing target outside workspace)
    outside_file = tmp_path / "outside.txt"
    outside_file.write_text("secret", encoding="utf-8")
    ext_link = ws / "ext.txt"
    os.symlink(outside_file, ext_link)
    res_ext = resolve_workspace_target(ws, "ext.txt")
    assert res_ext.exists is None
    assert res_ext.symlink_violation is True
    assert res_ext.is_broken_symlink is False

    # Broken external symlink
    broken_ext = ws / "broken_ext.txt"
    os.symlink(tmp_path / "missing_outside.txt", broken_ext)
    res_broken_ext = resolve_workspace_target(ws, "broken_ext.txt")
    assert res_broken_ext.exists is None
    assert res_broken_ext.symlink_violation is True
    assert res_broken_ext.is_broken_symlink is True


def test_trace_and_report_models_serialization_and_summary_counts(tmp_path: Path) -> None:
    coverage = _sample_coverage()
    event = NormalizedEvent(
        event_id="evt-0001",
        event_type="tool_invocation",
        sequence_index=0,
        source_adapter="fixture",
        source_ref=SourceRef(
            source_type="stream_json",
            file="raw/stream_json.jsonl",
            offset_or_line=1,
            raw_type="tool_use",
        ),
        payload={"tool_name": "inspect_project", "arguments": {}},
        evidence_status="observed",
        field_evidence={"tool_name": "observed", "arguments": "observed"},
        provenance_meta=ProvenanceMeta(confidence="direct", correlation_status="direct"),
    )
    trace = NormalizedTrace(
        run_id="run-1",
        session_id="sess-1",
        adapter="fixture",
        evidence_coverage=coverage,
        provenance=ProvenanceInfo(
            capability_digest="a" * 64,
            contract_digest="b" * 64,
            artifact_digests={"dist/out.json": "c" * 64, "missing.txt": None},
        ),
        events=[event],
    )
    trace_roundtrip = NormalizedTrace.model_validate_json(trace.model_dump_json())
    assert trace_roundtrip.provenance.artifact_digests["missing.txt"] is None

    assertions = [
        AssertionResult(
            assertion_id="activation.required",
            category="activation",
            status="passed",
            evidence_status="observed",
            message="Activated",
            evidence_refs=[EvidenceRef(event_id="evt-0001", sequence_index=0)],
        ),
        AssertionResult(
            assertion_id="budgets.max_total_tokens",
            category="budget",
            status="inconclusive",
            evidence_status="unknown",
            message="Token usage unavailable",
        ),
        AssertionResult(
            assertion_id="tools.optional",
            category="tool_selection",
            status="skipped",
            evidence_status="absent",
            message="Skipped",
        ),
    ]
    counts = SummaryCounts.from_assertions(assertions)
    assert counts.passed == 1
    assert counts.failed == 0
    assert counts.inconclusive == 1
    assert counts.error == 0
    assert counts.skipped == 1

    report = EvaluationReport(
        run_id="run-1",
        timestamp_utc="2026-12-09T00:00:00Z",
        adapter="fixture",
        contract_digest="b" * 64,
        capability_digest="a" * 64,
        contract_summary=ContractSummary(capability_name="demo", scenario_id="demo-run"),
        overall_status="inconclusive",
        summary_counts=counts,
        evidence_coverage=coverage,
        assertions=assertions,
        artifacts=[
            ArtifactResult(
                path="dist/out.json",
                must_exist=True,
                exists=True,
                operation="created",
                sha256="c" * 64,
                size_bytes=12,
                status="passed",
                message="Artifact exists",
            )
        ],
    )
    report_roundtrip = EvaluationReport.model_validate_json(report.model_dump_json())
    assert report_roundtrip.overall_status == "inconclusive"

    outcome = RunOutcome(
        report=report,
        trace=trace,
        output_dir=tmp_path,
        workspace_root=None,
        exit_code=1,
    )
    assert outcome.exit_code == 1


def test_capability_config_name_validation() -> None:
    valid = CapabilityConfig(name="deploy_v1.0-alpha", entrypoint="SKILL.md")
    assert valid.name == "deploy_v1.0-alpha"

    for bad in ("../escape", "dir/skill", "dir\\skill", ".dot", "a..b", "C:skill", "a\x00b"):
        with pytest.raises(ValidationError):
            CapabilityConfig(name=bad, entrypoint="SKILL.md")
