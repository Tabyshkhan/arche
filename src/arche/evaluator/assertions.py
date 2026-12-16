"""Deterministic evaluator assertions over NormalizedTrace v0.1."""

from __future__ import annotations

import json
import math
import re
from typing import Any, Literal, TypeGuard

from jsonschema import Draft202012Validator

from arche.contracts.models import (
    ActivationExpectation,
    AnyOfOrderRule,
    ArgFieldRule,
    ArgRuleSet,
    BeforeAfterOrderRule,
    BudgetsExpectation,
    Contract,
    CountRule,
    OrderingRule,
    SequenceOrderRule,
    ToolsExpectation,
    json_values_equal,
    matches_json_type,
)
from arche.redaction import SENSITIVE_KEY_NAMES, has_truncation_marker, redact_secrets, redact_value
from arche.reports.models import (
    AssertionCategory,
    AssertionResult,
    AssertionStatus,
    EvidenceRef,
)
from arche.trace.models import EvidenceStatus, NormalizedEvent, NormalizedTrace

_CallOutcome = Literal["success", "failed", "unconfirmed"]


def _redact_opt(value: str | None) -> str | None:
    if value is None:
        return None
    redacted, _ = redact_secrets(value)
    return redacted


def _mask_arg_value(field_name: str, val: Any) -> Any:
    leaf_key = field_name.split(".")[-1].lower()
    if leaf_key in SENSITIVE_KEY_NAMES and val not in ("", None):
        return "[REDACTED]"
    redacted_val, _ = redact_value(val)
    return redacted_val


def _sanitize_arg_schema_error_message(err_path: Any, instance: Any, message: str) -> str:
    path_parts = list(err_path)
    has_sensitive_key = any(
        isinstance(part, str) and part.lower() in SENSITIVE_KEY_NAMES for part in path_parts
    )
    if has_sensitive_key and instance not in ("", None):
        replacement = "'[REDACTED]'" if isinstance(instance, str) else "[REDACTED]"
        rep = repr(instance)
        if rep in message:
            return message.replace(rep, replacement)
        if isinstance(instance, str) and instance in message:
            return message.replace(instance, "[REDACTED]")
        return "value [REDACTED] failed schema validation"
    if isinstance(instance, (dict, list)):
        rep = repr(instance)
        if rep in message:
            redacted_inst, was_redacted = redact_value(instance)
            if was_redacted:
                return message.replace(rep, repr(redacted_inst))
    return message


def _format_actual_arguments(arguments: Any) -> str:
    redacted_args, _ = redact_value(arguments)
    return json.dumps(redacted_args, default=str)


def _make_assertion(
    *,
    assertion_id: str,
    category: AssertionCategory,
    status: AssertionStatus,
    evidence_status: EvidenceStatus,
    message: str,
    evidence_refs: list[EvidenceRef] | None = None,
    expected: str | None = None,
    actual: str | None = None,
) -> AssertionResult:
    redacted_msg, _ = redact_secrets(message)
    return AssertionResult(
        assertion_id=assertion_id,
        category=category,
        status=status,
        evidence_status=evidence_status,
        message=redacted_msg,
        evidence_refs=evidence_refs or [],
        expected=expected,
        actual=_redact_opt(actual),
    )


def _event_ref(event: NormalizedEvent) -> EvidenceRef:
    return EvidenceRef(
        event_id=event.event_id,
        sequence_index=event.sequence_index,
        source_ref=event.source_ref,
    )


def _is_stream_json_authoritative(trace: NormalizedTrace) -> bool:
    """Return True when stream-json is primary authority for tool/activation events."""
    sj = trace.evidence_coverage.sources.stream_json
    if sj.file_capture == "missing":
        return False
    has_sj_tool_events = any(
        ev.source_ref.source_type == "stream_json"
        and ev.event_type
        in {"capability_activation", "tool_invocation", "tool_result", "tool_failure"}
        for ev in trace.events
    )
    if has_sj_tool_events:
        return True
    return sj.file_capture == "captured" and sj.parsing == "complete"


def filter_primary_events(trace: NormalizedTrace) -> list[NormalizedEvent]:
    """Return trace events excluding uncorrelated OTel tool events when stream-json is primary."""
    if not _is_stream_json_authoritative(trace):
        return list(trace.events)
    return [
        ev
        for ev in trace.events
        if not (
            ev.source_ref.source_type == "otel"
            and ev.provenance_meta.correlation_status == "uncorrelated"
        )
    ]


def _index_tool_outcomes(
    primary_events: list[NormalizedEvent],
) -> tuple[dict[str, NormalizedEvent], dict[str, NormalizedEvent]]:
    """Index observed tool_result/tool_failure events by parent_id and tool_call_id."""
    by_parent_id: dict[str, NormalizedEvent] = {}
    by_call_id: dict[str, NormalizedEvent] = {}
    for ev in primary_events:
        if ev.event_type not in {"tool_result", "tool_failure"}:
            continue
        if ev.evidence_status != "observed":
            continue
        if ev.parent_id is not None and ev.parent_id not in by_parent_id:
            by_parent_id[ev.parent_id] = ev
        if ev.tool_call_id is not None and ev.tool_call_id not in by_call_id:
            by_call_id[ev.tool_call_id] = ev
    return by_parent_id, by_call_id


def _invocation_outcome(
    inv: NormalizedEvent,
    by_parent_id: dict[str, NormalizedEvent],
    by_call_id: dict[str, NormalizedEvent],
) -> tuple[_CallOutcome, NormalizedEvent | None]:
    res = by_parent_id.get(inv.event_id)
    if res is None and inv.tool_call_id is not None:
        res = by_call_id.get(inv.tool_call_id)
    if res is None:
        return "unconfirmed", None
    if res.event_type == "tool_failure":
        return "failed", res
    if res.event_type == "tool_result":
        status_val = res.payload.get("status", "success")
        if status_val == "success":
            return "success", res
        if status_val in {"error", "rejected"}:
            return "failed", res
    return "unconfirmed", res


