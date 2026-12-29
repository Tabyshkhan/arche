"""Unit tests for Arche deterministic trace assertions."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from arche.contracts import load_contract_bytes
from arche.contracts.models import Contract
from arche.evaluator import (
    compute_overall_status,
    evaluate_assertions,
    evaluate_contract,
    filter_primary_events,
)
from arche.reports.models import AssertionResult
from arche.trace.models import (
    CategoriesCoverage,
    CategoryCoverageStatus,
    EvidenceCoverage,
    EvidenceStatus,
    NormalizedEvent,
    NormalizedTrace,
    ParsingStatus,
    ProvenanceInfo,
    ProvenanceMeta,
    SourceCaptureStatus,
    SourceCoverage,
    SourceRef,
    SourcesCoverage,
    WorkspaceSnapshot,
)


def _contract(yaml_body: str) -> Contract:
    contract, _ = load_contract_bytes(yaml_body.encode("utf-8"))
    return contract


def _coverage(
    *,
    sj_capture: SourceCaptureStatus = "captured",
    sj_parsing: ParsingStatus = "complete",
    otel_capture: SourceCaptureStatus = "captured",
    otel_parsing: ParsingStatus = "complete",
    activation: CategoryCoverageStatus = "complete",
    tool_invocation: CategoryCoverageStatus = "complete",
    tool_result: CategoryCoverageStatus = "complete",
    token_usage: CategoryCoverageStatus = "complete",
) -> EvidenceCoverage:
    return EvidenceCoverage(
        sources=SourcesCoverage(
            stream_json=SourceCoverage(file_capture=sj_capture, parsing=sj_parsing),
            otel_telemetry=SourceCoverage(file_capture=otel_capture, parsing=otel_parsing),
            workspace_fs=SourceCoverage(file_capture="captured", parsing="complete"),
        ),
        categories=CategoriesCoverage(
            activation=activation,
            tool_invocation=tool_invocation,
            tool_result=tool_result,
            token_usage=token_usage,
            approval_event="complete",
            artifact_event="complete",
        ),
    )


def _trace(
    events: list[NormalizedEvent],
    *,
    coverage: EvidenceCoverage | None = None,
) -> NormalizedTrace:
    return NormalizedTrace(
        run_id="run-test-1",
        session_id="sess-1",
        adapter="fixture",
        evidence_coverage=coverage or _coverage(),
        provenance=ProvenanceInfo(
            capability_digest="a" * 64,
            contract_digest="b" * 64,
        ),
        events=events,
    )


def _event(
    idx: int,
    event_type: Any,
    payload: dict[str, Any],
    *,
    source_type: Any = "stream_json",
    correlation_status: Any = "direct",
    confidence: Any = "direct",
    ordering_reliable: bool = True,
    truncated: bool = False,
    evidence_status: EvidenceStatus = "observed",
    field_evidence: dict[str, EvidenceStatus] | None = None,
    tool_call_id: str | None = None,
    parent_id: str | None = None,
    capability_name: str | None = None,
) -> NormalizedEvent:
    return NormalizedEvent(
        event_id=f"evt-{idx + 1:04d}",
        event_type=event_type,
        sequence_index=idx,
        source_adapter="fixture",
        source_ref=SourceRef(
            source_type=source_type,
            file="raw/stream_json.jsonl" if source_type == "stream_json" else "raw/telemetry.log",
            offset_or_line=idx + 1,
            raw_type=str(event_type),
        ),
        payload=payload,
        evidence_status=evidence_status,
        field_evidence=field_evidence or {},
        provenance_meta=ProvenanceMeta(
            confidence=confidence,
            correlation_status=correlation_status,
            ordering_reliable=ordering_reliable,
            truncated=truncated,
        ),
        tool_call_id=tool_call_id,
        parent_id=parent_id,
        capability_name=capability_name,
    )


def _by_id(results: list[Any]) -> dict[str, Any]:
    return {r.assertion_id: r for r in results}


def test_activation_modes_and_epistemic_states() -> None:
    req_contract = _contract(
        """\
contract_version: "0.1"
capability: { name: deploy-skill, entrypoint: SKILL.md }
scenario: { id: act-req, prompt: "go" }
expectations:
  activation: { mode: required }
