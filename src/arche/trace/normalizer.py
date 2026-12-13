"""Trace normalizer mapping raw stream-json, OTel, and snapshots to NormalizedTrace v0.1."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from arche.adapters.base import RawRunOutput
from arche.contracts.models import Contract
from arche.redaction import has_truncation_marker, redact_secrets, redact_value
from arche.trace.ingest import (
    OtelParseResult,
    OtelRecord,
    StreamJsonParseResult,
    parse_otel_file,
    parse_stream_json,
)
from arche.trace.models import (
    CategoriesCoverage,
    CategoryCoverageStatus,
    EventType,
    EvidenceCoverage,
    EvidenceStatus,
    NormalizedEvent,
    NormalizedTrace,
    ProvenanceInfo,
    ProvenanceMeta,
    SourceCoverage,
    SourceRef,
    SourcesCoverage,
    WorkspaceSnapshot,
)
from arche.trace.snapshot import diff_snapshots


@dataclass
class _DraftEvent:
    """Mutable intermediate event before final sequence_index and evt-NNNN assignment."""

    event_type: EventType
    timestamp: str | None
    session_id: str | None
    turn_id: str | None
    parent_draft: _DraftEvent | None
    tool_call_id: str | None
    capability_name: str | None
    source_adapter: str
    source_ref: SourceRef
    payload: dict[str, Any]
    evidence_status: EvidenceStatus
    field_evidence: dict[str, EvidenceStatus]
    provenance_meta: ProvenanceMeta
    notes_list: list[str] = field(default_factory=list)


def _format_utc(dt: datetime) -> str:
    utc_dt = dt.astimezone(UTC)
    if utc_dt.microsecond == 0:
        return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    if utc_dt.microsecond % 1000 == 0:
        return utc_dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc_dt.microsecond // 1000:03d}Z"
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc_dt.microsecond:06d}Z"


def _normalize_timestamp(raw_ts: Any) -> tuple[str | None, datetime | None]:
    """Normalize ISO-8601 strings, OTel [sec, nsec] HrTime pairs, or epoch numbers to UTC Z."""
    if raw_ts is None or isinstance(raw_ts, bool):
        return None, None

    if isinstance(raw_ts, str):
        stripped = raw_ts.strip()
        if not stripped:
            return None, None
        candidate = stripped[:-1] + "+00:00" if stripped.endswith("Z") else stripped
        try:
            dt = datetime.fromisoformat(candidate)
        except ValueError:
            return None, None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        else:
            dt = dt.astimezone(UTC)
        return _format_utc(dt), dt

    if isinstance(raw_ts, (list, tuple)) and len(raw_ts) == 2:
        sec, nsec = raw_ts[0], raw_ts[1]
        if (
            isinstance(sec, (int, float))
            and not isinstance(sec, bool)
            and isinstance(nsec, (int, float))
            and not isinstance(nsec, bool)
        ):
            try:
                dt = datetime.fromtimestamp(float(sec) + float(nsec) / 1e9, tz=UTC)
                return _format_utc(dt), dt
            except (OSError, OverflowError, ValueError):
                return None, None
        return None, None

    if isinstance(raw_ts, (int, float)):
        val = float(raw_ts)
        if val > 1e15:
            val /= 1e9
        elif val > 1e12:
            val /= 1e3
        try:
            dt = datetime.fromtimestamp(val, tz=UTC)
            return _format_utc(dt), dt
        except (OSError, OverflowError, ValueError):
            return None, None

    return None, None


def _has_truncation_recursive(value: Any) -> bool:
    if isinstance(value, str):
        return has_truncation_marker(value)
    if isinstance(value, dict):
        return any(_has_truncation_recursive(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_truncation_recursive(item) for item in value)
    return False


def _first_int(mapping: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        if key in mapping:
            val = mapping[key]
            if isinstance(val, int) and not isinstance(val, bool):
                return val
    return None


def _first_float(mapping: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        if key in mapping:
            val = mapping[key]
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return float(val)
    return None


def _source_ref_file(path: Path | None, default_name: str) -> str:
    if path is None:
        return default_name
    return f"raw/{path.name}"


def _coverage_from_source(cov: SourceCoverage) -> CategoryCoverageStatus:
    if cov.file_capture == "captured" and cov.parsing == "complete":
        return "complete"
    if cov.parsing == "failed":
        return "unavailable"
    if cov.file_capture == "missing":
        return "unavailable"
    return "partial"


def _extract_otel_record(record: OtelRecord) -> tuple[str, dict[str, Any], str | None, datetime | None]:
    """Extract normalized (event_name, merged_attrs, timestamp_str, dt) from an OTel object."""
    data = record.data
    attrs: dict[str, Any] = {}

    resource = data.get("resource")
    if isinstance(resource, dict) and isinstance(resource.get("attributes"), dict):
        attrs.update(resource["attributes"])

    for key, val in data.items():
        if key not in ("attributes", "resource", "scope", "instrumentationScope"):
            attrs[key] = val

    raw_attrs = data.get("attributes")
    if isinstance(raw_attrs, dict):
        attrs.update(raw_attrs)

    event_name = ""
    for candidate in (
        attrs.get("event.name"),
        attrs.get("event_name"),
        data.get("event_name"),
        data.get("eventName"),
        data.get("name"),
        data.get("type"),
        data.get("body") if isinstance(data.get("body"), str) else None,
    ):
        if isinstance(candidate, str) and candidate.strip():
            event_name = candidate.strip()
            break

    ts_str: str | None = None
    ts_dt: datetime | None = None
    for ts_candidate in (
        attrs.get("start_time"),
        data.get("start_time"),
        data.get("startTime"),
        attrs.get("timestamp"),
        data.get("timestamp"),
        data.get("hrTime"),
        data.get("observedTimestamp"),
        attrs.get("end_time"),
        data.get("end_time"),
    ):
        ts_str, ts_dt = _normalize_timestamp(ts_candidate)
        if ts_str is not None:
            break

    return event_name, attrs, ts_str, ts_dt


def _sanitize_arguments(raw_args: Any) -> tuple[dict[str, Any] | None, EvidenceStatus, bool]:
    """Redact tool arguments and detect truncation markers."""
    if raw_args is None:
        return None, "unknown", False

    if isinstance(raw_args, str):
        trunc = has_truncation_marker(raw_args)
        stripped = raw_args.strip()
        if stripped.startswith("{"):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    raw_args = parsed
            except json.JSONDecodeError:
                pass
        if isinstance(raw_args, str):
            _, was_redacted = redact_secrets(raw_args)
            return None, "redacted" if (was_redacted or trunc) else "unknown", trunc

    if isinstance(raw_args, dict):
        trunc = _has_truncation_recursive(raw_args)
        redacted_dict, was_redacted = redact_value(raw_args)
        ev: EvidenceStatus = "redacted" if (was_redacted or trunc) else "observed"
        return redacted_dict, ev, trunc

    trunc = _has_truncation_recursive(raw_args)
    _, was_redacted = redact_value(raw_args)
    return None, "redacted" if (was_redacted or trunc) else "unknown", trunc


def _sanitize_error_value(raw_err: Any) -> tuple[str | None, EvidenceStatus, bool]:
    if raw_err is None:
        return None, "unknown", False
    if isinstance(raw_err, dict):
        msg = raw_err.get("message") or json.dumps(raw_err, sort_keys=True)
        raw_str = str(msg)
    else:
        raw_str = str(raw_err)
    trunc = has_truncation_marker(raw_str)
    redacted_str, was_redacted = redact_secrets(raw_str)
    ev: EvidenceStatus = "redacted" if (was_redacted or trunc) else "observed"
    return redacted_str, ev, trunc


def _build_workspace_fs_coverage(
    pre_snapshot: WorkspaceSnapshot | None,
    post_snapshot: WorkspaceSnapshot | None,
) -> SourceCoverage:
    if post_snapshot is None:
        return SourceCoverage(
            file_capture="missing",
            parsing="failed",
            warnings=["Post-execution workspace snapshot missing"],
        )

    warnings: list[str] = []
    seen_warnings: set[str] = set()
    for raw_w in (pre_snapshot.warnings if pre_snapshot is not None else []) + post_snapshot.warnings:
        w, _ = redact_secrets(raw_w)
        if w not in seen_warnings:
            seen_warnings.add(w)
            warnings.append(w)

    if pre_snapshot is None:
        warnings.append("Pre-execution workspace snapshot missing")
        parsing: Any = "partial" if post_snapshot.parsing == "complete" else post_snapshot.parsing
        return SourceCoverage(
            file_capture=post_snapshot.file_capture,
            parsing=parsing,
            warnings=warnings,
        )

    if pre_snapshot.file_capture == "missing" or post_snapshot.file_capture == "missing":
        file_capture = "missing"
    elif pre_snapshot.file_capture == "truncated" or post_snapshot.file_capture == "truncated":
        file_capture = "truncated"
    else:
        file_capture = "captured"

    if pre_snapshot.parsing == "failed" or post_snapshot.parsing == "failed":
        parsing = "failed"
    elif pre_snapshot.parsing == "partial" or post_snapshot.parsing == "partial":
        parsing = "partial"
    else:
        parsing = "complete"

    return SourceCoverage(file_capture=file_capture, parsing=parsing, warnings=warnings)


def _normalize_decision(raw_decision: Any) -> str:
    if isinstance(raw_decision, str) and raw_decision in (
        "accept",
        "reject",
        "auto_accept",
        "modify",
    ):
        return raw_decision
    return "unknown"


def _normalize_tool_type(raw_type: Any) -> str:
    if isinstance(raw_type, str) and raw_type in ("native", "mcp"):
        return raw_type
    return "unknown"


def _emit_otel_tool_call_events(
    *,
    draft_events: list[_DraftEvent],
    adapter_name: str,
    otel_file: str,
    record: OtelRecord,
    attrs: dict[str, Any],
    ts_str: str | None,
    session_id: str | None,
    ordering_reliable: bool,
    confidence: Any,
    correlation_status: Any,
    child_correlation_status: Any,
    notes: str | None,
) -> None:
    tool_name_raw = attrs.get("function_name") or attrs.get("tool_name")
    tool_name = str(tool_name_raw) if isinstance(tool_name_raw, str) and tool_name_raw else "unknown"
    turn_id_raw = attrs.get("prompt_id")
    turn_id = str(turn_id_raw) if isinstance(turn_id_raw, str) and turn_id_raw else None
    rec_session = attrs.get("session.id") or attrs.get("session_id") or session_id
    rec_session_str = str(rec_session) if isinstance(rec_session, str) and rec_session else None

    raw_args = attrs.get("function_args") if "function_args" in attrs else attrs.get("arguments")
    args_payload, args_ev, args_trunc = _sanitize_arguments(raw_args)

    tool_type = _normalize_tool_type(attrs.get("tool_type"))
    mcp_server_raw = attrs.get("mcp_server_name")
    mcp_server = str(mcp_server_raw) if isinstance(mcp_server_raw, str) and mcp_server_raw else None

    inv_draft = _DraftEvent(
        event_type="tool_invocation",
        timestamp=ts_str,
        session_id=rec_session_str,
        turn_id=turn_id,
        parent_draft=None,
        tool_call_id=None,
        capability_name=None,
        source_adapter=adapter_name,
        source_ref=SourceRef(
            source_type="otel",
            file=otel_file,
            offset_or_line=record.offset_or_line,
            raw_type="gemini_cli.tool_call",
        ),
        payload={
            "tool_name": tool_name,
            "arguments": args_payload,
            "tool_type": tool_type,
            "mcp_server_name": mcp_server,
        },
        evidence_status="observed",
        field_evidence={
            "tool_name": "observed" if tool_name != "unknown" else "unknown",
            "arguments": args_ev,
            "tool_type": "observed" if tool_type != "unknown" else "unknown",
            "mcp_server_name": "observed" if mcp_server is not None else "unknown",
        },
        provenance_meta=ProvenanceMeta(
            confidence=confidence,
            correlation_status=correlation_status,
            ordering_reliable=ordering_reliable,
            truncated=args_trunc,
            notes=notes,
        ),
    )
    draft_events.append(inv_draft)

    success_val = attrs.get("success") if isinstance(attrs.get("success"), bool) else None
    decision_raw = attrs.get("decision")
    decision_str = _normalize_decision(decision_raw)
    err_raw = attrs.get("error")
    err_str, err_ev, err_trunc = _sanitize_error_value(err_raw)
    err_type_raw = attrs.get("error_type")
    err_type = str(err_type_raw) if isinstance(err_type_raw, str) and err_type_raw else None
    duration_ms = _first_float(attrs, "duration_ms")

    if tool_name == "activate_skill":
        raw_skill = args_payload.get("name") if isinstance(args_payload, dict) else None
        if raw_skill is None and isinstance(args_payload, dict):
            raw_skill = args_payload.get("skill_name")
        skill_name = str(raw_skill) if isinstance(raw_skill, str) and raw_skill else ""
        if skill_name:
            skill_name, skill_redacted = redact_secrets(skill_name)
            skill_ev: EvidenceStatus = "redacted" if (skill_redacted or args_trunc) else "observed"
        else:
            skill_ev = "unknown"

        act_err_ev: EvidenceStatus
        if success_val is True and err_str is None:
            act_err_ev = "unknown"
        elif err_str is not None:
            act_err_ev = err_ev
        else:
            act_err_ev = "unknown"

        act_draft = _DraftEvent(
            event_type="capability_activation",
            timestamp=ts_str,
            session_id=rec_session_str,
            turn_id=turn_id,
            parent_draft=inv_draft,
            tool_call_id=None,
            capability_name=skill_name or None,
            source_adapter=adapter_name,
            source_ref=SourceRef(
                source_type="otel",
                file=otel_file,
                offset_or_line=record.offset_or_line,
                raw_type="gemini_cli.tool_call",
            ),
            payload={
                "skill_name": skill_name,
                "success": success_val,
                "decision": decision_str if decision_raw is not None else None,
                "error": err_str,
            },
            evidence_status="observed",
            field_evidence={
                "skill_name": skill_ev,
                "success": "observed" if success_val is not None else "unknown",
                "decision": "observed" if decision_str != "unknown" else "unknown",
                "error": act_err_ev,
            },
            provenance_meta=ProvenanceMeta(
                confidence=confidence,
                correlation_status=child_correlation_status,
                ordering_reliable=ordering_reliable,
                truncated=args_trunc or err_trunc,
                notes=notes,
            ),
        )
        draft_events.append(act_draft)

    if decision_raw is not None:
        draft_events.append(
            _DraftEvent(
                event_type="approval_event",
                timestamp=ts_str,
                session_id=rec_session_str,
                turn_id=turn_id,
                parent_draft=inv_draft,
                tool_call_id=None,
                capability_name=None,
                source_adapter=adapter_name,
                source_ref=SourceRef(
                    source_type="otel",
                    file=otel_file,
                    offset_or_line=record.offset_or_line,
                    raw_type="gemini_cli.tool_call",
                ),
                payload={
                    "tool_name": tool_name,
                    "decision": decision_str,
                },
                evidence_status="observed",
                field_evidence={
                    "tool_name": "observed" if tool_name != "unknown" else "unknown",
                    "decision": "observed" if decision_str != "unknown" else "unknown",
                },
                provenance_meta=ProvenanceMeta(
                    confidence=confidence,
                    correlation_status=child_correlation_status,
                    ordering_reliable=ordering_reliable,
                    truncated=False,
                    notes=notes,
                ),
            )
        )

    if success_val is True:
        out_raw = attrs.get("output")
        out_trunc = _has_truncation_recursive(out_raw)
        draft_events.append(
            _DraftEvent(
                event_type="tool_result",
                timestamp=ts_str,
                session_id=rec_session_str,
                turn_id=turn_id,
                parent_draft=inv_draft,
                tool_call_id=None,
                capability_name=None,
                source_adapter=adapter_name,
                source_ref=SourceRef(
                    source_type="otel",
                    file=otel_file,
                    offset_or_line=record.offset_or_line,
                    raw_type="gemini_cli.tool_call",
                ),
                payload={
                    "tool_name": tool_name,
                    "status": "success",
                    "duration_ms": duration_ms,
                    "output_truncated": out_trunc or bool(attrs.get("output_truncated", False)),
                },
                evidence_status="observed",
                field_evidence={
                    "tool_name": "observed" if tool_name != "unknown" else "unknown",
                    "status": "observed",
                    "duration_ms": "observed" if duration_ms is not None else "unknown",
                    "output_truncated": "observed",
                },
                provenance_meta=ProvenanceMeta(
                    confidence=confidence,
                    correlation_status=child_correlation_status,
                    ordering_reliable=ordering_reliable,
                    truncated=out_trunc,
                    notes=notes,
                ),
            )
        )
    elif success_val is False or decision_str == "reject" or err_str is not None:
        fail_status = "rejected" if decision_str == "reject" else "error"
        draft_events.append(
            _DraftEvent(
                event_type="tool_failure",
                timestamp=ts_str,
                session_id=rec_session_str,
                turn_id=turn_id,
                parent_draft=inv_draft,
                tool_call_id=None,
                capability_name=None,
                source_adapter=adapter_name,
                source_ref=SourceRef(
                    source_type="otel",
                    file=otel_file,
                    offset_or_line=record.offset_or_line,
                    raw_type="gemini_cli.tool_call",
                ),
                payload={
                    "tool_name": tool_name,
                    "status": fail_status,
                    "error": err_str,
                    "error_type": err_type,
                    "duration_ms": duration_ms,
                },
                evidence_status="observed",
                field_evidence={
                    "tool_name": "observed" if tool_name != "unknown" else "unknown",
                    "status": "observed",
                    "error": err_ev if err_str is not None else "unknown",
                    "error_type": "observed" if err_type is not None else "unknown",
                    "duration_ms": "observed" if duration_ms is not None else "unknown",
                },
                provenance_meta=ProvenanceMeta(
                    confidence=confidence,
                    correlation_status=child_correlation_status,
                    ordering_reliable=ordering_reliable,
                    truncated=err_trunc,
                    notes=notes,
                ),
            )
        )


def normalize_trace(
    raw: RawRunOutput,
    contract: Contract,
    *,
    run_id: str,
    capability_digest: str,
    contract_digest: str,
    pre_snapshot: WorkspaceSnapshot | None = None,
    post_snapshot: WorkspaceSnapshot | None = None,
) -> NormalizedTrace:
    """Normalize raw stream-json, OTel telemetry, and workspace snapshots into NormalizedTrace."""
    sj_result: StreamJsonParseResult = parse_stream_json(
        raw.stream_json_path,
        timed_out=raw.timed_out,
    )
    otel_result: OtelParseResult = parse_otel_file(
        raw.otel_log_path,
        timed_out=raw.timed_out,
    )

    sj_file = _source_ref_file(raw.stream_json_path, "raw/stream_json.jsonl")
    otel_file = _source_ref_file(raw.otel_log_path, "raw/telemetry.log")

    # Pre-scan OTel records
    otel_config_rec: tuple[OtelRecord, dict[str, Any], str | None] | None = None
    otel_api_responses: list[tuple[OtelRecord, dict[str, Any], str | None]] = []
    otel_tool_calls: list[tuple[OtelRecord, dict[str, Any], str | None, datetime | None]] = []
    otel_session_id: str | None = None
    otel_model_name: str | None = None
    otel_cli_version: str | None = None

    for rec in otel_result.records:
        ev_name, attrs, ts_str, ts_dt = _extract_otel_record(rec)
        if otel_session_id is None:
            cand_sess = attrs.get("session.id") or attrs.get("session_id")
            if isinstance(cand_sess, str) and cand_sess:
                otel_session_id = cand_sess
        if otel_model_name is None:
            cand_model = attrs.get("model") or attrs.get("gen_ai.request.model")
            if isinstance(cand_model, str) and cand_model:
                otel_model_name = cand_model
        if otel_cli_version is None:
            cand_ver = (
                attrs.get("cli_version")
                or attrs.get("host_cli_version")
                or attrs.get("service.version")
            )
            if isinstance(cand_ver, str) and cand_ver:
                otel_cli_version = cand_ver

        if ev_name == "gemini_cli.config":
            if otel_config_rec is None:
                otel_config_rec = (rec, attrs, ts_str)
        elif ev_name == "gemini_cli.user_prompt":
            # Prompt text is strictly never copied into NormalizedTrace.
            continue
        elif ev_name == "gemini_cli.api_request":
            continue
        elif ev_name == "gemini_cli.api_response":
            otel_api_responses.append((rec, attrs, ts_str))
        elif ev_name == "gemini_cli.tool_call":
            otel_tool_calls.append((rec, attrs, ts_str, ts_dt))

    # Determine primary session_id and model_name
    session_id: str | None = None
    model_name: str | None = None
    for sj_rec in sj_result.records:
        if sj_rec.raw_type == "init":
            if isinstance(sj_rec.data.get("session_id"), str) and sj_rec.data["session_id"]:
                session_id = sj_rec.data["session_id"]
            if isinstance(sj_rec.data.get("model"), str) and sj_rec.data["model"]:
                model_name = sj_rec.data["model"]
            break
    if session_id is None:
        session_id = otel_session_id
    if model_name is None:
        model_name = otel_model_name

    draft_events: list[_DraftEvent] = []
    session_start_draft: _DraftEvent | None = None
    session_end_draft: _DraftEvent | None = None
    sj_token_usage_draft: _DraftEvent | None = None
    otel_token_usage_drafts: list[_DraftEvent] = []

    stream_json_available = sj_result.file_capture != "missing" and len(sj_result.records) > 0
    stream_json_tool_names: list[str] = []
    sj_inv_by_tool_id: dict[str, list[tuple[dict[str, Any], _DraftEvent, _DraftEvent | None]]] = {}

    # 1. Process stream-json records in emission order
    for sj_rec in sj_result.records:
        data = sj_rec.data
        ts_str, _ = _normalize_timestamp(data.get("timestamp"))
        rec_session = data.get("session_id")
        rec_session_str = (
            rec_session if isinstance(rec_session, str) and rec_session else session_id
        )

        if sj_rec.raw_type == "init":
            init_model = data.get("model") if isinstance(data.get("model"), str) else model_name
            session_start_draft = _DraftEvent(
                event_type="session_start",
                timestamp=ts_str,
                session_id=rec_session_str,
                turn_id=None,
                parent_draft=None,
                tool_call_id=None,
                capability_name=None,
                source_adapter=raw.adapter_name,
                source_ref=SourceRef(
                    source_type="stream_json",
                    file=sj_file,
                    offset_or_line=sj_rec.line_number,
                    raw_type="init",
                ),
                payload={
                    "model": init_model,
                    "approval_mode": None,
                    "sandbox_enabled": None,
                    "mcp_servers": None,
                },
                evidence_status="observed",
                field_evidence={
                    "model": "observed" if init_model is not None else "unknown",
                    "approval_mode": "unknown",
                    "sandbox_enabled": "unknown",
                    "mcp_servers": "unknown",
                },
                provenance_meta=ProvenanceMeta(
                    confidence="direct",
                    correlation_status="none",
                    ordering_reliable=True,
                    truncated=False,
                    notes=(
                        "OTel unavailable; OTel-only config fields remain unknown."
                        if otel_config_rec is None
                        else None
                    ),
                ),
            )
            draft_events.append(session_start_draft)

        elif sj_rec.raw_type == "message":
            role = data.get("role")
            if role == "user":
                # Never copy user prompts into NormalizedTrace.
                continue
            msg_model = data.get("model") if isinstance(data.get("model"), str) else model_name
            raw_content = data.get("content") if "content" in data else data.get("text")
            content_trunc = _has_truncation_recursive(raw_content)
            status_code = _first_int(data, "status_code")
            finish_reasons = (
                data.get("finish_reasons")
                if isinstance(data.get("finish_reasons"), list)
                else None
            )
            draft_events.append(
                _DraftEvent(
                    event_type="model_response",
                    timestamp=ts_str,
                    session_id=rec_session_str,
                    turn_id=None,
                    parent_draft=None,
                    tool_call_id=None,
                    capability_name=None,
                    source_adapter=raw.adapter_name,
                    source_ref=SourceRef(
                        source_type="stream_json",
                        file=sj_file,
                        offset_or_line=sj_rec.line_number,
                        raw_type="message",
                    ),
                    payload={
                        "model": msg_model,
                        "status_code": status_code,
                        "finish_reasons": finish_reasons,
                        "text_present": bool(raw_content),
                    },
                    evidence_status="observed",
                    field_evidence={
                        "model": "observed" if msg_model is not None else "unknown",
                        "status_code": "observed" if status_code is not None else "unknown",
                        "finish_reasons": "observed" if finish_reasons is not None else "unknown",
                        "text_present": "observed",
                    },
                    provenance_meta=ProvenanceMeta(
                        confidence="direct",
                        correlation_status="none",
                        ordering_reliable=True,
                        truncated=content_trunc,
                    ),
                )
            )

        elif sj_rec.raw_type == "tool_use":
            tool_name_raw = data.get("tool_name")
            tool_name = (
                tool_name_raw if isinstance(tool_name_raw, str) and tool_name_raw else "unknown"
            )
            tool_id_raw = data.get("tool_id") or data.get("tool_call_id")
            tool_id = str(tool_id_raw) if isinstance(tool_id_raw, str) and tool_id_raw else None

            raw_args = (
                data.get("parameters") if "parameters" in data else data.get("arguments")
            )
            args_payload, args_ev, args_trunc = _sanitize_arguments(raw_args)

            # Deduplicate identical duplicate tool_id records; preserve & flag distinct ones.
            dup_note: str | None = None
            if tool_id is not None and tool_id in sj_inv_by_tool_id:
                existing_entries = sj_inv_by_tool_id[tool_id]
                is_identical = any(
                    prev_data.get("tool_name") == data.get("tool_name")
                    and prev_data.get("parameters") == data.get("parameters")
                    and prev_data.get("arguments") == data.get("arguments")
                    for prev_data, _, _ in existing_entries
                )
                if is_identical:
                    continue
                dup_note = f"Duplicate tool_id '{tool_id}' with distinct payload preserved."
                for _, prev_inv, _ in existing_entries:
                    prev_inv.notes_list.append(dup_note)

            stream_json_tool_names.append(tool_name)
            inv_draft = _DraftEvent(
                event_type="tool_invocation",
                timestamp=ts_str,
                session_id=rec_session_str,
                turn_id=None,
                parent_draft=None,
                tool_call_id=tool_id,
                capability_name=None,
                source_adapter=raw.adapter_name,
                source_ref=SourceRef(
                    source_type="stream_json",
                    file=sj_file,
                    offset_or_line=sj_rec.line_number,
                    raw_type="tool_use",
                ),
                payload={
                    "tool_name": tool_name,
                    "arguments": args_payload,
                    "tool_type": "unknown",
                    "mcp_server_name": None,
                },
                evidence_status="observed",
                field_evidence={
                    "tool_name": "observed" if tool_name != "unknown" else "unknown",
                    "arguments": args_ev,
                    "tool_type": "unknown",
                    "mcp_server_name": "unknown",
                },
                provenance_meta=ProvenanceMeta(
                    confidence="direct",
                    correlation_status="direct" if tool_id is not None else "none",
                    ordering_reliable=True,
                    truncated=args_trunc,
                    notes=(
                        "OTel unavailable; OTel-only fields remain unknown."
                        if otel_result.file_capture == "missing"
                        else None
                    ),
                ),
                notes_list=[dup_note] if dup_note else [],
            )
            draft_events.append(inv_draft)

            act_draft: _DraftEvent | None = None
            if tool_name == "activate_skill":
                raw_skill = args_payload.get("name") if isinstance(args_payload, dict) else None
                if raw_skill is None and isinstance(args_payload, dict):
                    raw_skill = args_payload.get("skill_name")
                skill_name = str(raw_skill) if isinstance(raw_skill, str) and raw_skill else ""
                if skill_name:
                    skill_name, skill_redacted = redact_secrets(skill_name)
                    skill_ev: EvidenceStatus = (
                        "redacted" if (skill_redacted or args_trunc) else "observed"
                    )
                else:
                    skill_ev = "unknown"
                act_draft = _DraftEvent(
                    event_type="capability_activation",
                    timestamp=ts_str,
                    session_id=rec_session_str,
                    turn_id=None,
                    parent_draft=inv_draft,
                    tool_call_id=tool_id,
                    capability_name=skill_name or None,
                    source_adapter=raw.adapter_name,
                    source_ref=SourceRef(
                        source_type="stream_json",
                        file=sj_file,
                        offset_or_line=sj_rec.line_number,
                        raw_type="tool_use",
                    ),
                    payload={
                        "skill_name": skill_name,
                        "success": None,
                        "decision": None,
                        "error": None,
                    },
                    evidence_status="observed",
                    field_evidence={
                        "skill_name": skill_ev,
                        "success": "unknown",
                        "decision": "unknown",
                        "error": "unknown",
                    },
                    provenance_meta=ProvenanceMeta(
                        confidence="direct",
                        correlation_status="direct" if tool_id is not None else "none",
                        ordering_reliable=True,
                        truncated=args_trunc,
                    ),
                )
                draft_events.append(act_draft)

            if tool_id is not None:
                sj_inv_by_tool_id.setdefault(tool_id, []).append((data, inv_draft, act_draft))

        elif sj_rec.raw_type == "tool_result":
            tool_id_raw = data.get("tool_id") or data.get("tool_call_id")
            tool_id = str(tool_id_raw) if isinstance(tool_id_raw, str) and tool_id_raw else None

            parent_inv: _DraftEvent | None = None
            paired_act: _DraftEvent | None = None
            if tool_id is not None and tool_id in sj_inv_by_tool_id:
                _, parent_inv, paired_act = sj_inv_by_tool_id[tool_id][-1]

            tool_name_raw = data.get("tool_name")
            if isinstance(tool_name_raw, str) and tool_name_raw:
                tool_name = tool_name_raw
            elif parent_inv is not None:
                tool_name = str(parent_inv.payload.get("tool_name", "unknown"))
            else:
                tool_name = "unknown"

            status_raw = str(data.get("status", "")).lower()
            err_raw = data.get("error")
            duration_ms = _first_float(data, "duration_ms")
            output_raw = data.get("output")
            output_trunc = _has_truncation_recursive(output_raw) or bool(
                data.get("output_truncated", False)
            )

            is_success = status_raw == "success" and err_raw is None
            is_failure = status_raw in ("error", "failed", "rejected") or err_raw is not None

            if is_success:
                if paired_act is not None:
                    paired_act.payload["success"] = True
                    paired_act.field_evidence["success"] = "observed"
                    # error field_evidence updated below once coverage is finalized
                    paired_act.payload["error"] = None
                draft_events.append(
                    _DraftEvent(
                        event_type="tool_result",
                        timestamp=ts_str,
                        session_id=rec_session_str,
                        turn_id=None,
                        parent_draft=parent_inv,
                        tool_call_id=tool_id,
                        capability_name=None,
                        source_adapter=raw.adapter_name,
                        source_ref=SourceRef(
                            source_type="stream_json",
                            file=sj_file,
                            offset_or_line=sj_rec.line_number,
                            raw_type="tool_result",
                        ),
                        payload={
                            "tool_name": tool_name,
                            "status": "success",
                            "duration_ms": duration_ms,
                            "output_truncated": output_trunc,
                        },
                        evidence_status="observed",
                        field_evidence={
                            "tool_name": "observed" if tool_name != "unknown" else "unknown",
                            "status": "observed",
                            "duration_ms": "observed" if duration_ms is not None else "unknown",
                            "output_truncated": "observed",
                        },
                        provenance_meta=ProvenanceMeta(
                            confidence="direct" if parent_inv is not None else "uncorrelated",
                            correlation_status="direct" if parent_inv is not None else "none",
                            ordering_reliable=True,
                            truncated=output_trunc,
                        ),
                    )
                )
            elif is_failure:
                err_str, err_ev, err_trunc = _sanitize_error_value(err_raw)
                err_type_raw = data.get("error_type")
                err_type = (
                    str(err_type_raw) if isinstance(err_type_raw, str) and err_type_raw else None
                )
                fail_status = "rejected" if status_raw == "rejected" else "error"
                if paired_act is not None:
                    paired_act.payload["success"] = False
                    paired_act.field_evidence["success"] = "observed"
                    paired_act.payload["error"] = err_str
                    paired_act.field_evidence["error"] = (
                        err_ev if err_str is not None else "unknown"
                    )
                    if err_trunc:
                        paired_act.provenance_meta.truncated = True
                draft_events.append(
                    _DraftEvent(
                        event_type="tool_failure",
                        timestamp=ts_str,
                        session_id=rec_session_str,
                        turn_id=None,
                        parent_draft=parent_inv,
                        tool_call_id=tool_id,
                        capability_name=None,
                        source_adapter=raw.adapter_name,
                        source_ref=SourceRef(
                            source_type="stream_json",
                            file=sj_file,
                            offset_or_line=sj_rec.line_number,
                            raw_type="tool_result",
                        ),
                        payload={
                            "tool_name": tool_name,
                            "status": fail_status,
                            "error": err_str,
                            "error_type": err_type,
                            "duration_ms": duration_ms,
                        },
                        evidence_status="observed",
                        field_evidence={
                            "tool_name": "observed" if tool_name != "unknown" else "unknown",
                            "status": "observed",
                            "error": err_ev if err_str is not None else "unknown",
                            "error_type": "observed" if err_type is not None else "unknown",
                            "duration_ms": "observed" if duration_ms is not None else "unknown",
                        },
                        provenance_meta=ProvenanceMeta(
                            confidence="direct" if parent_inv is not None else "uncorrelated",
                            correlation_status="direct" if parent_inv is not None else "none",
                            ordering_reliable=True,
                            truncated=err_trunc or output_trunc,
                        ),
                    )
                )

        elif sj_rec.raw_type == "result":
            stats = data.get("stats")
            if isinstance(stats, dict):
                in_tok = _first_int(stats, "input_tokens", "input")
                out_tok = _first_int(stats, "output_tokens", "output")
                cached_tok = _first_int(stats, "cached_tokens", "cached")
                thoughts_tok = _first_int(stats, "thoughts_tokens", "thoughts")
                tool_tok = _first_int(stats, "tool_tokens", "tool")
                total_tok = _first_int(stats, "total_tokens", "total")
                if any(
                    v is not None
                    for v in (in_tok, out_tok, cached_tok, thoughts_tok, tool_tok, total_tok)
                ):
                    sj_token_usage_draft = _DraftEvent(
                        event_type="token_usage",
                        timestamp=ts_str,
                        session_id=rec_session_str,
                        turn_id=None,
                        parent_draft=None,
                        tool_call_id=None,
                        capability_name=None,
                        source_adapter=raw.adapter_name,
                        source_ref=SourceRef(
                            source_type="stream_json",
                            file=sj_file,
                            offset_or_line=sj_rec.line_number,
                            raw_type="result",
                        ),
                        payload={
                            "input_tokens": in_tok,
                            "output_tokens": out_tok,
                            "cached_tokens": cached_tok,
                            "thoughts_tokens": thoughts_tok,
                            "tool_tokens": tool_tok,
                            "total_tokens": total_tok,
                        },
                        evidence_status="observed",
                        field_evidence={
                            "input_tokens": "observed" if in_tok is not None else "unknown",
                            "output_tokens": "observed" if out_tok is not None else "unknown",
                            "cached_tokens": "observed" if cached_tok is not None else "unknown",
                            "thoughts_tokens": "observed" if thoughts_tok is not None else "unknown",
                            "tool_tokens": "observed" if tool_tok is not None else "unknown",
                            "total_tokens": "observed" if total_tok is not None else "unknown",
                        },
                        provenance_meta=ProvenanceMeta(
                            confidence="direct",
                            correlation_status="none",
                            ordering_reliable=True,
                            truncated=False,
                        ),
                    )
                    draft_events.append(sj_token_usage_draft)

            res_status_raw = str(data.get("status", "")).lower()
            if raw.timed_out:
                end_status = "timeout"
            elif res_status_raw in ("success", "error", "timeout"):
                end_status = res_status_raw
            elif raw.exit_code == 0:
                end_status = "success"
            elif raw.exit_code is not None:
                end_status = "error"
            else:
                end_status = "unknown"

            term_reason_raw = data.get("terminate_reason")
            term_reason = (
                redact_secrets(str(term_reason_raw))[0]
                if term_reason_raw is not None
                else ("timeout" if raw.timed_out else None)
            )
            session_end_draft = _DraftEvent(
                event_type="session_end",
                timestamp=ts_str,
                session_id=rec_session_str,
                turn_id=None,
                parent_draft=None,
                tool_call_id=None,
                capability_name=None,
                source_adapter=raw.adapter_name,
                source_ref=SourceRef(
                    source_type="stream_json",
                    file=sj_file,
                    offset_or_line=sj_rec.line_number,
                    raw_type="result",
                ),
                payload={
                    "exit_code": raw.exit_code,
                    "terminate_reason": term_reason,
                    "status": end_status,
                },
                evidence_status="observed",
                field_evidence={
                    "exit_code": "observed" if raw.exit_code is not None else "unknown",
                    "terminate_reason": "observed" if term_reason is not None else "unknown",
                    "status": "observed" if end_status != "unknown" else "unknown",
                },
                provenance_meta=ProvenanceMeta(
                    confidence="direct",
                    correlation_status="none",
                    ordering_reliable=True,
                    truncated=False,
                ),
            )

    # 2. Enrich or emit session_start from gemini_cli.config
    if otel_config_rec is not None:
        cfg_rec, cfg_attrs, cfg_ts = otel_config_rec
        cfg_model = cfg_attrs.get("model") if isinstance(cfg_attrs.get("model"), str) else None
        cfg_approval = (
            cfg_attrs.get("approval_mode")
            or cfg_attrs.get("active_approval_mode")
        )
        cfg_approval_str = str(cfg_approval) if isinstance(cfg_approval, str) and cfg_approval else None
        cfg_sandbox = (
            cfg_attrs.get("sandbox_enabled")
            if isinstance(cfg_attrs.get("sandbox_enabled"), bool)
            else None
        )
        raw_mcp = cfg_attrs.get("mcp_servers")
        cfg_mcp: list[str] | None = None
        if isinstance(raw_mcp, list):
            cfg_mcp = [str(item) for item in raw_mcp]
        elif isinstance(raw_mcp, str):
            cfg_mcp = [part.strip() for part in raw_mcp.split(",") if part.strip()]

        if session_start_draft is not None:
            if session_start_draft.payload.get("model") is None and cfg_model is not None:
                session_start_draft.payload["model"] = cfg_model
                session_start_draft.field_evidence["model"] = "observed"
            if cfg_approval_str is not None:
                session_start_draft.payload["approval_mode"] = cfg_approval_str
                session_start_draft.field_evidence["approval_mode"] = "observed"
            if cfg_sandbox is not None:
                session_start_draft.payload["sandbox_enabled"] = cfg_sandbox
                session_start_draft.field_evidence["sandbox_enabled"] = "observed"
            if cfg_mcp is not None:
                session_start_draft.payload["mcp_servers"] = cfg_mcp
                session_start_draft.field_evidence["mcp_servers"] = "observed"
            session_start_draft.provenance_meta.notes = "Enriched with OTel gemini_cli.config."
        else:
            session_start_draft = _DraftEvent(
                event_type="session_start",
                timestamp=cfg_ts,
                session_id=session_id,
                turn_id=None,
                parent_draft=None,
                tool_call_id=None,
                capability_name=None,
                source_adapter=raw.adapter_name,
                source_ref=SourceRef(
                    source_type="otel",
                    file=otel_file,
                    offset_or_line=cfg_rec.offset_or_line,
                    raw_type="gemini_cli.config",
                ),
                payload={
                    "model": cfg_model,
                    "approval_mode": cfg_approval_str,
                    "sandbox_enabled": cfg_sandbox,
                    "mcp_servers": cfg_mcp,
                },
                evidence_status="observed",
                field_evidence={
                    "model": "observed" if cfg_model is not None else "unknown",
                    "approval_mode": "observed" if cfg_approval_str is not None else "unknown",
                    "sandbox_enabled": "observed" if cfg_sandbox is not None else "unknown",
                    "mcp_servers": "observed" if cfg_mcp is not None else "unknown",
                },
                provenance_meta=ProvenanceMeta(
                    confidence="direct",
                    correlation_status="none",
                    ordering_reliable=True,
                    truncated=False,
                ),
            )
            draft_events.insert(0, session_start_draft)

    # 3. Emit OTel api_response events (model_response + token_usage)
    for api_rec, api_attrs, api_ts in otel_api_responses:
        api_model_raw = api_attrs.get("model") or api_attrs.get("gen_ai.request.model") or model_name
        api_model = str(api_model_raw) if isinstance(api_model_raw, str) and api_model_raw else None
        status_code = _first_int(api_attrs, "status_code", "http.status_code")
        finish_raw = api_attrs.get("finish_reasons") or api_attrs.get("gen_ai.response.finish_reasons")
        finish_reasons = [str(x) for x in finish_raw] if isinstance(finish_raw, list) else None
        turn_raw = api_attrs.get("prompt_id")
        turn_id = str(turn_raw) if isinstance(turn_raw, str) and turn_raw else None

        draft_events.append(
            _DraftEvent(
                event_type="model_response",
                timestamp=api_ts,
                session_id=session_id,
                turn_id=turn_id,
                parent_draft=None,
                tool_call_id=None,
                capability_name=None,
                source_adapter=raw.adapter_name,
                source_ref=SourceRef(
                    source_type="otel",
                    file=otel_file,
                    offset_or_line=api_rec.offset_or_line,
                    raw_type="gemini_cli.api_response",
                ),
                payload={
                    "model": api_model,
                    "status_code": status_code,
                    "finish_reasons": finish_reasons,
                    "text_present": bool(api_attrs.get("text_present", False)),
                },
                evidence_status="observed",
                field_evidence={
                    "model": "observed" if api_model is not None else "unknown",
                    "status_code": "observed" if status_code is not None else "unknown",
                    "finish_reasons": "observed" if finish_reasons is not None else "unknown",
                    "text_present": "observed",
                },
                provenance_meta=ProvenanceMeta(
                    confidence="direct",
                    correlation_status="none",
                    ordering_reliable=True,
                    truncated=False,
                ),
            )
        )

        in_tok = _first_int(
            api_attrs, "input_token_count", "input_tokens", "gen_ai.usage.input_tokens"
        )
        out_tok = _first_int(
            api_attrs, "output_token_count", "output_tokens", "gen_ai.usage.output_tokens"
        )
        cached_tok = _first_int(api_attrs, "cached_content_token_count", "cached_tokens")
        thoughts_tok = _first_int(api_attrs, "thoughts_token_count", "thoughts_tokens")
        tool_tok = _first_int(api_attrs, "tool_token_count", "tool_tokens")
        total_tok = _first_int(api_attrs, "total_token_count", "total_tokens")

        if any(
            v is not None
            for v in (in_tok, out_tok, cached_tok, thoughts_tok, tool_tok, total_tok)
        ):
            tok_draft = _DraftEvent(
                event_type="token_usage",
                timestamp=api_ts,
                session_id=session_id,
                turn_id=turn_id,
                parent_draft=None,
                tool_call_id=None,
                capability_name=None,
                source_adapter=raw.adapter_name,
                source_ref=SourceRef(
                    source_type="otel",
                    file=otel_file,
                    offset_or_line=api_rec.offset_or_line,
                    raw_type="gemini_cli.api_response",
                ),
                payload={
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "cached_tokens": cached_tok,
                    "thoughts_tokens": thoughts_tok,
                    "tool_tokens": tool_tok,
                    "total_tokens": total_tok,
                },
                evidence_status="observed",
                field_evidence={
                    "input_tokens": "observed" if in_tok is not None else "unknown",
                    "output_tokens": "observed" if out_tok is not None else "unknown",
                    "cached_tokens": "observed" if cached_tok is not None else "unknown",
                    "thoughts_tokens": "observed" if thoughts_tok is not None else "unknown",
                    "tool_tokens": "observed" if tool_tok is not None else "unknown",
                    "total_tokens": "observed" if total_tok is not None else "unknown",
                },
                provenance_meta=ProvenanceMeta(
                    confidence="direct",
                    correlation_status="none",
                    ordering_reliable=True,
                    truncated=False,
                ),
            )
            otel_token_usage_drafts.append(tok_draft)
            draft_events.append(tok_draft)

    # 4. OTel tool_call correlation & secondary fallback (ADR-004)
    if otel_tool_calls:
        ts_dts = [dt for _, _, _, dt in otel_tool_calls]
        if any(dt is None for dt in ts_dts) or len(set(ts_dts)) < len(otel_tool_calls):
            otel_ordering_reliable = False
        else:
            otel_ordering_reliable = True

        if not stream_json_available:
            # Secondary fallback: sort by start_time, tie-break by file offset
            max_dt = datetime.max.replace(tzinfo=UTC)
            sorted_otel_tools = sorted(
                otel_tool_calls,
                key=lambda item: (item[3] if item[3] is not None else max_dt, item[0].offset_or_line),
            )
            for rec, attrs, ts_str, _ in sorted_otel_tools:
                _emit_otel_tool_call_events(
                    draft_events=draft_events,
                    adapter_name=raw.adapter_name,
                    otel_file=otel_file,
                    record=rec,
                    attrs=attrs,
                    ts_str=ts_str,
                    session_id=session_id,
                    ordering_reliable=otel_ordering_reliable,
                    confidence="direct",
                    correlation_status="none",
                    child_correlation_status="direct",
                    notes="stream-json unavailable; OTel used as secondary fallback.",
                )
        else:
            # stream-json is primary; check direct tool_call_id match or preserve uncorrelated
            otel_tool_names: list[str] = []
            unmatched_otel: list[tuple[OtelRecord, dict[str, Any], str | None]] = []

            for rec, attrs, ts_str, _ in otel_tool_calls:
                otel_tid_raw = attrs.get("tool_id") or attrs.get("tool_call_id")
                otel_tid = (
                    str(otel_tid_raw)
                    if isinstance(otel_tid_raw, str) and otel_tid_raw
                    else None
                )
                if otel_tid is not None and otel_tid in sj_inv_by_tool_id:
                    # Direct ID match: enrich stream-json tool_invocation + emit approval_event
                    _, inv_draft, act_draft = sj_inv_by_tool_id[otel_tid][-1]
                    tool_type = _normalize_tool_type(attrs.get("tool_type"))
                    mcp_server_raw = attrs.get("mcp_server_name")
                    mcp_server = (
                        str(mcp_server_raw)
                        if isinstance(mcp_server_raw, str) and mcp_server_raw
                        else None
                    )
                    turn_raw = attrs.get("prompt_id")
                    turn_id = str(turn_raw) if isinstance(turn_raw, str) and turn_raw else None
                    if tool_type != "unknown":
                        inv_draft.payload["tool_type"] = tool_type
                        inv_draft.field_evidence["tool_type"] = "observed"
                    if mcp_server is not None:
                        inv_draft.payload["mcp_server_name"] = mcp_server
                        inv_draft.field_evidence["mcp_server_name"] = "observed"
                    if turn_id is not None:
                        inv_draft.turn_id = turn_id

                    decision_raw = attrs.get("decision")
                    if decision_raw is not None:
                        decision_str = _normalize_decision(decision_raw)
                        if act_draft is not None:
                            act_draft.payload["decision"] = decision_str
                            act_draft.field_evidence["decision"] = (
                                "observed" if decision_str != "unknown" else "unknown"
                            )
                        draft_events.append(
                            _DraftEvent(
                                event_type="approval_event",
                                timestamp=ts_str,
                                session_id=session_id,
                                turn_id=turn_id,
                                parent_draft=inv_draft,
                                tool_call_id=otel_tid,
                                capability_name=None,
                                source_adapter=raw.adapter_name,
                                source_ref=SourceRef(
                                    source_type="otel",
                                    file=otel_file,
                                    offset_or_line=rec.offset_or_line,
                                    raw_type="gemini_cli.tool_call",
                                ),
                                payload={
                                    "tool_name": inv_draft.payload["tool_name"],
                                    "decision": decision_str,
                                },
                                evidence_status="observed",
                                field_evidence={
                                    "tool_name": "observed",
                                    "decision": "observed"
                                    if decision_str != "unknown"
                                    else "unknown",
                                },
                                provenance_meta=ProvenanceMeta(
                                    confidence="direct",
                                    correlation_status="direct",
                                    ordering_reliable=True,
                                    truncated=False,
                                ),
                            )
                        )
                else:
                    name_raw = attrs.get("function_name") or attrs.get("tool_name")
                    otel_tool_names.append(
                        str(name_raw) if isinstance(name_raw, str) and name_raw else "unknown"
                    )
                    unmatched_otel.append((rec, attrs, ts_str))

            if unmatched_otel:
                sj_complete = (
                    sj_result.file_capture == "captured" and sj_result.parsing == "complete"
                )
                has_discrepancy = sj_complete and (
                    Counter(stream_json_tool_names) != Counter(otel_tool_names)
                )
                if has_discrepancy:
                    note = (
                        "Cross-source discrepancy: complete stream-json recorded "
                        f"{len(stream_json_tool_names)} tool call(s) whereas OTel recorded "
                        f"{len(otel_tool_names)} uncorrelated tool_call(s); stream-json remains "
                        "authoritative."
                    )
                else:
                    note = (
                        "Uncorrelated OTel tool_call preserved independently "
                        "(OTel lacks tool_call_id)."
                    )
                for rec, attrs, ts_str in unmatched_otel:
                    _emit_otel_tool_call_events(
                        draft_events=draft_events,
                        adapter_name=raw.adapter_name,
                        otel_file=otel_file,
                        record=rec,
                        attrs=attrs,
                        ts_str=ts_str,
                        session_id=session_id,
                        ordering_reliable=otel_ordering_reliable,
                        confidence="uncorrelated",
                        correlation_status="uncorrelated",
                        child_correlation_status="uncorrelated",
                        notes=note,
                    )

    # 5. Ensure session_end and execution_timing are emitted
    if session_end_draft is None:
        if raw.timed_out:
            end_status = "timeout"
        elif raw.exit_code == 0:
            end_status = "success"
        elif raw.exit_code is not None:
            end_status = "error"
        else:
            end_status = "unknown"

        term_reason = (
            "timeout"
            if raw.timed_out
            else (redact_secrets(raw.error_message)[0] if raw.error_message else None)
        )
        session_end_draft = _DraftEvent(
            event_type="session_end",
            timestamp=None,
            session_id=session_id,
            turn_id=None,
            parent_draft=None,
            tool_call_id=None,
            capability_name=None,
            source_adapter=raw.adapter_name,
            source_ref=SourceRef(
                source_type="runner",
                file="runner",
                offset_or_line=None,
                raw_type="process_exit",
            ),
            payload={
                "exit_code": raw.exit_code,
                "terminate_reason": term_reason,
                "status": end_status,
            },
            evidence_status="observed" if (raw.exit_code is not None or raw.timed_out) else "unknown",
            field_evidence={
                "exit_code": "observed" if raw.exit_code is not None else "unknown",
                "terminate_reason": "observed" if term_reason is not None else "unknown",
                "status": "observed" if end_status != "unknown" else "unknown",
            },
            provenance_meta=ProvenanceMeta(
                confidence="direct",
                correlation_status="none",
                ordering_reliable=True,
                truncated=False,
            ),
        )
    draft_events.append(session_end_draft)

    draft_events.append(
        _DraftEvent(
            event_type="execution_timing",
            timestamp=None,
            session_id=session_id,
            turn_id=None,
            parent_draft=None,
            tool_call_id=None,
            capability_name=None,
            source_adapter=raw.adapter_name,
            source_ref=SourceRef(
                source_type="runner",
                file="runner",
                offset_or_line=None,
                raw_type="runner_timing",
            ),
            payload={
                "scope": "run",
                "duration_ms": float(raw.duration_ms),
            },
            evidence_status="observed",
            field_evidence={
                "scope": "observed",
                "duration_ms": "observed",
            },
            provenance_meta=ProvenanceMeta(
                confidence="direct",
                correlation_status="none",
                ordering_reliable=True,
                truncated=False,
            ),
        )
    )

    # 6. Compute 5-dimensional evidence_coverage
    sj_cov = SourceCoverage(
        file_capture=sj_result.file_capture,
        parsing=sj_result.parsing,
        warnings=[redact_secrets(w)[0] for w in sj_result.warnings],
    )
    otel_cov = SourceCoverage(
        file_capture=otel_result.file_capture,
        parsing=otel_result.parsing,
        warnings=[redact_secrets(w)[0] for w in otel_result.warnings],
    )
    ws_cov = _build_workspace_fs_coverage(pre_snapshot, post_snapshot)

    tool_auth_cov = sj_cov if stream_json_available else otel_cov
    activation_cov = _coverage_from_source(tool_auth_cov)
    tool_inv_cov = _coverage_from_source(tool_auth_cov)
    tool_res_cov = _coverage_from_source(tool_auth_cov)
    approval_cov = _coverage_from_source(otel_cov)
    artifact_cov = _coverage_from_source(ws_cov)

    if (
        sj_token_usage_draft is not None
        and sj_token_usage_draft.field_evidence.get("total_tokens") == "observed"
    ):
        token_cov: CategoryCoverageStatus = (
            "complete"
            if (sj_cov.file_capture == "captured" and sj_cov.parsing == "complete")
            else "partial"
        )
    elif otel_token_usage_drafts:
        token_cov = _coverage_from_source(otel_cov)
    else:
        token_cov = "unavailable"

    evidence_coverage = EvidenceCoverage(
        sources=SourcesCoverage(
            stream_json=sj_cov,
            otel_telemetry=otel_cov,
            workspace_fs=ws_cov,
        ),
        categories=CategoriesCoverage(
            activation=activation_cov,
            tool_invocation=tool_inv_cov,
            tool_result=tool_res_cov,
            token_usage=token_cov,
            approval_event=approval_cov,
            artifact_event=artifact_cov,
        ),
    )

    # Enforce strict absent rule on capability_activation error field when success is True
    for draft in draft_events:
        if (
            draft.event_type == "capability_activation"
            and draft.payload.get("success") is True
            and draft.payload.get("error") is None
        ):
            draft.field_evidence["error"] = (
                "absent" if activation_cov == "complete" else "unknown"
            )

    # 7. Emit artifact_events and build provenance.artifact_digests
    target_paths = [spec.path for spec in contract.expectations.artifacts]
    artifact_digests: dict[str, str | None] = {}

    if post_snapshot is not None:
        diffs = diff_snapshots(pre_snapshot, post_snapshot, target_paths=target_paths)
        for diff in diffs:
            artifact_digests[diff.path] = diff.sha256
            if diff.operation == "absent":
                ev_status: EvidenceStatus = (
                    "absent" if artifact_cov == "complete" else "unknown"
                )
            elif diff.operation == "unknown":
                ev_status = "unknown"
            else:
                ev_status = "observed"

            sha_ev: EvidenceStatus
            size_ev: EvidenceStatus
            if diff.sha256 is not None:
                sha_ev = "observed"
            elif diff.operation in ("absent", "deleted") and artifact_cov == "complete":
                sha_ev = "absent"
            else:
                sha_ev = "unknown"

            if diff.size_bytes is not None:
                size_ev = "observed"
            elif diff.operation in ("absent", "deleted") and artifact_cov == "complete":
                size_ev = "absent"
            else:
                size_ev = "unknown"

            exists_ev: EvidenceStatus
            if diff.symlink_violation:
                exists_ev = "unknown"
            elif diff.exists or diff.operation != "unknown":
                exists_ev = "observed"
            else:
                exists_ev = "unknown"

            draft_events.append(
                _DraftEvent(
                    event_type="artifact_event",
                    timestamp=None,
                    session_id=session_id,
                    turn_id=None,
                    parent_draft=None,
                    tool_call_id=None,
                    capability_name=None,
                    source_adapter=raw.adapter_name,
                    source_ref=SourceRef(
                        source_type="workspace_fs",
                        file="workspace_fs",
                        offset_or_line=None,
                        raw_type="snapshot_diff",
                    ),
                    payload={
                        "path": diff.path,
                        "exists": diff.exists,
                        "sha256": diff.sha256,
                        "size_bytes": diff.size_bytes,
                        "operation": diff.operation,
                        "symlink_violation": diff.symlink_violation,
                    },
                    evidence_status=ev_status,
                    field_evidence={
                        "path": "observed",
                        "exists": exists_ev,
                        "sha256": sha_ev,
                        "size_bytes": size_ev,
                        "operation": "unknown" if diff.operation == "unknown" else "observed",
                        "symlink_violation": "observed",
                    },
                    provenance_meta=ProvenanceMeta(
                        confidence="direct",
                        correlation_status="none",
                        ordering_reliable=True,
                        truncated=False,
                    ),
                )
            )
    else:
        for path_str in sorted(set(target_paths)):
            artifact_digests[path_str] = None
            draft_events.append(
                _DraftEvent(
                    event_type="artifact_event",
                    timestamp=None,
                    session_id=session_id,
                    turn_id=None,
                    parent_draft=None,
                    tool_call_id=None,
                    capability_name=None,
                    source_adapter=raw.adapter_name,
                    source_ref=SourceRef(
                        source_type="workspace_fs",
                        file="workspace_fs",
                        offset_or_line=None,
                        raw_type="snapshot_diff",
                    ),
                    payload={
                        "path": path_str,
                        "exists": False,
                        "sha256": None,
                        "size_bytes": None,
                        "operation": "unknown",
                        "symlink_violation": False,
                    },
                    evidence_status="unknown",
                    field_evidence={
                        "path": "observed",
                        "exists": "unknown",
                        "sha256": "unknown",
                        "size_bytes": "unknown",
                        "operation": "unknown",
                        "symlink_violation": "unknown",
                    },
                    provenance_meta=ProvenanceMeta(
                        confidence="direct",
                        correlation_status="none",
                        ordering_reliable=True,
                        truncated=False,
                    ),
                )
            )

    # 8. Finalize monotonic sequence_index and deterministic evt-NNNN IDs
    draft_to_id: dict[int, str] = {}
    for idx, draft in enumerate(draft_events):
        draft_to_id[id(draft)] = f"evt-{idx + 1:04d}"

    final_events: list[NormalizedEvent] = []
    for idx, draft in enumerate(draft_events):
        parent_id = (
            draft_to_id.get(id(draft.parent_draft))
            if draft.parent_draft is not None
            else None
        )
        meta = draft.provenance_meta
        notes_val = meta.notes
        if draft.notes_list:
            combined = " ".join(draft.notes_list)
            notes_val = f"{notes_val} {combined}".strip() if notes_val else combined
        if notes_val is not None:
            redacted_notes, _ = redact_secrets(notes_val)
            if redacted_notes != meta.notes:
                meta = meta.model_copy(update={"notes": redacted_notes})
        final_events.append(
            NormalizedEvent(
                event_id=draft_to_id[id(draft)],
                event_type=draft.event_type,
                sequence_index=idx,
                timestamp=draft.timestamp,
                session_id=draft.session_id,
                turn_id=draft.turn_id,
                parent_id=parent_id,
                tool_call_id=draft.tool_call_id,
                capability_name=draft.capability_name,
                source_adapter=draft.source_adapter,
                source_ref=draft.source_ref,
                payload=draft.payload,
                evidence_status=draft.evidence_status,
                field_evidence=draft.field_evidence,
                provenance_meta=meta,
            )
        )

    provenance = ProvenanceInfo(
        capability_digest=capability_digest,
        contract_digest=contract_digest,
        artifact_digests=artifact_digests,
        host_cli_version=raw.host_cli_version or otel_cli_version,
        model_name=model_name,
    )

    return NormalizedTrace(
        schema_version="0.1",
        run_id=run_id,
        session_id=session_id,
        adapter=raw.adapter_name,
        evidence_coverage=evidence_coverage,
        provenance=provenance,
        events=final_events,
    )


__all__ = ["normalize_trace"]