def _is_non_bool_int(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_non_bool_number(value: Any) -> TypeGuard[int | float]:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _value_contains_redacted_or_truncated(value: Any) -> bool:
    if isinstance(value, str):
        return "[REDACTED]" in value or has_truncation_marker(value)
    if isinstance(value, list):
        return any(_value_contains_redacted_or_truncated(item) for item in value)
    if isinstance(value, dict):
        return any(_value_contains_redacted_or_truncated(v) for v in value.values())
    return False


def _evaluate_activation(
    contract: Contract,
    spec: ActivationExpectation,
    trace: NormalizedTrace,
    primary_events: list[NormalizedEvent],
) -> AssertionResult:
    target_skill = contract.effective_skill_name()
    assertion_id = f"activation.{spec.mode}"
    expected_desc = f"activation.mode={spec.mode} for skill '{target_skill}'"
    activation_cov = trace.evidence_coverage.categories.activation

    act_events = [
        ev
        for ev in primary_events
        if ev.event_type == "capability_activation" and ev.evidence_status == "observed"
    ]

    matching_events: list[NormalizedEvent] = []
    ambiguous_events: list[NormalizedEvent] = []
    for ev in act_events:
        skill_ev = ev.field_evidence.get("skill_name")
        ev_skill = ev.payload.get("skill_name")
        if ev_skill is None:
            ev_skill = ev.capability_name
        if skill_ev in {"unknown", "redacted"} or ev_skill is None:
            ambiguous_events.append(ev)
        elif ev_skill == target_skill:
            matching_events.append(ev)

    if spec.mode == "optional":
        if matching_events:
            ev_status: EvidenceStatus = "observed"
        elif ambiguous_events:
            ev_status = "unknown"
        elif activation_cov == "complete":
            ev_status = "absent"
        else:
            ev_status = "unknown"
        return _make_assertion(
            assertion_id=assertion_id,
            category="activation",
            status="skipped",
            evidence_status=ev_status,
            message=f"Activation is optional for skill '{target_skill}'.",
            evidence_refs=[_event_ref(ev) for ev in matching_events],
            expected=expected_desc,
            actual=f"matching_activations={len(matching_events)}",
        )

    if spec.mode == "required":
        successful = [
            ev
            for ev in matching_events
            if ev.payload.get("success") is True
            and ev.field_evidence.get("success") == "observed"
        ]
        if successful:
            return _make_assertion(
                assertion_id=assertion_id,
                category="activation",
                status="passed",
                evidence_status="observed",
                message=f"Skill '{target_skill}' was activated successfully.",
                evidence_refs=[_event_ref(ev) for ev in successful],
                expected=expected_desc,
                actual=f"skill='{target_skill}', success=True",
            )

        failed = [
            ev
            for ev in matching_events
            if ev.payload.get("success") is False
            and ev.field_evidence.get("success", "observed") == "observed"
        ]
        if failed:
            err_msg = failed[-1].payload.get("error")
            detail = f" ({err_msg})" if err_msg else ""
            return _make_assertion(
                assertion_id=assertion_id,
                category="activation",
                status="failed",
                evidence_status="observed",
                message=f"Skill '{target_skill}' activation failed{detail}.",
                evidence_refs=[_event_ref(ev) for ev in failed],
                expected=expected_desc,
                actual=f"skill='{target_skill}', success=False",
            )

        if matching_events:
            return _make_assertion(
                assertion_id=assertion_id,
                category="activation",
                status="inconclusive",
                evidence_status="unknown",
                message=(
                    f"Skill '{target_skill}' activation was observed but success status is unknown."
                ),
                evidence_refs=[_event_ref(ev) for ev in matching_events],
                expected=expected_desc,
                actual=f"skill='{target_skill}', success=unknown",
            )

        if ambiguous_events:
            return _make_assertion(
                assertion_id=assertion_id,
                category="activation",
                status="inconclusive",
                evidence_status="unknown",
                message=(
                    f"Activation event(s) observed with unknown/redacted skill_name; "
                    f"cannot confirm '{target_skill}'."
                ),
                evidence_refs=[_event_ref(ev) for ev in ambiguous_events],
                expected=expected_desc,
                actual="<unknown>",
            )

        if activation_cov == "complete":
            return _make_assertion(
                assertion_id=assertion_id,
                category="activation",
                status="failed",
                evidence_status="absent",
                message=f"Required skill '{target_skill}' was not activated.",
                expected=expected_desc,
                actual="absent",
            )

        return _make_assertion(
            assertion_id=assertion_id,
            category="activation",
            status="inconclusive",
            evidence_status="unknown",
            message=(
                f"Activation coverage is '{activation_cov}' and skill '{target_skill}' "
                f"was not observed."
            ),
            expected=expected_desc,
            actual="<unknown>",
        )

    # spec.mode == "prohibited"
    if matching_events:
        return _make_assertion(
            assertion_id=assertion_id,
            category="activation",
            status="failed",
            evidence_status="observed",
            message=f"Prohibited skill '{target_skill}' was activated.",
            evidence_refs=[_event_ref(ev) for ev in matching_events],
            expected=expected_desc,
            actual=f"observed {len(matching_events)} activation(s) of '{target_skill}'",
        )

    if ambiguous_events:
        return _make_assertion(
            assertion_id=assertion_id,
            category="activation",
            status="inconclusive",
            evidence_status="unknown",
            message=(
                f"Activation event(s) observed with unknown/redacted skill_name; "
                f"cannot verify '{target_skill}' was not activated."
            ),
            evidence_refs=[_event_ref(ev) for ev in ambiguous_events],
            expected=expected_desc,
            actual="<unknown>",
        )

    if activation_cov == "complete":
        return _make_assertion(
            assertion_id=assertion_id,
            category="activation",
            status="passed",
            evidence_status="absent",
            message=f"Prohibited skill '{target_skill}' was not activated.",
            expected=expected_desc,
            actual="absent",
        )

    return _make_assertion(
        assertion_id=assertion_id,
        category="activation",
        status="inconclusive",
        evidence_status="unknown",
        message=(
            f"Activation coverage is '{activation_cov}'; cannot prove prohibited skill "
            f"'{target_skill}' was not activated."
        ),
        expected=expected_desc,
        actual="<unknown>",
    )


def _partition_tool_invocations(
    primary_events: list[NormalizedEvent],
) -> tuple[list[NormalizedEvent], list[NormalizedEvent]]:
    """Return (observed_named_invocations, unknown_name_invocations)."""
    named: list[NormalizedEvent] = []
    unknown: list[NormalizedEvent] = []
    for ev in primary_events:
        if ev.event_type != "tool_invocation" or ev.evidence_status != "observed":
            continue
        name = ev.payload.get("tool_name")
        name_ev = ev.field_evidence.get("tool_name")
        if not isinstance(name, str) or not name or name_ev in {"unknown", "redacted"}:
            unknown.append(ev)
        else:
            named.append(ev)
    return named, unknown


def _evaluate_required_tools(
    tools: ToolsExpectation,
    trace: NormalizedTrace,
    named_invs: list[NormalizedEvent],
    unknown_name_invs: list[NormalizedEvent],
    by_parent_id: dict[str, NormalizedEvent],
    by_call_id: dict[str, NormalizedEvent],
) -> list[AssertionResult]:
    results: list[AssertionResult] = []
    tool_inv_cov = trace.evidence_coverage.categories.tool_invocation
    tool_res_cov = trace.evidence_coverage.categories.tool_result
    has_unknown_name = bool(unknown_name_invs)

    for tool_name in tools.required:
        assertion_id = f"tools.required.{tool_name}"
        allow_failed = (
            tools.call_counts[tool_name].allow_failed
            if tool_name in tools.call_counts
            else False
        )
        expected_desc = (
            f"tool '{tool_name}' invoked >= 1 time"
            + (" (allow_failed=True)" if allow_failed else " with verified success")
        )
        matching = [ev for ev in named_invs if ev.payload.get("tool_name") == tool_name]

        if allow_failed:
            if matching:
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_selection",
                        status="passed",
                        evidence_status="observed",
                        message=f"Required tool '{tool_name}' was invoked ({len(matching)} time(s)).",
                        evidence_refs=[_event_ref(ev) for ev in matching],
                        expected=expected_desc,
                        actual=f"invocations={len(matching)}",
                    )
                )
            elif tool_inv_cov == "complete" and not has_unknown_name:
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_selection",
                        status="failed",
                        evidence_status="absent",
                        message=f"Required tool '{tool_name}' was never invoked.",
                        expected=expected_desc,
                        actual="absent",
                    )
                )
            else:
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_selection",
                        status="inconclusive",
                        evidence_status="unknown",
                        message=(
                            f"Tool invocation coverage is '{tool_inv_cov}'; cannot confirm "
                            f"whether required tool '{tool_name}' was invoked."
                        ),
                        expected=expected_desc,
                        actual="<unknown>",
                    )
                )
            continue

        # allow_failed is False
        outcomes = [_invocation_outcome(ev, by_parent_id, by_call_id) for ev in matching]
        successes = [ev for ev, (out, _) in zip(matching, outcomes, strict=True) if out == "success"]
        failures = [ev for ev, (out, _) in zip(matching, outcomes, strict=True) if out == "failed"]
        unconfirmed = [
            ev for ev, (out, _) in zip(matching, outcomes, strict=True) if out == "unconfirmed"
        ]

        if successes:
            refs = [_event_ref(ev) for ev in successes]
            results.append(
                _make_assertion(
                    assertion_id=assertion_id,
                    category="tool_selection",
                    status="passed",
                    evidence_status="observed",
                    message=f"Required tool '{tool_name}' succeeded ({len(successes)} time(s)).",
                    evidence_refs=refs,
                    expected=expected_desc,
                    actual=f"successful_invocations={len(successes)}",
                )
            )
        elif matching:
            if (
                not unconfirmed
                and tool_inv_cov == "complete"
                and tool_res_cov == "complete"
                and not has_unknown_name
            ):
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_selection",
                        status="failed",
                        evidence_status="observed",
                        message=(
                            f"Required tool '{tool_name}' was invoked {len(failures)} time(s) "
                            f"and all invocations failed."
                        ),
                        evidence_refs=[_event_ref(ev) for ev in failures],
                        expected=expected_desc,
                        actual=f"failed_invocations={len(failures)}, successful=0",
                    )
                )
            else:
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_selection",
                        status="inconclusive",
                        evidence_status="unknown",
                        message=(
                            f"Required tool '{tool_name}' has no verified successful result "
                            f"(unconfirmed={len(unconfirmed)}, failed={len(failures)}, "
                            f"tool_invocation={tool_inv_cov}, tool_result={tool_res_cov})."
                        ),
                        evidence_refs=[_event_ref(ev) for ev in matching],
                        expected=expected_desc,
                        actual=f"unconfirmed={len(unconfirmed)}, failed={len(failures)}",
                    )
                )
        else:
            if tool_inv_cov == "complete" and tool_res_cov == "complete" and not has_unknown_name:
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_selection",
                        status="failed",
                        evidence_status="absent",
                        message=f"Required tool '{tool_name}' was never invoked.",
                        expected=expected_desc,
                        actual="absent",
                    )
                )
            else:
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_selection",
                        status="inconclusive",
                        evidence_status="unknown",
                        message=(
                            f"Coverage is incomplete (tool_invocation={tool_inv_cov}, "
                            f"tool_result={tool_res_cov}); cannot confirm '{tool_name}'."
                        ),
                        expected=expected_desc,
                        actual="<unknown>",
                    )
                )

    return results