"""
    )
    # 1. Observed success
    ev_ok = _event(
        0,
        "capability_activation",
        {"skill_name": "deploy-skill", "success": True},
        capability_name="deploy-skill",
        field_evidence={"skill_name": "observed", "success": "observed"},
    )
    res = _by_id(evaluate_assertions(req_contract, _trace([ev_ok])))
    assert res["activation.required"].status == "passed"

    # 2. Observed failure -> failed
    ev_fail = _event(
        0,
        "capability_activation",
        {"skill_name": "deploy-skill", "success": False, "error": "denied"},
        capability_name="deploy-skill",
        field_evidence={"skill_name": "observed", "success": "observed"},
    )
    res = _by_id(evaluate_assertions(req_contract, _trace([ev_fail])))
    assert res["activation.required"].status == "failed"

    # 3. Retry failure then success -> passed
    ev_retry_ok = _event(
        1,
        "capability_activation",
        {"skill_name": "deploy-skill", "success": True},
        capability_name="deploy-skill",
        field_evidence={"skill_name": "observed", "success": "observed"},
    )
    res = _by_id(evaluate_assertions(req_contract, _trace([ev_fail, ev_retry_ok])))
    assert res["activation.required"].status == "passed"

    # 4. Unknown success -> inconclusive
    ev_unk = _event(
        0,
        "capability_activation",
        {"skill_name": "deploy-skill", "success": None},
        capability_name="deploy-skill",
        field_evidence={"skill_name": "observed", "success": "unknown"},
    )
    res = _by_id(evaluate_assertions(req_contract, _trace([ev_unk])))
    assert res["activation.required"].status == "inconclusive"

    # 5. Absent on complete -> failed; absent on partial -> inconclusive
    assert _by_id(evaluate_assertions(req_contract, _trace([])))["activation.required"].status == "failed"
    partial_cov = _coverage(activation="partial")
    assert (
        _by_id(evaluate_assertions(req_contract, _trace([], coverage=partial_cov)))[
            "activation.required"
        ].status
        == "inconclusive"
    )

    # 6. Prohibited mode
    proh_contract = _contract(
        """\
contract_version: "0.1"
capability: { name: deploy-skill, entrypoint: SKILL.md }
scenario: { id: act-proh, prompt: "go" }
expectations:
  activation: { mode: prohibited, skill_name: custom-skill }
"""
    )
    ev_custom_fail = _event(
        0,
        "capability_activation",
        {"skill_name": "custom-skill", "success": False},
        capability_name="custom-skill",
        field_evidence={"skill_name": "observed", "success": "observed"},
    )
    assert _by_id(evaluate_assertions(proh_contract, _trace([ev_custom_fail])))["activation.prohibited"].status == "failed"
    assert _by_id(evaluate_assertions(proh_contract, _trace([])))["activation.prohibited"].status == "passed"
    assert (
        _by_id(evaluate_assertions(proh_contract, _trace([], coverage=partial_cov)))[
            "activation.prohibited"
        ].status
        == "inconclusive"
    )

    # 7. Optional mode -> skipped
    opt_contract = _contract(
        """\
contract_version: "0.1"
capability: { name: deploy-skill, entrypoint: SKILL.md }
scenario: { id: act-opt, prompt: "go" }
expectations:
  activation: { mode: optional }
