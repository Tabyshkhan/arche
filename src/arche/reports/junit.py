"""JUnit XML evaluation report renderer."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from arche.redaction import redact_secrets, redact_value
from arche.reports.models import AssertionResult, EvaluationReport

_XML_ILLEGAL_CONTROL_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]"
)


def _clean_xml_text(text: str) -> str:
    redacted, _ = redact_secrets(text)
    return _XML_ILLEGAL_CONTROL_RE.sub("", redacted)


def _clean_xml_opt(text: str | None) -> str | None:
    if text is None:
        return None
    return _clean_xml_text(text)


def _sanitize_report(report: EvaluationReport) -> EvaluationReport:
    redacted_metadata, _ = redact_value(dict(report.contract_summary.metadata))
    sanitized_summary = report.contract_summary.model_copy(
        update={
            "capability_name": _clean_xml_text(report.contract_summary.capability_name),
            "scenario_id": _clean_xml_text(report.contract_summary.scenario_id),
            "capability_version": _clean_xml_opt(report.contract_summary.capability_version),
            "metadata": redacted_metadata,
        }
    )
    sanitized_assertions = [
        item.model_copy(
            update={
                "assertion_id": _clean_xml_text(item.assertion_id),
                "category": _clean_xml_text(item.category),
                "status": _clean_xml_text(item.status),
                "evidence_status": _clean_xml_text(item.evidence_status),
                "message": _clean_xml_text(item.message),
                "evidence_refs": list(item.evidence_refs),
                "expected": _clean_xml_opt(item.expected),
                "actual": _clean_xml_opt(item.actual),
            }
        )
        for item in report.assertions
    ]
    sanitized_artifacts = [
        art.model_copy(
            update={
                "path": _clean_xml_text(art.path),
                "message": _clean_xml_text(art.message),
            }
        )
        for art in report.artifacts
    ]
    return report.model_copy(
        update={
            "timestamp_utc": _clean_xml_text(report.timestamp_utc),
            "contract_summary": sanitized_summary,
            "assertions": sanitized_assertions,
            "artifacts": sanitized_artifacts,
            "error_detail": _clean_xml_opt(report.error_detail),
        }
    )


def _format_assertion_body(item: AssertionResult) -> str:
    parts = [
        f"category: {_clean_xml_text(item.category)}",
        f"status: {_clean_xml_text(item.status)}",
        f"evidence_status: {_clean_xml_text(item.evidence_status)}",
        f"message: {_clean_xml_text(item.message)}",
    ]
    if item.expected is not None:
        parts.append(f"expected: {_clean_xml_text(item.expected)}")
    if item.actual is not None:
        parts.append(f"actual: {_clean_xml_text(item.actual)}")
    return "\n".join(parts)


def render_junit(report: EvaluationReport) -> str:
    """Render an EvaluationReport as standard JUnit XML."""
    sanitized = _sanitize_report(report)
    suite_name = _clean_xml_text(
        f"{sanitized.contract_summary.capability_name}."
        f"{sanitized.contract_summary.scenario_id}"
    )

    tests_count = 0
    failures_count = 0
    errors_count = 0
    skipped_count = 0

    testsuite = ET.Element("testsuite")
    testsuite.set("name", suite_name)
    testsuite.set("timestamp", _clean_xml_text(sanitized.timestamp_utc))

    has_error_assertion = False
    for item in sanitized.assertions:
        tests_count += 1
        testcase = ET.SubElement(testsuite, "testcase")
        testcase.set("classname", suite_name)
        testcase.set("name", _clean_xml_text(item.assertion_id))
        item_message = _clean_xml_text(item.message)

        if item.status == "passed":
            continue
        if item.status == "failed":
            failures_count += 1
            failure = ET.SubElement(testcase, "failure")
            failure.set("type", "AssertionFailed")
            failure.set("message", item_message)
            failure.text = _format_assertion_body(item)
        elif item.status == "inconclusive":
            failures_count += 1
            failure = ET.SubElement(testcase, "failure")
            failure.set("type", "Inconclusive")
            failure.set("message", item_message)
            failure.text = _format_assertion_body(item)
        elif item.status == "error":
            has_error_assertion = True
            errors_count += 1
            error_el = ET.SubElement(testcase, "error")
            error_el.set("type", "Error")
            error_el.set("message", item_message)
            error_el.text = _format_assertion_body(item)
        elif item.status == "skipped":
            skipped_count += 1
            skipped = ET.SubElement(testcase, "skipped")
            skipped.set("message", item_message)

    if sanitized.overall_status == "error" and not has_error_assertion:
        tests_count += 1
        errors_count += 1
        err_msg = _clean_xml_text(
            sanitized.error_detail or "Run terminated with an error."
        )
        testcase = ET.SubElement(testsuite, "testcase")
        testcase.set("classname", suite_name)
        testcase.set("name", _clean_xml_text("runner.execution"))
        error_el = ET.SubElement(testcase, "error")
        error_el.set("type", "RunnerError")
        error_el.set("message", err_msg)
        error_el.text = err_msg

    testsuite.set("tests", str(tests_count))
    testsuite.set("failures", str(failures_count))
    testsuite.set("errors", str(errors_count))
    testsuite.set("skipped", str(skipped_count))

    ET.indent(testsuite, space="  ")
    return ET.tostring(testsuite, encoding="unicode", xml_declaration=True)


__all__ = ["render_junit"]