def _evaluate_prohibited_tools(
    tools: ToolsExpectation,
    trace: NormalizedTrace,
    named_invs: list[NormalizedEvent],
    unknown_name_invs: list[NormalizedEvent],
) -> AssertionResult:
    prohibited_set = set(tools.prohibited)
    expected_desc = f"none of prohibited tools {sorted(prohibited_set)} invoked"
    violations = [ev for ev in named_invs if ev.payload.get("tool_name") in prohibited_set]

    if violations:
        called = sorted({str(ev.payload.get("tool_name")) for ev in violations})
        return _make_assertion(
            assertion_id="tools.prohibited",
            category="tool_selection",
            status="failed",
            evidence_status="observed",
            message=f"Prohibited tool(s) invoked: {', '.join(called)}.",
            evidence_refs=[_event_ref(ev) for ev in violations],
            expected=expected_desc,
            actual=f"invoked={called}",
        )

    tool_inv_cov = trace.evidence_coverage.categories.tool_invocation
    if tool_inv_cov == "complete" and not unknown_name_invs:
        return _make_assertion(
            assertion_id="tools.prohibited",
            category="tool_selection",
            status="passed",
            evidence_status="absent",
            message="No prohibited tools were invoked.",
            expected=expected_desc,
            actual="none",
        )

    return _make_assertion(
        assertion_id="tools.prohibited",
        category="tool_selection",
        status="inconclusive",
        evidence_status="unknown",
        message=(
            f"Tool invocation coverage is '{tool_inv_cov}'; cannot prove prohibited "
            f"tools were not invoked."
        ),
        expected=expected_desc,
        actual="<unknown>",
    )


def _evaluate_strict_allowlist(
    tools: ToolsExpectation,
    trace: NormalizedTrace,
    named_invs: list[NormalizedEvent],
    unknown_name_invs: list[NormalizedEvent],
) -> AssertionResult:
    allowed = set(tools.required) | set(tools.optional) | {"activate_skill"}
    expected_desc = f"all tool calls in allowlist {sorted(allowed)}"
    disallowed = [ev for ev in named_invs if ev.payload.get("tool_name") not in allowed]

    if disallowed:
        bad_names = sorted({str(ev.payload.get("tool_name")) for ev in disallowed})
        return _make_assertion(
            assertion_id="tools.strict_allowlist",
            category="tool_selection",
            status="failed",
            evidence_status="observed",
            message=f"Disallowed tool(s) invoked under strict_allowlist: {', '.join(bad_names)}.",
            evidence_refs=[_event_ref(ev) for ev in disallowed],
            expected=expected_desc,
            actual=f"disallowed={bad_names}",
        )

    tool_inv_cov = trace.evidence_coverage.categories.tool_invocation
    if tool_inv_cov == "complete" and not unknown_name_invs:
        observed_names = sorted({str(ev.payload.get("tool_name")) for ev in named_invs})
        return _make_assertion(
            assertion_id="tools.strict_allowlist",
            category="tool_selection",
            status="passed",
            evidence_status="observed" if named_invs else "absent",
            message="All invoked tools belong to the strict allowlist.",
            evidence_refs=[_event_ref(ev) for ev in named_invs],
            expected=expected_desc,
            actual=f"observed={observed_names}",
        )

    return _make_assertion(
        assertion_id="tools.strict_allowlist",
        category="tool_selection",
        status="inconclusive",
        evidence_status="unknown",
        message=(
            f"Tool invocation coverage is '{tool_inv_cov}'; cannot confirm all tools "
            f"belong to the strict allowlist."
        ),
        expected=expected_desc,
        actual="<unknown>",
    )


def _evaluate_call_counts(
    tools: ToolsExpectation,
    trace: NormalizedTrace,
    named_invs: list[NormalizedEvent],
    unknown_name_invs: list[NormalizedEvent],
    by_parent_id: dict[str, NormalizedEvent],
    by_call_id: dict[str, NormalizedEvent],
) -> list[AssertionResult]:
    results: list[AssertionResult] = []
    tool_inv_cov = trace.evidence_coverage.categories.tool_invocation
    tool_res_cov = trace.evidence_coverage.categories.tool_result
    has_unknown_name = bool(unknown_name_invs)

    for tool_name, rule in tools.call_counts.items():
        results.append(
            _evaluate_single_call_count(
                tool_name=tool_name,
                rule=rule,
                tool_inv_cov=tool_inv_cov,
                tool_res_cov=tool_res_cov,
                has_unknown_name=has_unknown_name,
                named_invs=named_invs,
                by_parent_id=by_parent_id,
                by_call_id=by_call_id,
            )
        )
    return results