"""
    )
    assert _by_id(evaluate_assertions(opt_contract, _trace([])))["activation.optional"].status == "skipped"


def test_primary_source_filtering_prevents_double_counting() -> None:
    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: primary-filter, prompt: "go" }
expectations:
  tools:
    required: [inspect_project]
    call_counts:
      inspect_project: { min: 1, max: 1 }
    ordering:
      - type: sequence
        steps: [inspect_project, run_tests]
        allow_interleaved: false
  budgets:
    max_tool_calls: 2
"""
    )
    events = [
        _event(
            0,
            "tool_invocation",
            {"tool_name": "inspect_project", "arguments": {}},
            tool_call_id="c1",
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
        _event(
            1,
            "tool_result",
            {"tool_name": "inspect_project", "status": "success"},
            tool_call_id="c1",
            parent_id="evt-0001",
        ),
        # Uncorrelated OTel duplicate of inspect_project should be ignored!
        _event(
            2,
            "tool_invocation",
            {"tool_name": "inspect_project", "arguments": {}},
            source_type="otel",
            correlation_status="uncorrelated",
            confidence="uncorrelated",
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
        _event(
            3,
            "tool_invocation",
            {"tool_name": "run_tests", "arguments": {}},
            tool_call_id="c2",
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
        _event(
            4,
            "tool_result",
            {"tool_name": "run_tests", "status": "success"},
            tool_call_id="c2",
            parent_id="evt-0004",
        ),
    ]
    trace = _trace(events)
    assert len(filter_primary_events(trace)) == 4
    res = _by_id(evaluate_assertions(contract, trace))
    assert res["tools.required.inspect_project"].status == "passed"
    assert res["tools.call_counts.inspect_project"].status == "passed"
    assert res["tools.ordering[0]"].status == "passed"
    assert res["budgets.max_tool_calls"].status == "passed"

    # When stream_json is missing, OTel fallback events ARE evaluated
    otel_cov = _coverage(sj_capture="missing", sj_parsing="failed")
    otel_only = [
        _event(
            0,
            "tool_invocation",
            {"tool_name": "inspect_project", "arguments": {}},
            source_type="otel",
            correlation_status="none",
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
        _event(
            1,
            "tool_result",
            {"tool_name": "inspect_project", "status": "success"},
            source_type="otel",
            correlation_status="none",
            parent_id="evt-0001",
        ),
        _event(
            2,
            "tool_invocation",
            {"tool_name": "run_tests", "arguments": {}},
            source_type="otel",
            correlation_status="none",
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
    ]
    res_otel = _by_id(evaluate_assertions(contract, _trace(otel_only, coverage=otel_cov)))
    assert res_otel["tools.required.inspect_project"].status == "passed"
    assert res_otel["tools.ordering[0]"].status == "passed"


def test_required_prohibited_strict_allowlist_and_call_counts() -> None:
    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: tools-check, prompt: "go" }
expectations:
  tools:
    required: [build_artifact, deploy_service]
    prohibited: [delete_db]
    optional: [inspect_project]
    strict_allowlist: true
    call_counts:
      build_artifact: { min: 1, max: 2, allow_failed: true }
      deploy_service: { min: 1, max: 1 }
"""
    )
    events = [
        _event(0, "tool_invocation", {"tool_name": "activate_skill", "arguments": {"name": "demo"}}, tool_call_id="c0", field_evidence={"tool_name": "observed", "arguments": "observed"}),
        _event(1, "tool_invocation", {"tool_name": "build_artifact", "arguments": {}}, tool_call_id="c1", field_evidence={"tool_name": "observed", "arguments": "observed"}),
        _event(2, "tool_failure", {"tool_name": "build_artifact", "status": "error", "error": "boom"}, tool_call_id="c1", parent_id="evt-0002"),
        _event(3, "tool_invocation", {"tool_name": "deploy_service", "arguments": {}}, tool_call_id="c2", field_evidence={"tool_name": "observed", "arguments": "observed"}),
        _event(4, "tool_result", {"tool_name": "deploy_service", "status": "success"}, tool_call_id="c2", parent_id="evt-0004"),
    ]
    res = _by_id(evaluate_assertions(contract, _trace(events)))
    assert res["tools.required.build_artifact"].status == "passed"  # allow_failed=True
    assert res["tools.required.deploy_service"].status == "passed"
    assert res["tools.prohibited"].status == "passed"
    assert res["tools.strict_allowlist"].status == "passed"
    assert res["tools.call_counts.build_artifact"].status == "passed"
    assert res["tools.call_counts.deploy_service"].status == "passed"

    # Partial stream: prohibited or disallowed tool STILL fails!
    partial_cov = _coverage(tool_invocation="partial", tool_result="partial")
    bad_events = [
        *events,
        _event(5, "tool_invocation", {"tool_name": "delete_db", "arguments": {}}, tool_call_id="c3", field_evidence={"tool_name": "observed", "arguments": "observed"}),
        _event(6, "tool_invocation", {"tool_name": "deploy_service", "arguments": {}}, tool_call_id="c4", field_evidence={"tool_name": "observed", "arguments": "observed"}),
        _event(7, "tool_result", {"tool_name": "deploy_service", "status": "success"}, tool_call_id="c4", parent_id="evt-0007"),
    ]
    res_bad = _by_id(evaluate_assertions(contract, _trace(bad_events, coverage=partial_cov)))
    assert res_bad["tools.prohibited"].status == "failed"
    assert res_bad["tools.strict_allowlist"].status == "failed"
    assert res_bad["tools.call_counts.deploy_service"].status == "failed"  # 2 > max 1 even on partial

    # Unconfirmed result on deploy_service when allow_failed=False -> inconclusive
    unconf_events = [
        _event(0, "tool_invocation", {"tool_name": "deploy_service", "arguments": {}}, tool_call_id="c2", field_evidence={"tool_name": "observed", "arguments": "observed"}),
    ]
    res_unconf = _by_id(evaluate_assertions(contract, _trace(unconf_events)))
    assert res_unconf["tools.required.deploy_service"].status == "inconclusive"
    assert res_unconf["tools.call_counts.deploy_service"].status == "inconclusive"
    assert res_unconf["tools.prohibited"].status == "passed"

    # Required tool failed all invocations on complete coverage -> failed
    failed_only = [
        _event(0, "tool_invocation", {"tool_name": "deploy_service", "arguments": {}}, tool_call_id="c2", field_evidence={"tool_name": "observed", "arguments": "observed"}),
        _event(1, "tool_failure", {"tool_name": "deploy_service", "status": "error"}, tool_call_id="c2", parent_id="evt-0001"),
    ]
    res_fail = _by_id(evaluate_assertions(contract, _trace(failed_only)))
    assert res_fail["tools.required.deploy_service"].status == "failed"
    assert res_fail["tools.call_counts.deploy_service"].status == "failed"


def test_tool_arguments_operators_bool_safety_scopes_and_redaction() -> None:
    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: args-check, prompt: "go" }
expectations:
  tools:
    arguments:
      t_all:
        match_mode: exact
        applies_to: all_calls
        fields:
          count: { type: integer, min: 1, max: 5 }
          flag: { type: boolean, equals: false }
          tags: { type: array, contains: "1" }
          tag: { type: string, pattern: "^v[0-9]+$", required: false }
          nothing: { equals: null, required: false }
        json_schema:
          type: object
          properties:
            count: { type: integer }
      t_any:
        applies_to: any_call
        fields:
          env: { enum: [staging, 1] }
      t_last:
        applies_to: last_successful_call
        fields:
          env: { equals: staging }
"""
    )

    # Passing trace
    events_ok = [
        _event(
            0,
            "tool_invocation",
            {"tool_name": "t_all", "arguments": {"count": 2, "flag": False, "tags": ["1", "a"], "nothing": None}},
            tool_call_id="a1",
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
        _event(1, "tool_invocation", {"tool_name": "t_any", "arguments": {"env": "bad"}}, tool_call_id="a2", field_evidence={"tool_name": "observed", "arguments": "observed"}),
        _event(2, "tool_invocation", {"tool_name": "t_any", "arguments": {"env": 1}}, tool_call_id="a3", field_evidence={"tool_name": "observed", "arguments": "observed"}),
        _event(3, "tool_invocation", {"tool_name": "t_last", "arguments": {"env": "dev"}}, tool_call_id="a4", field_evidence={"tool_name": "observed", "arguments": "observed"}),
        _event(4, "tool_result", {"tool_name": "t_last", "status": "success"}, tool_call_id="a4", parent_id="evt-0004"),
        _event(5, "tool_invocation", {"tool_name": "t_last", "arguments": {"env": "staging"}}, tool_call_id="a5", field_evidence={"tool_name": "observed", "arguments": "observed"}),
        _event(6, "tool_result", {"tool_name": "t_last", "status": "success"}, tool_call_id="a5", parent_id="evt-0006"),
        # Later failed call must NOT be selected by last_successful_call
        _event(7, "tool_invocation", {"tool_name": "t_last", "arguments": {"env": "prod"}}, tool_call_id="a6", field_evidence={"tool_name": "observed", "arguments": "observed"}),
        _event(8, "tool_failure", {"tool_name": "t_last", "status": "error"}, tool_call_id="a6", parent_id="evt-0008"),
    ]
    res = _by_id(evaluate_assertions(contract, _trace(events_ok)))
    assert res["tools.arguments.t_all"].status == "passed"
    assert res["tools.arguments.t_any"].status == "passed"
    assert res["tools.arguments.t_last"].status == "passed"

    # Python bool must NEVER match int/number/enum(1)/equals(0)
    events_bool_trap = [
        _event(
            0,
            "tool_invocation",
            {"tool_name": "t_all", "arguments": {"count": True, "flag": 0, "tags": [1]}},
            tool_call_id="b1",
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
        _event(
            1,
            "tool_invocation",
            {"tool_name": "t_any", "arguments": {"env": True}},
            tool_call_id="b2",
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
    ]
    res_bool = _by_id(evaluate_assertions(contract, _trace(events_bool_trap)))
    assert res_bool["tools.arguments.t_all"].status == "failed"
    assert res_bool["tools.arguments.t_any"].status == "failed"
    assert res_bool["tools.arguments.t_last"].status == "failed"  # 0 successful calls on complete stream

    # Zero calls on complete stream: all_calls -> skipped, any_call -> failed
    res_zero = _by_id(evaluate_assertions(contract, _trace([])))
    assert res_zero["tools.arguments.t_all"].status == "skipped"
    assert res_zero["tools.arguments.t_any"].status == "failed"
    assert res_zero["tools.arguments.t_last"].status == "failed"

    # Mixed redacted + verified violation in all_calls -> failed; redacted only -> inconclusive
    events_redacted_and_bad = [
        _event(
            0,
            "tool_invocation",
            {"tool_name": "t_all", "arguments": {"count": "[REDACTED]", "flag": False, "tags": ["1"]}},
            tool_call_id="r1",
            field_evidence={"tool_name": "observed", "arguments": "redacted"},
        ),
        _event(
            1,
            "tool_invocation",
            {"tool_name": "t_all", "arguments": {"count": 2, "flag": False, "tags": ["1"], "extra": 1}},
            tool_call_id="r2",
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
    ]
    assert _by_id(evaluate_assertions(contract, _trace(events_redacted_and_bad)))["tools.arguments.t_all"].status == "failed"
    assert _by_id(evaluate_assertions(contract, _trace([events_redacted_and_bad[0]])))["tools.arguments.t_all"].status == "inconclusive"


def test_ordering_rules_before_after_sequence_any_of() -> None:
    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: order-check, prompt: "go" }
expectations:
  tools:
    ordering:
      - type: before
        first: a
        second: b
        strict: true
      - type: after
        first: c
        second: b
        strict: false
      - type: sequence
        steps: [a, b]
        allow_interleaved: false
      - type: any_of
        paths:
          - [a, b, c]
          - [c, b, a]
        allow_interleaved: true
"""
    )
    ok_events = [
        _event(0, "tool_invocation", {"tool_name": "a"}, field_evidence={"tool_name": "observed"}),
        _event(1, "tool_result", {"tool_name": "a", "status": "success"}),  # non-invocation ignored for adjacency!
        _event(2, "tool_invocation", {"tool_name": "b"}, field_evidence={"tool_name": "observed"}),
        _event(3, "tool_invocation", {"tool_name": "c"}, field_evidence={"tool_name": "observed"}),
    ]
    res_ok = _by_id(evaluate_assertions(contract, _trace(ok_events)))
    assert res_ok["tools.ordering[0]"].status == "passed"
    assert res_ok["tools.ordering[1]"].status == "passed"
    assert res_ok["tools.ordering[2]"].status == "passed"
    assert res_ok["tools.ordering[3]"].status == "passed"

    # Interleaved call breaks allow_interleaved=False
    interleaved = [
        _event(0, "tool_invocation", {"tool_name": "a"}, field_evidence={"tool_name": "observed"}),
        _event(1, "tool_invocation", {"tool_name": "x"}, field_evidence={"tool_name": "observed"}),
        _event(2, "tool_invocation", {"tool_name": "b"}, field_evidence={"tool_name": "observed"}),
        _event(3, "tool_invocation", {"tool_name": "c"}, field_evidence={"tool_name": "observed"}),
    ]
    res_inter = _by_id(evaluate_assertions(contract, _trace(interleaved)))
    assert res_inter["tools.ordering[2]"].status == "failed"
    assert res_inter["tools.ordering[3]"].status == "passed"

    # Unreliable ordering -> inconclusive
    unreliable = [
        _event(0, "tool_invocation", {"tool_name": "a"}, ordering_reliable=False, field_evidence={"tool_name": "observed"}),
        _event(1, "tool_invocation", {"tool_name": "b"}, ordering_reliable=False, field_evidence={"tool_name": "observed"}),
        _event(2, "tool_invocation", {"tool_name": "c"}, ordering_reliable=False, field_evidence={"tool_name": "observed"}),
    ]
    res_unrel = _by_id(evaluate_assertions(contract, _trace(unreliable)))
    for i in range(4):
        assert res_unrel[f"tools.ordering[{i}]"].status == "inconclusive"

    # Partial stream with violation vs missing step
    partial_cov = _coverage(tool_invocation="partial")
    partial_bad = [
        _event(0, "tool_invocation", {"tool_name": "b"}, field_evidence={"tool_name": "observed"}),
        _event(1, "tool_invocation", {"tool_name": "a"}, field_evidence={"tool_name": "observed"}),
    ]
    res_pbad = _by_id(evaluate_assertions(contract, _trace(partial_bad, coverage=partial_cov)))
    assert res_pbad["tools.ordering[0]"].status == "failed"  # strict before violated
    assert res_pbad["tools.ordering[1]"].status == "inconclusive"  # c missing on partial
    assert res_pbad["tools.ordering[2]"].status == "failed"  # a & b both present, wrong order
    assert res_pbad["tools.ordering[3]"].status == "inconclusive"  # c missing in both paths


def test_budgets_tool_calls_tokens_duration_and_redaction() -> None:
    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: budgets-check, prompt: "go" }
expectations:
  tools:
    arguments:
      send:
        fields:
          key: { equals: "expected" }
  budgets:
    max_tool_calls: 1
    count_activation: false
    max_total_tokens: 100
    max_duration_seconds: 2.5
"""
    )
    # 1. Stream-json tokens + excluded activate_skill + duration + secret redaction
    events = [
        _event(0, "tool_invocation", {"tool_name": "activate_skill"}, field_evidence={"tool_name": "observed"}),
        _event(
            1,
            "tool_invocation",
            {"tool_name": "send", "arguments": {"key": "AIzaSyD1234567890abcdefghijklmno"}},
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
        _event(
            2,
            "token_usage",
            {"total_tokens": 90},
            source_type="stream_json",
            field_evidence={"total_tokens": "observed"},
        ),
        _event(
            3,
            "execution_timing",
            {"scope": "run", "duration_ms": 1500.0},
            source_type="runner",
            correlation_status="none",
        ),
    ]
    res = _by_id(evaluate_assertions(contract, _trace(events)))
    assert res["budgets.max_tool_calls"].status == "passed"
    assert res["budgets.max_total_tokens"].status == "passed"
    assert res["budgets.max_duration_seconds"].status == "passed"
    # Secret in actual/message must be redacted!
    assert "AIzaSyD1234567890abcdefghijklmno" not in (res["tools.arguments.send"].actual or "")
    assert "AIzaSyD1234567890abcdefghijklmno" not in res["tools.arguments.send"].message

    # 2. Partial OTel sum already > max_total_tokens -> failed!
    partial_otel_cov = _coverage(
        otel_capture="truncated",
        otel_parsing="partial",
        token_usage="partial",
    )
    otel_over_events = [
        _event(0, "token_usage", {"total_tokens": 60}, source_type="otel", field_evidence={"total_tokens": "observed"}),
        _event(1, "token_usage", {"total_tokens": 55}, source_type="otel", field_evidence={"total_tokens": "observed"}),
        _event(2, "execution_timing", {"scope": "run", "duration_ms": 3000.0}, source_type="runner"),
    ]
    res_over = _by_id(evaluate_assertions(contract, _trace(otel_over_events, coverage=partial_otel_cov)))
    assert res_over["budgets.max_total_tokens"].status == "failed"
    assert res_over["budgets.max_duration_seconds"].status == "failed"

    # 3. Partial OTel sum <= max_total_tokens -> inconclusive!
    res_under_partial = _by_id(
        evaluate_assertions(contract, _trace([otel_over_events[0]], coverage=partial_otel_cov))
    )
    assert res_under_partial["budgets.max_total_tokens"].status == "inconclusive"

    # 4. Missing token telemetry -> inconclusive (never passed, never 0)
    res_missing_tokens = _by_id(evaluate_assertions(contract, _trace([])))
    assert res_missing_tokens["budgets.max_total_tokens"].status == "inconclusive"
    assert res_missing_tokens["budgets.max_duration_seconds"].status == "inconclusive"


def test_evaluate_contract_overall_status_precedence(tmp_path: Path) -> None:
    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: engine-check, prompt: "go" }
expectations:
  activation: { mode: optional }
  budgets:
    max_total_tokens: 100
"""
    )
    report_inc = evaluate_contract(
        contract,
        _trace([]),
        WorkspaceSnapshot(),
        tmp_path,
        timestamp_utc="2026-12-09T00:00:00Z",
    )
    assert report_inc.overall_status == "inconclusive"
    assert report_inc.summary_counts.skipped == 1
    assert report_inc.summary_counts.inconclusive == 1

    # Verify full 5-state precedence: error > failed > inconclusive > passed (skipped ignored)
    def _res(status: Any) -> AssertionResult:
        return AssertionResult(
            assertion_id=f"a.{status}",
            category="activation",
            status=status,
            evidence_status="observed",
            message=status,
        )

    assert compute_overall_status([_res("skipped"), _res("passed")]) == "passed"
    assert compute_overall_status([_res("passed"), _res("inconclusive")]) == "inconclusive"
    assert compute_overall_status([_res("inconclusive"), _res("failed")]) == "failed"
    assert compute_overall_status([_res("failed"), _res("error")]) == "error"


def test_engine_redacts_contract_summary_metadata(tmp_path: Path) -> None:
    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: meta-redact, prompt: "go" }
metadata:
  owner: team-platform
  api_key: plain-metadata-secret
  note: "Bearer sk-proj-1234567890abcdef1234"
  nested:
    token: nested-token-secret
expectations:
  activation: { mode: optional }
"""
    )
    report = evaluate_contract(
        contract,
        _trace([]),
        WorkspaceSnapshot(),
        tmp_path,
        timestamp_utc="2026-12-09T00:00:00Z",
    )
    meta = report.contract_summary.metadata
    assert meta["owner"] == "team-platform"
    assert meta["api_key"] == "[REDACTED]"
    assert "sk-proj-1234567890abcdef1234" not in meta["note"]
    assert "[REDACTED]" in meta["note"]
    assert meta["nested"]["token"] == "[REDACTED]"


def test_assertions_sensitive_keys_non_finite_floats_and_empty_args() -> None:
    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: edge-cases, prompt: "go" }
expectations:
  tools:
    arguments:
      auth_tool:
        fields:
          token: { type: string, equals: expected-token-value }
          ratio: { type: number, min: 0, max: 10 }
      zero_all:
        applies_to: all_calls
        fields:
          x: { type: string }
      zero_any:
        applies_to: any_call
        fields:
          x: { type: string }
      empty_args_tool:
        fields:
          opt: { type: string, required: false }
  budgets:
    max_duration_seconds: 5.0
"""
    )
    events = [
        _event(
            0,
            "tool_invocation",
            {
                "tool_name": "auth_tool",
                "arguments": {"token": "plain-unpatterned-secret", "ratio": float("nan")},
            },
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
        _event(
            1,
            "tool_invocation",
            {"tool_name": "empty_args_tool", "arguments": None},
            field_evidence={"tool_name": "observed", "arguments": "absent"},
        ),
        _event(
            2,
            "execution_timing",
            {"scope": "run", "duration_ms": float("inf")},
            source_type="runner",
            correlation_status="none",
        ),
    ]
    res = _by_id(evaluate_assertions(contract, _trace(events)))
    auth_res = res["tools.arguments.auth_tool"]
    assert auth_res.status == "failed"
    assert "plain-unpatterned-secret" not in auth_res.message
    assert "plain-unpatterned-secret" not in (auth_res.actual or "")
    assert "[REDACTED]" in auth_res.message
    assert "[REDACTED]" in (auth_res.actual or "")
    assert "auth_tool" in (auth_res.expected or "")

    assert res["tools.arguments.empty_args_tool"].status == "passed"
    assert res["budgets.max_duration_seconds"].status == "inconclusive"

    # Zero calls on incomplete stream -> inconclusive for all_calls and any_call
    partial_cov = _coverage(tool_invocation="partial")
    res_partial = _by_id(evaluate_assertions(contract, _trace([], coverage=partial_cov)))
    assert res_partial["tools.arguments.zero_all"].status == "inconclusive"
    assert res_partial["tools.arguments.zero_any"].status == "inconclusive"


def test_ordering_after_and_strict_and_any_of_non_interleaved() -> None:
    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: order-edge, prompt: "go" }
expectations:
  tools:
    ordering:
      - type: after
        first: c
        second: b
        strict: false
      - type: after
        first: c
        second: b
        strict: true
      - type: before
        first: a
        second: b
        strict: true
      - type: any_of
        paths:
          - [a, b]
          - [b, c]
        allow_interleaved: false
"""
    )

    # 1. Passing strict before (multi-call a before b), strict after (all c after all b), contiguous any_of
    pass_events = [
        _event(0, "tool_invocation", {"tool_name": "a"}, field_evidence={"tool_name": "observed"}),
        _event(1, "tool_invocation", {"tool_name": "a"}, field_evidence={"tool_name": "observed"}),
        _event(2, "tool_invocation", {"tool_name": "b"}, field_evidence={"tool_name": "observed"}),
        _event(3, "tool_invocation", {"tool_name": "c"}, field_evidence={"tool_name": "observed"}),
    ]
    res_pass = _by_id(evaluate_assertions(contract, _trace(pass_events)))
    for i in range(4):
        assert res_pass[f"tools.ordering[{i}]"].status == "passed"

    # 2. Strict before fails on second 'a' after 'b'; strict after fails on 'c' before 'b';
    #    non-interleaved any_of fails when 'x' interleaves [a, b] and [b, c]
    fail_events = [
        _event(0, "tool_invocation", {"tool_name": "c"}, field_evidence={"tool_name": "observed"}),
        _event(1, "tool_invocation", {"tool_name": "a"}, field_evidence={"tool_name": "observed"}),
        _event(2, "tool_invocation", {"tool_name": "x"}, field_evidence={"tool_name": "observed"}),
        _event(3, "tool_invocation", {"tool_name": "b"}, field_evidence={"tool_name": "observed"}),
        _event(4, "tool_invocation", {"tool_name": "a"}, field_evidence={"tool_name": "observed"}),
        _event(5, "tool_invocation", {"tool_name": "x"}, field_evidence={"tool_name": "observed"}),
        _event(6, "tool_invocation", {"tool_name": "c"}, field_evidence={"tool_name": "observed"}),
    ]
    res_fail = _by_id(evaluate_assertions(contract, _trace(fail_events)))
    assert res_fail["tools.ordering[0]"].status == "passed"  # max(c)=6 > min(b)=3
    assert res_fail["tools.ordering[1]"].status == "failed"  # strict after: min(c)=0 <= max(b)=3
    assert res_fail["tools.ordering[2]"].status == "failed"  # strict before: max(a)=4 >= min(b)=3
    assert res_fail["tools.ordering[3]"].status == "failed"  # no contiguous [a,b] or [b,c]

    # Non-strict after fails when c only appears before b on complete stream
    after_fail_events = [
        _event(0, "tool_invocation", {"tool_name": "c"}, field_evidence={"tool_name": "observed"}),
        _event(1, "tool_invocation", {"tool_name": "b"}, field_evidence={"tool_name": "observed"}),
    ]
    res_after_fail = _by_id(evaluate_assertions(contract, _trace(after_fail_events)))
    assert res_after_fail["tools.ordering[0]"].status == "failed"

    # 3. Partial stream behavior:
    #    - strict rules that currently look valid cannot be proven complete -> inconclusive
    #    - after(strict=False) with c before b -> inconclusive (later c could still be missing)
    #    - any_of where all candidate paths have all steps observed yet failed -> failed
    partial_cov = _coverage(tool_invocation="partial")
    partial_ok_so_far = [
        _event(0, "tool_invocation", {"tool_name": "a"}, field_evidence={"tool_name": "observed"}),
        _event(1, "tool_invocation", {"tool_name": "b"}, field_evidence={"tool_name": "observed"}),
        _event(2, "tool_invocation", {"tool_name": "c"}, field_evidence={"tool_name": "observed"}),
    ]
    res_p_ok = _by_id(evaluate_assertions(contract, _trace(partial_ok_so_far, coverage=partial_cov)))
    assert res_p_ok["tools.ordering[0]"].status == "passed"
    assert res_p_ok["tools.ordering[1]"].status == "inconclusive"
    assert res_p_ok["tools.ordering[2]"].status == "inconclusive"
    assert res_p_ok["tools.ordering[3]"].status == "passed"

    partial_interleaved = [
        _event(0, "tool_invocation", {"tool_name": "c"}, field_evidence={"tool_name": "observed"}),
        _event(1, "tool_invocation", {"tool_name": "b"}, field_evidence={"tool_name": "observed"}),
        _event(2, "tool_invocation", {"tool_name": "x"}, field_evidence={"tool_name": "observed"}),
        _event(3, "tool_invocation", {"tool_name": "a"}, field_evidence={"tool_name": "observed"}),
    ]
    res_p_inter = _by_id(
        evaluate_assertions(contract, _trace(partial_interleaved, coverage=partial_cov))
    )
    assert res_p_inter["tools.ordering[0]"].status == "inconclusive"
    assert res_p_inter["tools.ordering[3]"].status == "failed"  # all steps {a,b,c} observed


def test_budgets_count_activation_and_partial_tool_calls() -> None:
    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: budget-act, prompt: "go" }
expectations:
  budgets:
    max_tool_calls: 2
    count_activation: true
"""
    )
    events_at_limit = [
        _event(0, "tool_invocation", {"tool_name": "activate_skill"}, field_evidence={"tool_name": "observed"}),
        _event(1, "tool_invocation", {"tool_name": "inspect_project"}, field_evidence={"tool_name": "observed"}),
    ]
    assert _by_id(evaluate_assertions(contract, _trace(events_at_limit)))["budgets.max_tool_calls"].status == "passed"

    events_over = [
        *events_at_limit,
        _event(2, "tool_invocation", {"tool_name": "run_tests"}, field_evidence={"tool_name": "observed"}),
    ]
    assert _by_id(evaluate_assertions(contract, _trace(events_over)))["budgets.max_tool_calls"].status == "failed"

    partial_cov = _coverage(tool_invocation="partial")
    res_partial = _by_id(
        evaluate_assertions(contract, _trace(events_at_limit, coverage=partial_cov))
    )
    assert res_partial["budgets.max_tool_calls"].status == "inconclusive"


def test_arg_rules_string_contains_numeric_bounds_and_uncertain_schema() -> None:
    contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: args-edge, prompt: "go" }
expectations:
  tools:
    optional: [opt_count]
    call_counts:
      opt_count: { min: 0, max: 1 }
    arguments:
      str_tool:
        applies_to: all_calls
        fields:
          note: { type: string, contains: "staging" }
          score: { type: number, min: 1.0, max: 5.0 }
      schema_tool:
        applies_to: all_calls
        json_schema:
          type: object
          properties:
            count: { type: integer }
          required: [count]
      any_uncertain:
        applies_to: any_call
        fields:
          env: { equals: staging }
      last_unreliable:
        applies_to: last_successful_call
        fields:
          env: { equals: staging }
"""
    )

    # Passing string contains & bounds, plus optional min=0 count=0 on complete stream
    ok_events = [
        _event(
            0,
            "tool_invocation",
            {"tool_name": "str_tool", "arguments": {"note": "deploy-staging-v1", "score": 3.5}},
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
    ]
    res_ok = _by_id(evaluate_assertions(contract, _trace(ok_events)))
    assert res_ok["tools.arguments.str_tool"].status == "passed"
    assert res_ok["tools.call_counts.opt_count"].status == "passed"

    # String contains mismatch, < min, > max, and contains on incompatible type
    for bad_args in (
        {"note": "deploy-prod", "score": 3.0},
        {"note": "staging", "score": 0.5},
        {"note": "staging", "score": 5.5},
    ):
        bad_ev = [
            _event(
                0,
                "tool_invocation",
                {"tool_name": "str_tool", "arguments": bad_args},
                field_evidence={"tool_name": "observed", "arguments": "observed"},
            )
        ]
        assert _by_id(evaluate_assertions(contract, _trace(bad_ev)))["tools.arguments.str_tool"].status == "failed"

    # Incompatible type for contains (int instead of str/list)
    bad_type_contract = _contract(
        """\
contract_version: "0.1"
capability: { name: demo, entrypoint: SKILL.md }
scenario: { id: contains-int, prompt: "go" }
expectations:
  tools:
    arguments:
      t:
        fields:
          x: { contains: "a" }
"""
    )
    bad_type_ev = [
        _event(
            0,
            "tool_invocation",
            {"tool_name": "t", "arguments": {"x": 42}},
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        )
    ]
    assert _by_id(evaluate_assertions(bad_type_contract, _trace(bad_type_ev)))["tools.arguments.t"].status == "failed"

    # json_schema uncertainty on redacted, truncated, and unknown payloads
    schema_uncertain_cases: list[tuple[dict[str, Any], EvidenceStatus, bool]] = [
        ({"count": "[REDACTED]"}, "redacted", False),
        ({}, "observed", True),
        ({"other": 1}, "unknown", False),
    ]
    for ev_args, arg_ev, trunc in schema_uncertain_cases:
        unc_ev = [
            _event(
                0,
                "tool_invocation",
                {"tool_name": "schema_tool", "arguments": ev_args},
                field_evidence={"tool_name": "observed", "arguments": arg_ev},
                truncated=trunc,
            )
        ]
        assert (
            _by_id(evaluate_assertions(contract, _trace(unc_ev)))["tools.arguments.schema_tool"].status
            == "inconclusive"
        )

    # any_call inconclusive when arguments are unknown; last_successful_call inconclusive on unreliable order
    uncertain_multi = [
        _event(
            0,
            "tool_invocation",
            {"tool_name": "any_uncertain", "arguments": {"env": "[REDACTED]"}},
            field_evidence={"tool_name": "observed", "arguments": "redacted"},
        ),
        _event(
            1,
            "tool_invocation",
            {"tool_name": "last_unreliable", "arguments": {"env": "dev"}},
            tool_call_id="u1",
            ordering_reliable=False,
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
        _event(
            2,
            "tool_result",
            {"tool_name": "last_unreliable", "status": "success"},
            tool_call_id="u1",
            parent_id="evt-0002",
        ),
        _event(
            3,
            "tool_invocation",
            {"tool_name": "last_unreliable", "arguments": {"env": "staging"}},
            tool_call_id="u2",
            ordering_reliable=False,
            field_evidence={"tool_name": "observed", "arguments": "observed"},
        ),
        _event(
            4,
            "tool_result",
            {"tool_name": "last_unreliable", "status": "success"},
            tool_call_id="u2",
            parent_id="evt-0004",
        ),
    ]
    partial_cov = _coverage(tool_invocation="partial")
    res_unc = _by_id(evaluate_assertions(contract, _trace(uncertain_multi, coverage=partial_cov)))
    assert res_unc["tools.arguments.any_uncertain"].status == "inconclusive"
    assert res_unc["tools.arguments.last_unreliable"].status == "inconclusive"
    assert res_unc["tools.call_counts.opt_count"].status == "inconclusive"
