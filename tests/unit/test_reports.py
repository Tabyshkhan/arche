"""Unit tests for Terminal, JSON, and JUnit XML report renderers."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from arche.errors import ReportError
from arche.reports.json_report import parse_report_json, render_json
from arche.reports.junit import render_junit
from arche.reports.models import (
    ArtifactResult,
    AssertionResult,
    ContractSummary,
    EvaluationReport,
    SummaryCounts,
)
from arche.reports.terminal import render_terminal
from arche.trace.models import (
    CategoriesCoverage,
    EvidenceCoverage,
    SourceCoverage,
    SourcesCoverage,
)


def _coverage() -> EvidenceCoverage:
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


def _sample_report(
    *,
    overall_status: str = "failed",
    assertions: list[AssertionResult] | None = None,
    error_detail: str | None = None,
) -> EvaluationReport:
    items = assertions if assertions is not None else [
        AssertionResult(
            assertion_id="activation.required",
            category="activation",
            status="passed",
            evidence_status="observed",
            message="Skill activated.",
        ),
        AssertionResult(
            assertion_id="tools.arguments.deploy",
            category="tool_args",
            status="failed",
            evidence_status="observed",
            message="Bad token ghp_1234567890abcdefghij1234\x00",
            expected="env=staging",
            actual="token=AIzaSyD1234567890abcdefghijklmno",
        ),
        AssertionResult(
            assertion_id="budgets.max_total_tokens",
            category="budget",
            status="inconclusive",
            evidence_status="unknown",
            message="Token usage unavailable",
        ),
        AssertionResult(
            assertion_id="activation.optional",
            category="activation",
            status="skipped",
            evidence_status="absent",
            message="Optional activation skipped",
        ),
    ]
    return EvaluationReport(
        run_id="run-123",
        timestamp_utc="2026-12-09T12:00:00Z",
        adapter="fixture",
        contract_digest="b" * 64,
        capability_digest="a" * 64,
        contract_summary=ContractSummary(
            capability_name="deploy-python-service",
            scenario_id="staging-happy-path",
        ),
        overall_status=overall_status,  # type: ignore[arg-type]
        summary_counts=SummaryCounts.from_assertions(items),
        evidence_coverage=_coverage(),
        assertions=items,
        artifacts=[
            ArtifactResult(
                path="dist/manifest.json",
                must_exist=True,
                exists=True,
                operation="created",
                sha256="c" * 64,
                size_bytes=42,
                status="passed",
                message="Artifact OK (leak sk-proj-1234567890abcdef1234)",
            )
        ],
        error_detail=error_detail,
    )


def test_json_report_roundtrip_redaction_and_errors() -> None:
    report = _sample_report(error_detail="Error with Bearer my-secret-jwt-token==")
    rendered = render_json(report)

    # Secrets must be redacted in rendered output without mutating input report
    assert "ghp_1234567890abcdefghij1234" not in rendered
    assert "AIzaSyD1234567890abcdefghijklmno" not in rendered
    assert "sk-proj-1234567890abcdef1234" not in rendered
    assert "my-secret-jwt-token==" not in rendered
    assert "[REDACTED]" in rendered
    assert "ghp_1234567890abcdefghij1234" in report.assertions[1].message

    parsed = parse_report_json(rendered)
    assert parsed.run_id == "run-123"
    assert len(parsed.assertions) == 4
    assert "ghp_1234567890abcdefghij1234" not in parsed.assertions[1].message

    with pytest.raises(ReportError) as exc_info:
        parse_report_json("{not valid json")
    assert exc_info.value.exit_code == 3

    with pytest.raises(ReportError):
        parse_report_json(b"\xff\xfe")


def test_terminal_renderer_formatting_and_redaction() -> None:
    report = _sample_report(
        assertions=[
            AssertionResult(
                assertion_id="a.pass",
                category="activation",
                status="passed",
                evidence_status="observed",
                message="OK",
            ),
            AssertionResult(
                assertion_id="a.fail",
                category="tool_selection",
                status="failed",
                evidence_status="observed",
                message="Failed with sk-ant-api03-1234567890abcdef",
                expected="none",
                actual="AKIAIOSFODNN7EXAMPLE",
            ),
            AssertionResult(
                assertion_id="a.inc",
                category="budget",
                status="inconclusive",
                evidence_status="unknown",
                message="Missing tokens",
            ),
            AssertionResult(
                assertion_id="a.err",
                category="runner",
                status="error",
                evidence_status="unknown",
                message="Crash",
            ),
            AssertionResult(
                assertion_id="a.skip",
                category="activation",
                status="skipped",
                evidence_status="absent",
                message="Skipped",
            ),
        ],
        error_detail="Detail AKIAIOSFODNN7EXAMPLE",
    )
    out = render_terminal(report)
    assert "[PASS]" in out
    assert "[FAIL]" in out
    assert "[INCONCLUSIVE]" in out
    assert "[ERR]" in out
    assert "[SKIP]" in out
    assert "passed=1 failed=1 inconclusive=1 error=1 skipped=1" in out
    assert "dist/manifest.json" in out
    assert "unsanitized" in out
    assert "sk-ant-api03-1234567890abcdef" not in out
    assert "AKIAIOSFODNN7EXAMPLE" not in out
    assert "sk-proj-1234567890abcdef1234" not in out


def test_junit_renderer_mapping_redaction_and_error_fallback() -> None:
    report = _sample_report()
    xml_text = render_junit(report)

    assert "ghp_1234567890abcdefghij1234" not in xml_text
    assert "AIzaSyD1234567890abcdefghijklmno" not in xml_text
    assert "\x00" not in xml_text

    root = ET.fromstring(xml_text)
    assert root.tag == "testsuite"
    assert root.attrib["name"] == "deploy-python-service.staging-happy-path"
    assert root.attrib["tests"] == "4"
    # failed (1) + inconclusive (1) -> failures="2"
    assert root.attrib["failures"] == "2"
    assert root.attrib["errors"] == "0"
    assert root.attrib["skipped"] == "1"

    cases = {tc.attrib["name"]: tc for tc in root.findall("testcase")}
    assert list(cases["activation.required"]) == []
    assert cases["tools.arguments.deploy"].find("failure") is not None
    inc_failure = cases["budgets.max_total_tokens"].find("failure")
    assert inc_failure is not None
    assert inc_failure.attrib["type"] == "Inconclusive"
    assert cases["activation.optional"].find("skipped") is not None

    # Error-report fallback when overall_status == "error" and no assertion has status == "error"
    err_report = _sample_report(
        overall_status="error",
        assertions=[],
        error_detail="Adapter failed with token ghp_1234567890abcdefghij1234",
    )
    err_xml = render_junit(err_report)
    assert "ghp_1234567890abcdefghij1234" not in err_xml
    err_root = ET.fromstring(err_xml)
    assert err_root.attrib["tests"] == "1"
    assert err_root.attrib["errors"] == "1"
    fallback_case = err_root.find("testcase")
    assert fallback_case is not None
    assert fallback_case.attrib["name"] == "runner.execution"
    fallback_err = fallback_case.find("error")
    assert fallback_err is not None
    assert "[REDACTED]" in (fallback_err.text or "")


def test_reports_strip_ansi_control_chars_and_redact_summary_metadata() -> None:
    report = EvaluationReport(
        run_id="run-ansi\x1b[31m1\x1b[0m",
        timestamp_utc="2026-12-09T12:00:00Z",
        adapter="fixture",
        contract_digest="b" * 64,
        capability_digest="a" * 64,
        contract_summary=ContractSummary(
            capability_name="cap-\x1b[31mghp_1234567890abcdefghij1234\x1b[0m",
            scenario_id="scen-\x1b]0;evil\x07ok",
            capability_version="1.0-sk-proj-1234567890abcdef1234",
            metadata={
                "api_key": "my-plain-secret",
                "nested": [{"note": "token ghp_1234567890abcdefghij1234"}],
            },
        ),
        overall_status="failed",
        summary_counts=SummaryCounts(failed=1),
        evidence_coverage=_coverage(),
        assertions=[
            AssertionResult(
                assertion_id="tools.args\x07",
                category="tool_args",
                status="failed",
                evidence_status="observed",
                message="line1\n\tline2 \x1b[31mRED\x1b[0m \x1b]8;;https://evil\x1b\\link\x1b]8;;\x1b\\ \x00\x0b\x7f",
                expected="Bearer safe",
                actual="Bearer my-secret-jwt-token==\x1b[31m!\x1b[0m",
            )
        ],
        error_detail="Fatal \x1b[31merror\x1b[0m with xoxb-1234567890-abcdef",
    )

    term_out = render_terminal(report)
    assert "\x1b" not in term_out
    assert "\x00" not in term_out
    assert "\x07" not in term_out
    assert "\x0b" not in term_out
    assert "\x7f" not in term_out
    assert "line1\n\tline2 RED link" in term_out
    assert "ghp_1234567890abcdefghij1234" not in term_out
    assert "xoxb-1234567890-abcdef" not in term_out
    assert "my-secret-jwt-token==" not in term_out
    # expected remains unredacted per spec
    assert "expected: Bearer safe" in term_out

    json_out = render_json(report)
    parsed = parse_report_json(json_out)
    assert "ghp_1234567890abcdefghij1234" not in json_out
    assert "sk-proj-1234567890abcdef1234" not in json_out
    assert "my-plain-secret" not in json_out
    assert parsed.contract_summary.metadata["api_key"] == "[REDACTED]"
    assert parsed.contract_summary.metadata["nested"][0]["note"] == "token [REDACTED]"
    assert "[REDACTED]" in parsed.contract_summary.capability_name
    assert "[REDACTED]" in (parsed.contract_summary.capability_version or "")
    assert parsed.assertions[0].expected == "Bearer safe"

    junit_out = render_junit(report)
    assert "ghp_1234567890abcdefghij1234" not in junit_out
    assert "sk-proj-1234567890abcdef1234" not in junit_out
    assert "xoxb-1234567890-abcdef" not in junit_out
    ET.fromstring(junit_out)