def _evaluate_single_call_count(
    *,
    tool_name: str,
    rule: CountRule,
    tool_inv_cov: str,
    tool_res_cov: str,
    has_unknown_name: bool,
    named_invs: list[NormalizedEvent],
    by_parent_id: dict[str, NormalizedEvent],
    by_call_id: dict[str, NormalizedEvent],
) -> AssertionResult:
    assertion_id = f"tools.call_counts.{tool_name}"
    bounds: list[str] = []
    if rule.min is not None:
        bounds.append(f"min={rule.min}")
    if rule.max is not None:
        bounds.append(f"max={rule.max}")
    bounds.append(f"allow_failed={rule.allow_failed}")
    expected_desc = f"call count for '{tool_name}': {', '.join(bounds)}"

    matching = [ev for ev in named_invs if ev.payload.get("tool_name") == tool_name]

    if rule.allow_failed:
        confirmed_count = len(matching)
        unconfirmed_count = 0
        stream_complete = (tool_inv_cov == "complete") and not has_unknown_name
        relevant_refs = [_event_ref(ev) for ev in matching]
    else:
        outcomes = [_invocation_outcome(ev, by_parent_id, by_call_id) for ev in matching]
        confirmed_events = [
            ev for ev, (out, _) in zip(matching, outcomes, strict=True) if out == "success"
        ]
        unconfirmed_events = [
            ev for ev, (out, _) in zip(matching, outcomes, strict=True) if out == "unconfirmed"
        ]
        confirmed_count = len(confirmed_events)
        unconfirmed_count = len(unconfirmed_events)
        stream_complete = (
            tool_inv_cov == "complete"
            and tool_res_cov == "complete"
            and not has_unknown_name
        )
        relevant_refs = [_event_ref(ev) for ev in matching]

    actual_desc = f"confirmed={confirmed_count}, unconfirmed={unconfirmed_count}"

    # 1. Verified upper bound violation (even on partial stream)
    if rule.max is not None and confirmed_count > rule.max:
        return _make_assertion(
            assertion_id=assertion_id,
            category="tool_selection",
            status="failed",
            evidence_status="observed",
            message=(
                f"Tool '{tool_name}' count {confirmed_count} exceeds max {rule.max}."
            ),
            evidence_refs=relevant_refs,
            expected=expected_desc,
            actual=actual_desc,
        )

    # 2. Verified lower bound violation on complete coverage
    if rule.min is not None and stream_complete and (confirmed_count + unconfirmed_count) < rule.min:
        return _make_assertion(
            assertion_id=assertion_id,
            category="tool_selection",
            status="failed",
            evidence_status="observed" if matching else "absent",
            message=(
                f"Tool '{tool_name}' count {confirmed_count} (plus {unconfirmed_count} unconfirmed) "
                f"is below min {rule.min}."
            ),
            evidence_refs=relevant_refs,
            expected=expected_desc,
            actual=actual_desc,
        )

    # 3. Check pass conditions
    min_ok = rule.min is None or confirmed_count >= rule.min
    max_ok = rule.max is None or (
        stream_complete and unconfirmed_count == 0 and confirmed_count <= rule.max
    )

    if rule.max is None:
        if rule.min is not None:
            if confirmed_count >= rule.min:
                return _make_assertion(
                    assertion_id=assertion_id,
                    category="tool_selection",
                    status="passed",
                    evidence_status="observed" if confirmed_count > 0 else "absent",
                    message=(
                        f"Tool '{tool_name}' count {confirmed_count} satisfies min {rule.min}."
                    ),
                    evidence_refs=relevant_refs,
                    expected=expected_desc,
                    actual=actual_desc,
                )
        elif stream_complete and unconfirmed_count == 0:
            return _make_assertion(
                assertion_id=assertion_id,
                category="tool_selection",
                status="passed",
                evidence_status="observed" if confirmed_count > 0 else "absent",
                message=f"Tool '{tool_name}' count is {confirmed_count}.",
                evidence_refs=relevant_refs,
                expected=expected_desc,
                actual=actual_desc,
            )
    elif min_ok and max_ok:
        return _make_assertion(
            assertion_id=assertion_id,
            category="tool_selection",
            status="passed",
            evidence_status="observed" if confirmed_count > 0 else "absent",
            message=f"Tool '{tool_name}' count {confirmed_count} is within configured bounds.",
            evidence_refs=relevant_refs,
            expected=expected_desc,
            actual=actual_desc,
        )

    return _make_assertion(
        assertion_id=assertion_id,
        category="tool_selection",
        status="inconclusive",
        evidence_status="unknown",
        message=(
            f"Cannot conclusively verify call count bounds for '{tool_name}' "
            f"(confirmed={confirmed_count}, unconfirmed={unconfirmed_count}, "
            f"tool_invocation={tool_inv_cov}, tool_result={tool_res_cov})."
        ),
        evidence_refs=relevant_refs,
        expected=expected_desc,
        actual=actual_desc,
    )


def _check_arg_field_rule(
    field_name: str,
    val: Any,
    rule: ArgFieldRule,
    *,
    is_redacted_or_truncated: bool,
) -> tuple[bool, bool, str | None]:
    """Check one ArgFieldRule against an existing field value.

    Returns (passed, verified_violation, reason).
    """
    field_masked = is_redacted_or_truncated and _value_contains_redacted_or_truncated(val)

    if rule.type is not None and not matches_json_type(val, rule.type):
        if field_masked:
            return False, False, f"argument '{field_name}' may be redacted/truncated"
        return (
            False,
            True,
            f"argument '{field_name}' expected type '{rule.type}', got {type(val).__name__}",
        )

    if "equals" in rule.model_fields_set and not json_values_equal(val, rule.equals):
        if field_masked:
            return False, False, f"argument '{field_name}' may be redacted/truncated"
        masked_val = _mask_arg_value(field_name, val)
        return (
            False,
            True,
            f"argument '{field_name}' expected {rule.equals!r}, got {masked_val!r}",
        )

    if rule.enum is not None and not any(json_values_equal(val, item) for item in rule.enum):
        if field_masked:
            return False, False, f"argument '{field_name}' may be redacted/truncated"
        masked_val = _mask_arg_value(field_name, val)
        return (
            False,
            True,
            f"argument '{field_name}' value {masked_val!r} not in enum {rule.enum!r}",
        )

    if rule.pattern is not None:
        if not isinstance(val, str):
            if field_masked:
                return False, False, f"argument '{field_name}' may be redacted/truncated"
            return (
                False,
                True,
                f"argument '{field_name}' expected string for pattern '{rule.pattern}'",
            )
        if re.search(rule.pattern, val) is None:
            if field_masked:
                return False, False, f"argument '{field_name}' may be redacted/truncated"
            masked_val = _mask_arg_value(field_name, val)
            return (
                False,
                True,
                f"argument '{field_name}' value {masked_val!r} does not match pattern '{rule.pattern}'",
            )

    if rule.contains is not None:
        if isinstance(val, str):
            if rule.contains not in val:
                if field_masked:
                    return False, False, f"argument '{field_name}' may be redacted/truncated"
                return (
                    False,
                    True,
                    f"argument '{field_name}' string does not contain {rule.contains!r}",
                )
        elif isinstance(val, list):
            if not any(json_values_equal(item, rule.contains) for item in val):
                if field_masked:
                    return False, False, f"argument '{field_name}' may be redacted/truncated"
                return (
                    False,
                    True,
                    f"argument '{field_name}' array does not contain {rule.contains!r}",
                )
        else:
            if field_masked:
                return False, False, f"argument '{field_name}' may be redacted/truncated"
            return (
                False,
                True,
                f"argument '{field_name}' cannot apply 'contains' to {type(val).__name__}",
            )

    if rule.min is not None or rule.max is not None:
        if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
            if field_masked:
                return False, False, f"argument '{field_name}' may be redacted/truncated"
            return (
                False,
                True,
                f"argument '{field_name}' expected number for bounds, got {type(val).__name__}",
            )
        if rule.min is not None and val < rule.min:
            return False, True, f"argument '{field_name}' ({val}) < min ({rule.min})"
        if rule.max is not None and val > rule.max:
            return False, True, f"argument '{field_name}' ({val}) > max ({rule.max})"

    return True, False, None


