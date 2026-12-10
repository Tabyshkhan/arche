"""JSON evaluation report renderer and strict parser."""

from __future__ import annotations

from pydantic import ValidationError

from arche.errors import ReportError
from arche.redaction import redact_secrets
from arche.reports.models import ArtifactResult, AssertionResult, EvaluationReport


def _redact_text(text: str) -> str:
    redacted, _ = redact_secrets(text)
    return redacted


def _redact_opt(text: str | None) -> str | None:
    if text is None:
        return None
    redacted, _ = redact_secrets(text)
    return redacted


def _sanitize_report(report: EvaluationReport) -> EvaluationReport:
    sanitized_assertions = [
        AssertionResult(
            assertion_id=item.assertion_id,
            category=item.category,
            status=item.status,
            evidence_status=item.evidence_status,
            message=_redact_text(item.message),
            evidence_refs=list(item.evidence_refs),
            expected=item.expected,
            actual=_redact_opt(item.actual),
        )
        for item in report.assertions
    ]
    sanitized_artifacts = [
        ArtifactResult(
            path=art.path,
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
            "assertions": sanitized_assertions,
            "artifacts": sanitized_artifacts,
            "error_detail": _redact_opt(report.error_detail),
        }
    )


def render_json(report: EvaluationReport) -> str:
    """Serialize EvaluationReport as pretty-printed JSON with defense-in-depth redaction."""
    sanitized = _sanitize_report(report)
    return sanitized.model_dump_json(indent=2)


def parse_report_json(raw: str | bytes) -> EvaluationReport:
    """Parse and validate a JSON string/bytes into an EvaluationReport."""
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ReportError(f"Report JSON must be valid UTF-8: {exc}") from exc
    else:
        text = raw

    try:
        return EvaluationReport.model_validate_json(text)
    except (ValidationError, ValueError) as exc:
        raise ReportError(f"Invalid evaluation report JSON: {exc}") from exc


__all__ = [
    "parse_report_json",
    "render_json",
]
