"""Top-level deterministic evaluation engine."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from arche.contracts.models import Contract
from arche.evaluator.artifacts import evaluate_artifacts
from arche.evaluator.assertions import evaluate_assertions
from arche.redaction import redact_value
from arche.reports.models import (
    AssertionResult,
    ContractSummary,
    EvaluationReport,
    OverallStatus,
    SummaryCounts,
)
from arche.trace.models import NormalizedTrace, WorkspaceSnapshot


def compute_overall_status(assertions: list[AssertionResult]) -> OverallStatus:
    """Aggregate assertion statuses according to Arche precedence (error > failed > inconclusive > passed)."""
    if any(a.status == "error" for a in assertions):
        return "error"
    if any(a.status == "failed" for a in assertions):
        return "failed"
    if any(a.status == "inconclusive" for a in assertions):
        return "inconclusive"
    return "passed"


def evaluate_contract(
    contract: Contract,
    trace: NormalizedTrace,
    post_snapshot: WorkspaceSnapshot,
    workspace_root: Path,
    *,
    contract_digest: str = "",
    capability_digest: str = "",
    timestamp_utc: str | None = None,
) -> EvaluationReport:
    """Evaluate all contract expectations against NormalizedTrace and post-execution workspace."""
    trace_assertions = evaluate_assertions(contract, trace)
    artifact_assertions, artifact_results = evaluate_artifacts(
        contract,
        trace,
        post_snapshot,
        workspace_root,
    )
    all_assertions = [*trace_assertions, *artifact_assertions]
    summary_counts = SummaryCounts.from_assertions(all_assertions)
    overall_status = compute_overall_status(all_assertions)

    resolved_timestamp = timestamp_utc or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    resolved_contract_digest = contract_digest or trace.provenance.contract_digest
    resolved_capability_digest = capability_digest or trace.provenance.capability_digest
    redacted_metadata, _ = redact_value(dict(contract.metadata))

    return EvaluationReport(
        run_id=trace.run_id,
        timestamp_utc=resolved_timestamp,
        adapter=trace.adapter,
        contract_digest=resolved_contract_digest,
        capability_digest=resolved_capability_digest,
        contract_summary=ContractSummary(
            capability_name=contract.capability.name,
            scenario_id=contract.scenario.id,
            capability_version=contract.capability.version,
            metadata=redacted_metadata,
        ),
        overall_status=overall_status,
        summary_counts=summary_counts,
        evidence_coverage=trace.evidence_coverage,
        assertions=all_assertions,
        artifacts=artifact_results,
    )


__all__ = [
    "compute_overall_status",
    "evaluate_contract",
]