def _evaluate_single_call_args(
    inv: NormalizedEvent,
    rule_set: ArgRuleSet,
) -> tuple[Literal["passed", "failed", "inconclusive"], EvidenceStatus, str]:
    arg_ev = inv.field_evidence.get("arguments", "unknown")
    args = inv.payload.get("arguments")
    is_redacted = arg_ev == "redacted" or inv.provenance_meta.truncated
    is_unknown = arg_ev == "unknown"

    if not isinstance(args, dict):
        if arg_ev in {"redacted", "unknown"}:
            return "inconclusive", arg_ev, f"Arguments are {arg_ev}."
        if arg_ev == "absent":
            args_dict: dict[str, Any] = {}
        else:
            return "failed", "observed", f"Arguments expected object, got {type(args).__name__}."
    else:
        args_dict = args

    if is_unknown and not args_dict:
        return "inconclusive", "unknown", "Arguments are unknown."

    verified_violations: list[str] = []
    uncertain_reasons: list[str] = []

    # 1. Exact match_mode check
    if rule_set.match_mode == "exact":
        unexpected = sorted(set(args_dict.keys()) - set(rule_set.fields.keys()))
        if unexpected:
            verified_violations.append(f"unexpected argument(s): {unexpected}")

    # 2. Field-level rules
    for field_name, field_rule in rule_set.fields.items():
        if field_name not in args_dict:
            if field_rule.required:
                if inv.provenance_meta.truncated:
                    uncertain_reasons.append(
                        f"missing required argument '{field_name}' on truncated payload"
                    )
                elif is_unknown:
                    uncertain_reasons.append(
                        f"missing required argument '{field_name}' with unknown arguments"
                    )
                else:
                    verified_violations.append(f"missing required argument '{field_name}'")
            continue

        ok, verified_bad, reason = _check_arg_field_rule(
            field_name,
            args_dict[field_name],
            field_rule,
            is_redacted_or_truncated=is_redacted,
        )
        if not ok:
            if verified_bad and reason is not None:
                verified_violations.append(reason)
            elif reason is not None:
                uncertain_reasons.append(reason)

    # 3. JSON Schema check (conjunctive AND)
    if rule_set.json_schema is not None:
        validator = Draft202012Validator(rule_set.json_schema)
        schema_errors = sorted(validator.iter_errors(args_dict), key=lambda e: list(e.path))
        for err in schema_errors:
            err_msg = _sanitize_arg_schema_error_message(err.path, err.instance, err.message)
            if is_redacted and _value_contains_redacted_or_truncated(err.instance):
                uncertain_reasons.append(f"json_schema uncertain on redacted value: {err_msg}")
            elif inv.provenance_meta.truncated:
                uncertain_reasons.append(f"json_schema uncertain on truncated payload: {err_msg}")
            elif is_unknown:
                uncertain_reasons.append(f"json_schema uncertain on unknown payload: {err_msg}")
            else:
                path_str = ".".join(str(p) for p in err.path) or "<root>"
                verified_violations.append(f"json_schema({path_str}): {err_msg}")

    if verified_violations:
        return "failed", "observed", "; ".join(verified_violations)

    if uncertain_reasons or arg_ev in {"redacted", "unknown"}:
        ev_status: EvidenceStatus = "redacted" if arg_ev == "redacted" else "unknown"
        reason_text = "; ".join(uncertain_reasons) if uncertain_reasons else f"arguments are {arg_ev}"
        return "inconclusive", ev_status, reason_text

    return "passed", "observed", "All argument rules satisfied."


def _evaluate_tool_arguments(
    tools: ToolsExpectation,
    trace: NormalizedTrace,
    named_invs: list[NormalizedEvent],
    unknown_name_invs: list[NormalizedEvent],
    by_parent_id: dict[str, NormalizedEvent],
    by_call_id: dict[str, NormalizedEvent],
) -> list[AssertionResult]:
    results: list[AssertionResult] = []
    tool_inv_cov = trace.evidence_coverage.categories.tool_invocation
    tool_res_cov = trace.evidence_coverage.categories.tool_result
    has_unknown_name = bool(unknown_name_invs)

    for tool_name, rule_set in tools.arguments.items():
        assertion_id = f"tools.arguments.{tool_name}"
        expected_desc = (
            f"arguments for '{tool_name}' "
            f"(applies_to={rule_set.applies_to}, match_mode={rule_set.match_mode})"
        )
        matching = [ev for ev in named_invs if ev.payload.get("tool_name") == tool_name]

        if rule_set.applies_to == "all_calls":
            if not matching:
                if tool_inv_cov == "complete" and not has_unknown_name:
                    results.append(
                        _make_assertion(
                            assertion_id=assertion_id,
                            category="tool_args",
                            status="skipped",
                            evidence_status="absent",
                            message=f"Tool '{tool_name}' was not invoked; all_calls skipped.",
                            expected=expected_desc,
                            actual="0 invocations",
                        )
                    )
                else:
                    results.append(
                        _make_assertion(
                            assertion_id=assertion_id,
                            category="tool_args",
                            status="inconclusive",
                            evidence_status="unknown",
                            message=(
                                f"Tool '{tool_name}' had 0 observed invocations on incomplete "
                                f"stream ({tool_inv_cov})."
                            ),
                            expected=expected_desc,
                            actual="<unknown>",
                        )
                    )
                continue

            evals = [_evaluate_single_call_args(ev, rule_set) for ev in matching]
            failed_evals = [
                (ev, msg) for ev, (st, _, msg) in zip(matching, evals, strict=True) if st == "failed"
            ]
            inconclusive_evals = [
                (ev, ev_st, msg)
                for ev, (st, ev_st, msg) in zip(matching, evals, strict=True)
                if st == "inconclusive"
            ]

            if failed_evals:
                first_ev, first_msg = failed_evals[0]
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_args",
                        status="failed",
                        evidence_status="observed",
                        message=f"Tool '{tool_name}' failed argument check: {first_msg}.",
                        evidence_refs=[_event_ref(ev) for ev, _ in failed_evals],
                        expected=expected_desc,
                        actual=_format_actual_arguments(first_ev.payload.get("arguments")),
                    )
                )
            elif inconclusive_evals:
                has_redacted = any(ev_st == "redacted" for _, ev_st, _ in inconclusive_evals)
                ev_status: EvidenceStatus = "redacted" if has_redacted else "unknown"
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_args",
                        status="inconclusive",
                        evidence_status=ev_status,
                        message=(
                            f"Tool '{tool_name}' argument check is inconclusive: "
                            f"{inconclusive_evals[0][2]}."
                        ),
                        evidence_refs=[_event_ref(ev) for ev, _, _ in inconclusive_evals],
                        expected=expected_desc,
                        actual="<redacted>" if has_redacted else "<unknown>",
                    )
                )
            else:
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_args",
                        status="passed",
                        evidence_status="observed",
                        message=(
                            f"All {len(matching)} invocation(s) of '{tool_name}' "
                            f"satisfied argument rules."
                        ),
                        evidence_refs=[_event_ref(ev) for ev in matching],
                        expected=expected_desc,
                        actual=f"passed_calls={len(matching)}",
                    )
                )

        elif rule_set.applies_to == "any_call":
            if not matching:
                if tool_inv_cov == "complete" and not has_unknown_name:
                    results.append(
                        _make_assertion(
                            assertion_id=assertion_id,
                            category="tool_args",
                            status="failed",
                            evidence_status="absent",
                            message=(
                                f"Tool '{tool_name}' was not invoked; any_call requires >= 1 matching call."
                            ),
                            expected=expected_desc,
                            actual="0 invocations",
                        )
                    )
                else:
                    results.append(
                        _make_assertion(
                            assertion_id=assertion_id,
                            category="tool_args",
                            status="inconclusive",
                            evidence_status="unknown",
                            message=(
                                f"Tool '{tool_name}' had 0 observed invocations on incomplete "
                                f"stream ({tool_inv_cov})."
                            ),
                            expected=expected_desc,
                            actual="<unknown>",
                        )
                    )
                continue

            evals = [_evaluate_single_call_args(ev, rule_set) for ev in matching]
            passed_evals = [
                ev for ev, (st, _, _) in zip(matching, evals, strict=True) if st == "passed"
            ]
            inconclusive_evals = [
                (ev, ev_st, msg)
                for ev, (st, ev_st, msg) in zip(matching, evals, strict=True)
                if st == "inconclusive"
            ]

            if passed_evals:
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_args",
                        status="passed",
                        evidence_status="observed",
                        message=(
                            f"Tool '{tool_name}' had {len(passed_evals)} matching invocation(s)."
                        ),
                        evidence_refs=[_event_ref(ev) for ev in passed_evals],
                        expected=expected_desc,
                        actual=_format_actual_arguments(passed_evals[0].payload.get("arguments")),
                    )
                )
            elif inconclusive_evals:
                has_redacted = any(ev_st == "redacted" for _, ev_st, _ in inconclusive_evals)
                ev_status = "redacted" if has_redacted else "unknown"
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_args",
                        status="inconclusive",
                        evidence_status=ev_status,
                        message=(
                            f"Tool '{tool_name}' any_call check is inconclusive: "
                            f"{inconclusive_evals[0][2]}."
                        ),
                        evidence_refs=[_event_ref(ev) for ev, _, _ in inconclusive_evals],
                        expected=expected_desc,
                        actual="<redacted>" if has_redacted else "<unknown>",
                    )
                )
            else:
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_args",
                        status="failed",
                        evidence_status="observed",
                        message=(
                            f"All {len(matching)} invocation(s) of '{tool_name}' "
                            f"violated argument rules: {evals[0][2]}."
                        ),
                        evidence_refs=[_event_ref(ev) for ev in matching],
                        expected=expected_desc,
                        actual=_format_actual_arguments(matching[0].payload.get("arguments")),
                    )
                )

        else:  # last_successful_call
            successful = [
                ev
                for ev in matching
                if _invocation_outcome(ev, by_parent_id, by_call_id)[0] == "success"
            ]
            if not successful:
                if (
                    tool_inv_cov == "complete"
                    and tool_res_cov == "complete"
                    and not has_unknown_name
                ):
                    results.append(
                        _make_assertion(
                            assertion_id=assertion_id,
                            category="tool_args",
                            status="failed",
                            evidence_status="observed" if matching else "absent",
                            message=(
                                f"Tool '{tool_name}' had 0 successful invocations for "
                                f"last_successful_call."
                            ),
                            evidence_refs=[_event_ref(ev) for ev in matching],
                            expected=expected_desc,
                            actual="0 successful invocations",
                        )
                    )
                else:
                    results.append(
                        _make_assertion(
                            assertion_id=assertion_id,
                            category="tool_args",
                            status="inconclusive",
                            evidence_status="unknown",
                            message=(
                                f"No verified successful invocation found for '{tool_name}' "
                                f"(tool_invocation={tool_inv_cov}, tool_result={tool_res_cov})."
                            ),
                            evidence_refs=[_event_ref(ev) for ev in matching],
                            expected=expected_desc,
                            actual="<unknown>",
                        )
                    )
                continue

            if len(successful) > 1 and not all(
                ev.provenance_meta.ordering_reliable for ev in successful
            ):
                results.append(
                    _make_assertion(
                        assertion_id=assertion_id,
                        category="tool_args",
                        status="inconclusive",
                        evidence_status="unknown",
                        message=(
                            f"Multiple successful invocations of '{tool_name}' exist and "
                            f"ordering is unreliable."
                        ),
                        evidence_refs=[_event_ref(ev) for ev in successful],
                        expected=expected_desc,
                        actual="<unknown>",
                    )
                )
                continue

            target_ev = max(successful, key=lambda ev: ev.sequence_index)
            st, ev_st, msg = _evaluate_single_call_args(target_ev, rule_set)
            actual_str = (
                "<redacted>"
                if ev_st == "redacted"
                else (
                    "<unknown>"
                    if ev_st == "unknown"
                    else _format_actual_arguments(target_ev.payload.get("arguments"))
                )
            )
            results.append(
                _make_assertion(
                    assertion_id=assertion_id,
                    category="tool_args",
                    status=st,
                    evidence_status=ev_st,
                    message=f"last_successful_call for '{tool_name}': {msg}",
                    evidence_refs=[_event_ref(target_ev)],
                    expected=expected_desc,
                    actual=actual_str,
                )
            )

    return results


