"""Human-readable terminal report renderer."""

from __future__ import annotations

import re

from arche.redaction import redact_secrets, redact_value
from arche.reports.models import ArtifactResult, AssertionResult, AssertionStatus, EvaluationReport

_ANSI_ESCAPE_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

_STATUS_TAG: dict[AssertionStatus, str] = {
    "passed": "[PASS]",
    "failed": "[FAIL]",
    "inconclusive": "[INCONCLUSIVE]",
    "error": "[ERR]",
    "skipped": "[SKIP]",
}


def _strip_control_chars(text: str) -> str:
    return _CONTROL_CHAR_RE.sub("", _ANSI_ESCAPE_RE.sub("", text))


def _strip_control_opt(text: str | None) -> str | None:
    if text is None:
        return None
    return _strip_control_chars(text)


def _redact_text(text: str) -> str:
    clean = _strip_control_chars(text)
    redacted, _ = redact_secrets(clean)
    return redacted


def _redact_opt(text: str | None) -> str | None:
    if text is None:
        return None
    return _redact_text(text)


def _sanitize_report(report: EvaluationReport) -> EvaluationReport:
    redacted_metadata, _ = redact_value(dict(report.contract_summary.metadata))
    sanitized_summary = report.contract_summary.model_copy(
        update={
            "capability_name": _redact_text(report.contract_summary.capability_name),
            "scenario_id": _redact_text(report.contract_summary.scenario_id),
            "capability_version": _redact_opt(report.contract_summary.capability_version),
            "metadata": redacted_metadata,
        }
    )
    sanitized_assertions = [
        AssertionResult(
            assertion_id=_redact_text(item.assertion_id),
            category=item.category,
            status=item.status,
            evidence_status=item.evidence_status,
            message=_redact_text(item.message),
            evidence_refs=list(item.evidence_refs),
            expected=_strip_control_opt(item.expected),
            actual=_redact_opt(item.actual),
        )
        for item in report.assertions
    ]
    sanitized_artifacts = [
        ArtifactResult(
            path=_redact_text(art.path),
            must_exist=art.must_exist,
            exists=art.exists,
            operation=art.operation,
            sha256=art.sha256,
            size_bytes=art.size_bytes,
            symlink_violation=art.symlink_violation,
            status=art.status,
            message=_redact_text(art.message),
        )
        for art in report.artifacts
    ]
    return report.model_copy(
        update={
            "run_id": _redact_text(report.run_id),
            "timestamp_utc": _redact_text(report.timestamp_utc),
            "adapter": _redact_text(report.adapter),
            "contract_summary": sanitized_summary,
            "assertions": sanitized_assertions,
            "artifacts": sanitized_artifacts,
            "error_detail": _redact_opt(report.error_detail),
        }
    )


def render_terminal(report: EvaluationReport) -> str:
    """Render an EvaluationReport as a clear human-readable terminal summary."""
    sanitized = _sanitize_report(report)
    counts = sanitized.summary_counts
    cov = sanitized.evidence_coverage

    lines: list[str] = [
        "=" * 72,
        (
            f"Arche Verification Report: {sanitized.contract_summary.capability_name} / "
            f"{sanitized.contract_summary.scenario_id}"
        ),
        "=" * 72,
        f"Overall Status : {sanitized.overall_status.upper()}",
        f"Run ID         : {sanitized.run_id}",
        f"Adapter        : {sanitized.adapter}",
        f"Timestamp (UTC): {sanitized.timestamp_utc}",
        (
            f"Summary Counts : passed={counts.passed} failed={counts.failed} "
            f"inconclusive={counts.inconclusive} error={counts.error} skipped={counts.skipped}"
        ),
    ]

    if sanitized.error_detail:
        lines.append(f"Error Detail   : {sanitized.error_detail}")

    lines.extend(
        [
            "",
            "Evidence Coverage:",
            (
                f"  Sources   : stream_json={cov.sources.stream_json.file_capture}/"
                f"{cov.sources.stream_json.parsing}, "
                f"otel={cov.sources.otel_telemetry.file_capture}/"
                f"{cov.sources.otel_telemetry.parsing}, "
                f"workspace_fs={cov.sources.workspace_fs.file_capture}/"
                f"{cov.sources.workspace_fs.parsing}"
            ),
            (
                f"  Categories: activation={cov.categories.activation}, "
                f"tool_invocation={cov.categories.tool_invocation}, "
                f"tool_result={cov.categories.tool_result}, "
                f"token_usage={cov.categories.token_usage}, "
                f"approval_event={cov.categories.approval_event}, "
                f"artifact_event={cov.categories.artifact_event}"
            ),
            "",
            f"Assertions ({len(sanitized.assertions)}):",
        ]
    )

    if not sanitized.assertions:
        lines.append("  (none)")
    else:
        for item in sanitized.assertions:
            tag = _STATUS_TAG[item.status]
            lines.append(
                f"  {tag} {item.assertion_id} "
                f"[{item.category}, evidence={item.evidence_status}] - {item.message}"
            )
            if item.status != "passed" and (item.expected is not None or item.actual is not None):
                if item.expected is not None:
                    lines.append(f"      expected: {item.expected}")
                if item.actual is not None:
                    lines.append(f"      actual  : {item.actual}")

    if sanitized.artifacts:
        lines.extend(["", f"Artifacts ({len(sanitized.artifacts)}):"])
        for art in sanitized.artifacts:
            art_tag = _STATUS_TAG.get(art.status, f"[{art.status.upper()}]")
            digest_info = f" sha256={art.sha256[:12]}..." if art.sha256 else ""
            symlink_info = " SYMLINK_VIOLATION" if art.symlink_violation else ""
            lines.append(
                f"  {art_tag} {art.path} (op={art.operation}, exists={art.exists}, "
                f"must_exist={art.must_exist}{digest_info}{symlink_info}) - {art.message}"
            )

    lines.extend(
        [
            "",
            (
                "Privacy Notice: Raw host logs in raw/ (under .arche-runs/ or --output-dir) are "
                "unsanitized and may contain prompts, tool outputs, or secrets; keep them gitignored."
            ),
        ]
    )
    return "\n".join(lines)


__all__ = ["render_terminal"]