def _match_sequence(
    ordered_names: list[str],
    steps: list[str],
    *,
    allow_interleaved: bool,
) -> bool:
    if allow_interleaved:
        idx = 0
        for name in ordered_names:
            if name == steps[idx]:
                idx += 1
                if idx == len(steps):
                    return True
        return False

    step_len = len(steps)
    if len(ordered_names) < step_len:
        return False
    for start in range(len(ordered_names) - step_len + 1):
        if ordered_names[start : start + step_len] == steps:
            return True
    return False


def _evaluate_ordering(
    tools: ToolsExpectation,
    trace: NormalizedTrace,
    named_invs: list[NormalizedEvent],
    unknown_name_invs: list[NormalizedEvent],
) -> list[AssertionResult]:
    results: list[AssertionResult] = []
    ordered_invs = sorted(named_invs, key=lambda ev: ev.sequence_index)
    ordered_names = [str(ev.payload.get("tool_name")) for ev in ordered_invs]
    ordering_reliable = all(ev.provenance_meta.ordering_reliable for ev in ordered_invs)
    stream_complete = (
        trace.evidence_coverage.categories.tool_invocation == "complete"
        and not unknown_name_invs
    )

    for idx, rule in enumerate(tools.ordering):
        results.append(
            _evaluate_single_order_rule(
                idx=idx,
                rule=rule,
                ordered_invs=ordered_invs,
                ordered_names=ordered_names,
                ordering_reliable=ordering_reliable,
                stream_complete=stream_complete,
            )
        )
    return results


def _evaluate_single_order_rule(
    *,
    idx: int,
    rule: OrderingRule,
    ordered_invs: list[NormalizedEvent],
    ordered_names: list[str],
    ordering_reliable: bool,
    stream_complete: bool,
) -> AssertionResult:
    assertion_id = f"tools.ordering[{idx}]"

    if isinstance(rule, BeforeAfterOrderRule):
        expected_desc = f"{rule.first} {rule.type} {rule.second} (strict={rule.strict})"
        first_invs = [ev for ev in ordered_invs if ev.payload.get("tool_name") == rule.first]
        second_invs = [ev for ev in ordered_invs if ev.payload.get("tool_name") == rule.second]

        if not first_invs or not second_invs:
            missing = [
                name
                for name, lst in ((rule.first, first_invs), (rule.second, second_invs))
                if not lst
            ]
            if stream_complete:
                return _make_assertion(
                    assertion_id=assertion_id,
                    category="ordering",
                    status="failed",
                    evidence_status="absent",
                    message=f"Ordering rule failed: missing required tool(s) {missing}.",
                    evidence_refs=[_event_ref(ev) for ev in first_invs + second_invs],
                    expected=expected_desc,
                    actual=f"observed={ordered_names}",
                )
            return _make_assertion(
                assertion_id=assertion_id,
                category="ordering",
                status="inconclusive",
                evidence_status="unknown",
                message=(
                    f"Ordering rule inconclusive: missing tool(s) {missing} on incomplete stream."
                ),
                evidence_refs=[_event_ref(ev) for ev in first_invs + second_invs],
                expected=expected_desc,
                actual=f"observed={ordered_names}",
            )

        if not ordering_reliable:
            return _make_assertion(
                assertion_id=assertion_id,
                category="ordering",
                status="inconclusive",
                evidence_status="unknown",
                message="Ordering reliability is False; cannot verify tool execution order.",
                evidence_refs=[_event_ref(ev) for ev in first_invs + second_invs],
                expected=expected_desc,
                actual="<unreliable_order>",
            )

        first_seqs = [ev.sequence_index for ev in first_invs]
        second_seqs = [ev.sequence_index for ev in second_invs]
        refs = [_event_ref(ev) for ev in first_invs + second_invs]

        if rule.type == "before":
            if not rule.strict:
                ok = min(first_seqs) < min(second_seqs)
                status: AssertionStatus = "passed" if ok else "failed"
            else:
                if max(first_seqs) >= min(second_seqs):
                    status = "failed"
                elif stream_complete:
                    status = "passed"
                else:
                    status = "inconclusive"
        else:  # rule.type == "after"
            if not rule.strict:
                if max(first_seqs) > min(second_seqs):
                    status = "passed"
                elif stream_complete:
                    status = "failed"
                else:
                    status = "inconclusive"
            else:
                if min(first_seqs) <= max(second_seqs):
                    status = "failed"
                elif stream_complete:
                    status = "passed"
                else:
                    status = "inconclusive"

        return _make_assertion(
            assertion_id=assertion_id,
            category="ordering",
            status=status,
            evidence_status="observed" if status != "inconclusive" else "unknown",
            message=f"Ordering rule '{expected_desc}' evaluated to {status}.",
            evidence_refs=refs,
            expected=expected_desc,
            actual=f"observed={ordered_names}",
        )

    if isinstance(rule, SequenceOrderRule):
        expected_desc = f"sequence {rule.steps} (allow_interleaved={rule.allow_interleaved})"
        if not ordering_reliable:
            return _make_assertion(
                assertion_id=assertion_id,
                category="ordering",
                status="inconclusive",
                evidence_status="unknown",
                message="Ordering reliability is False; cannot verify sequence.",
                evidence_refs=[_event_ref(ev) for ev in ordered_invs],
                expected=expected_desc,
                actual="<unreliable_order>",
            )

        if _match_sequence(ordered_names, rule.steps, allow_interleaved=rule.allow_interleaved):
            return _make_assertion(
                assertion_id=assertion_id,
                category="ordering",
                status="passed",
                evidence_status="observed",
                message=f"Tool execution matched sequence {rule.steps}.",
                evidence_refs=[_event_ref(ev) for ev in ordered_invs],
                expected=expected_desc,
                actual=f"observed={ordered_names}",
            )

        all_steps_present = set(rule.steps).issubset(set(ordered_names))
        if stream_complete or all_steps_present:
            return _make_assertion(
                assertion_id=assertion_id,
                category="ordering",
                status="failed",
                evidence_status="observed" if all_steps_present else "absent",
                message=f"Tool execution did not match sequence {rule.steps}.",
                evidence_refs=[_event_ref(ev) for ev in ordered_invs],
                expected=expected_desc,
                actual=f"observed={ordered_names}",
            )

        return _make_assertion(
            assertion_id=assertion_id,
            category="ordering",
            status="inconclusive",
            evidence_status="unknown",
            message="Incomplete stream with missing sequence step(s).",
            evidence_refs=[_event_ref(ev) for ev in ordered_invs],
            expected=expected_desc,
            actual=f"observed={ordered_names}",
        )

    # AnyOfOrderRule
    assert isinstance(rule, AnyOfOrderRule)
    expected_desc = f"any_of {rule.paths} (allow_interleaved={rule.allow_interleaved})"
    if not ordering_reliable:
        return _make_assertion(
            assertion_id=assertion_id,
            category="ordering",
            status="inconclusive",
            evidence_status="unknown",
            message="Ordering reliability is False; cannot verify any_of paths.",
            evidence_refs=[_event_ref(ev) for ev in ordered_invs],
            expected=expected_desc,
            actual="<unreliable_order>",
        )

    for path in rule.paths:
        if _match_sequence(ordered_names, path, allow_interleaved=rule.allow_interleaved):
            return _make_assertion(
                assertion_id=assertion_id,
                category="ordering",
                status="passed",
                evidence_status="observed",
                message=f"Tool execution matched allowed path {path}.",
                evidence_refs=[_event_ref(ev) for ev in ordered_invs],
                expected=expected_desc,
                actual=f"observed={ordered_names}",
            )

    observed_set = set(ordered_names)
    all_paths_fully_observed = all(set(path).issubset(observed_set) for path in rule.paths)
    if stream_complete or all_paths_fully_observed:
        return _make_assertion(
            assertion_id=assertion_id,
            category="ordering",
            status="failed",
            evidence_status="observed" if all_paths_fully_observed else "absent",
            message="Tool execution did not match any allowed path.",
            evidence_refs=[_event_ref(ev) for ev in ordered_invs],
            expected=expected_desc,
            actual=f"observed={ordered_names}",
        )

    return _make_assertion(
        assertion_id=assertion_id,
        category="ordering",
        status="inconclusive",
        evidence_status="unknown",
        message="Incomplete stream with unobserved step(s) in candidate any_of paths.",
        evidence_refs=[_event_ref(ev) for ev in ordered_invs],
        expected=expected_desc,
        actual=f"observed={ordered_names}",
    )


def _evaluate_budgets(
    budgets: BudgetsExpectation,
    trace: NormalizedTrace,
    primary_events: list[NormalizedEvent],
) -> list[AssertionResult]:
    results: list[AssertionResult] = []

    if budgets.max_tool_calls is not None:
        all_invs = [
            ev
            for ev in primary_events
            if ev.event_type == "tool_invocation" and ev.evidence_status == "observed"
        ]
        if budgets.count_activation:
            counted = all_invs
        else:
            counted = [
                ev for ev in all_invs if ev.payload.get("tool_name") != "activate_skill"
            ]
        count = len(counted)
        tool_inv_cov = trace.evidence_coverage.categories.tool_invocation
        expected_desc = (
            f"total_tool_calls <= {budgets.max_tool_calls} "
            f"(count_activation={budgets.count_activation})"
        )

        if count > budgets.max_tool_calls:
            results.append(
                _make_assertion(
                    assertion_id="budgets.max_tool_calls",
                    category="budget",
                    status="failed",
                    evidence_status="observed",
                    message=f"Tool call count {count} exceeds budget {budgets.max_tool_calls}.",
                    evidence_refs=[_event_ref(ev) for ev in counted],
                    expected=expected_desc,
                    actual=str(count),
                )
            )
        elif tool_inv_cov == "complete":
            results.append(
                _make_assertion(
                    assertion_id="budgets.max_tool_calls",
                    category="budget",
                    status="passed",
                    evidence_status="observed" if count > 0 else "absent",
                    message=f"Tool call count {count} is within budget {budgets.max_tool_calls}.",
                    evidence_refs=[_event_ref(ev) for ev in counted],
                    expected=expected_desc,
                    actual=str(count),
                )
            )
        else:
            results.append(
                _make_assertion(
                    assertion_id="budgets.max_tool_calls",
                    category="budget",
                    status="inconclusive",
                    evidence_status="unknown",
                    message=(
                        f"Observed {count} tool calls (<= {budgets.max_tool_calls}), but "
                        f"tool_invocation coverage is '{tool_inv_cov}'."
                    ),
                    evidence_refs=[_event_ref(ev) for ev in counted],
                    expected=expected_desc,
                    actual=str(count),
                )
            )

    if budgets.max_total_tokens is not None:
        results.append(_evaluate_max_total_tokens(budgets.max_total_tokens, trace))

    if budgets.max_duration_seconds is not None:
        expected_desc = f"duration_seconds <= {budgets.max_duration_seconds}"
        timing_events = [
            ev
            for ev in trace.events
            if ev.event_type == "execution_timing"
            and ev.evidence_status == "observed"
            and ev.payload.get("scope") == "run"
            and _is_non_bool_number(ev.payload.get("duration_ms"))
        ]
        if not timing_events:
            results.append(
                _make_assertion(
                    assertion_id="budgets.max_duration_seconds",
                    category="budget",
                    status="inconclusive",
                    evidence_status="unknown",
                    message="Run execution_timing event is missing; cannot verify duration budget.",
                    expected=expected_desc,
                    actual="<unknown>",
                )
            )
        else:
            ev = timing_events[-1]
            duration_s = float(ev.payload["duration_ms"]) / 1000.0
            if duration_s > budgets.max_duration_seconds:
                results.append(
                    _make_assertion(
                        assertion_id="budgets.max_duration_seconds",
                        category="budget",
                        status="failed",
                        evidence_status="observed",
                        message=(
                            f"Run duration {duration_s:.3f}s exceeds budget "
                            f"{budgets.max_duration_seconds}s."
                        ),
                        evidence_refs=[_event_ref(ev)],
                        expected=expected_desc,
                        actual=f"{duration_s:.3f}s",
                    )
                )
            else:
                results.append(
                    _make_assertion(
                        assertion_id="budgets.max_duration_seconds",
                        category="budget",
                        status="passed",
                        evidence_status="observed",
                        message=(
                            f"Run duration {duration_s:.3f}s is within budget "
                            f"{budgets.max_duration_seconds}s."
                        ),
                        evidence_refs=[_event_ref(ev)],
                        expected=expected_desc,
                        actual=f"{duration_s:.3f}s",
                    )
                )

    return results


def _extract_observed_total_tokens(ev: NormalizedEvent) -> int | None:
    if ev.field_evidence.get("total_tokens") != "observed":
        return None
    val = ev.payload.get("total_tokens")
    if val is None:
        val = ev.payload.get("total")
    if _is_non_bool_int(val):
        return val
    return None


def _evaluate_max_total_tokens(
    max_total_tokens: int,
    trace: NormalizedTrace,
) -> AssertionResult:
    assertion_id = "budgets.max_total_tokens"
    expected_desc = f"total_tokens <= {max_total_tokens}"
    token_events = [
        ev
        for ev in trace.events
        if ev.event_type == "token_usage" and ev.evidence_status == "observed"
    ]

    sj_observed: list[tuple[NormalizedEvent, int]] = []
    for ev in token_events:
        if ev.source_ref.source_type == "stream_json":
            total = _extract_observed_total_tokens(ev)
            if total is not None:
                sj_observed.append((ev, total))

    if sj_observed:
        ev, total = sj_observed[-1]
        if total > max_total_tokens:
            return _make_assertion(
                assertion_id=assertion_id,
                category="budget",
                status="failed",
                evidence_status="observed",
                message=f"Total tokens {total} exceeds budget {max_total_tokens}.",
                evidence_refs=[_event_ref(ev)],
                expected=expected_desc,
                actual=str(total),
            )
        return _make_assertion(
            assertion_id=assertion_id,
            category="budget",
            status="passed",
            evidence_status="observed",
            message=f"Total tokens {total} is within budget {max_total_tokens}.",
            evidence_refs=[_event_ref(ev)],
            expected=expected_desc,
            actual=str(total),
        )

    otel_events = [ev for ev in token_events if ev.source_ref.source_type == "otel"]
    if otel_events:
        otel_totals = [_extract_observed_total_tokens(ev) for ev in otel_events]
        observed_sum = sum(val for val in otel_totals if val is not None)
        any_observed = any(val is not None for val in otel_totals)
        all_observed = all(val is not None for val in otel_totals)
        otel_cov = trace.evidence_coverage.sources.otel_telemetry
        otel_complete = (
            otel_cov.file_capture == "captured" and otel_cov.parsing == "complete"
        )

        if any_observed and observed_sum > max_total_tokens:
            return _make_assertion(
                assertion_id=assertion_id,
                category="budget",
                status="failed",
                evidence_status="observed",
                message=(
                    f"Observed OTel token sum {observed_sum} exceeds budget {max_total_tokens}."
                ),
                evidence_refs=[_event_ref(ev) for ev in otel_events],
                expected=expected_desc,
                actual=str(observed_sum),
            )

        if otel_complete and all_observed:
            return _make_assertion(
                assertion_id=assertion_id,
                category="budget",
                status="passed",
                evidence_status="observed",
                message=(
                    f"Total OTel tokens {observed_sum} is within budget {max_total_tokens}."
                ),
                evidence_refs=[_event_ref(ev) for ev in otel_events],
                expected=expected_desc,
                actual=str(observed_sum),
            )

        has_redacted = any(
            ev.field_evidence.get("total_tokens") == "redacted" for ev in otel_events
        )
        return _make_assertion(
            assertion_id=assertion_id,
            category="budget",
            status="inconclusive",
            evidence_status="redacted" if has_redacted else "unknown",
            message=(
                f"OTel token usage is incomplete (file_capture={otel_cov.file_capture}, "
                f"parsing={otel_cov.parsing}, observed_sum={observed_sum})."
            ),
            evidence_refs=[_event_ref(ev) for ev in otel_events],
            expected=expected_desc,
            actual="<redacted>" if has_redacted else "<unknown>",
        )

    any_redacted = any(
        ev.evidence_status == "redacted"
        or ev.field_evidence.get("total_tokens") == "redacted"
        for ev in trace.events
        if ev.event_type == "token_usage"
    )
    return _make_assertion(
        assertion_id=assertion_id,
        category="budget",
        status="inconclusive",
        evidence_status="redacted" if any_redacted else "unknown",
        message="Token usage telemetry is unavailable or missing observed total_tokens.",
        expected=expected_desc,
        actual="<redacted>" if any_redacted else "<unknown>",
    )


def evaluate_assertions(contract: Contract, trace: NormalizedTrace) -> list[AssertionResult]:
    """Evaluate all trace-based contract expectations against NormalizedTrace."""
    results: list[AssertionResult] = []
    primary_events = filter_primary_events(trace)

    if contract.expectations.activation is not None:
        results.append(
            _evaluate_activation(
                contract,
                contract.expectations.activation,
                trace,
                primary_events,
            )
        )

    if contract.expectations.tools is not None:
        tools = contract.expectations.tools
        named_invs, unknown_name_invs = _partition_tool_invocations(primary_events)
        by_parent_id, by_call_id = _index_tool_outcomes(primary_events)

        if tools.required:
            results.extend(
                _evaluate_required_tools(
                    tools, trace, named_invs, unknown_name_invs, by_parent_id, by_call_id
                )
            )
        if tools.prohibited:
            results.append(
                _evaluate_prohibited_tools(tools, trace, named_invs, unknown_name_invs)
            )
        if tools.strict_allowlist:
            results.append(
                _evaluate_strict_allowlist(tools, trace, named_invs, unknown_name_invs)
            )
        if tools.call_counts:
            results.extend(
                _evaluate_call_counts(
                    tools, trace, named_invs, unknown_name_invs, by_parent_id, by_call_id
                )
            )
        if tools.arguments:
            results.extend(
                _evaluate_tool_arguments(
                    tools, trace, named_invs, unknown_name_invs, by_parent_id, by_call_id
                )
            )
        if tools.ordering:
            results.extend(
                _evaluate_ordering(tools, trace, named_invs, unknown_name_invs)
            )

    if contract.expectations.budgets is not None:
        results.extend(
            _evaluate_budgets(contract.expectations.budgets, trace, primary_events)
        )

    return results


__all__ = [
    "evaluate_assertions",
    "filter_primary_events",
]
