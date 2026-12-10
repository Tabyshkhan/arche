"""Evaluation report schemas and run outcome types."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from arche.trace.models import EvidenceCoverage, EvidenceStatus, NormalizedTrace, SourceRef

ArtifactOperation = Literal[
    "created",
    "modified",
    "deleted",
    "unchanged",
    "absent",
    "unknown",
]
AssertionStatus = Literal["passed", "failed", "inconclusive", "error", "skipped"]
OverallStatus = Literal["passed", "failed", "inconclusive", "error"]
AssertionCategory = Literal[
    "activation",
    "tool_selection",
    "tool_args",
    "ordering",
    "budget",
    "artifact",
    "runner",
    "adapter",
]


class EvidenceRef(BaseModel):
    event_id: str | None = None
    sequence_index: int | None = None
    source_ref: SourceRef | None = None
    artifact_path: str | None = None


class AssertionResult(BaseModel):
    assertion_id: str
    category: AssertionCategory
    status: AssertionStatus
    evidence_status: EvidenceStatus
    message: str
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    expected: str | None = None
    actual: str | None = None


class ArtifactResult(BaseModel):
    path: str
    must_exist: bool
    exists: bool | None = None
    operation: ArtifactOperation
    sha256: str | None = None
    size_bytes: int | None = None
    symlink_violation: bool = False
    status: Literal["passed", "failed", "inconclusive"]
    message: str


class ContractSummary(BaseModel):
    capability_name: str
    scenario_id: str
    capability_version: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class SummaryCounts(BaseModel):
    passed: int = 0
    failed: int = 0
    inconclusive: int = 0
    error: int = 0
    skipped: int = 0

    @classmethod
    def from_assertions(cls, assertions: list[AssertionResult]) -> SummaryCounts:
        counts: dict[str, int] = {
            "passed": 0,
            "failed": 0,
            "inconclusive": 0,
            "error": 0,
            "skipped": 0,
        }
        for item in assertions:
            counts[item.status] += 1
        return cls(**counts)


class EvaluationReport(BaseModel):
    schema_version: Literal["0.1"] = "0.1"
    run_id: str
    timestamp_utc: str
    adapter: str
    contract_digest: str
    capability_digest: str
    contract_summary: ContractSummary
    overall_status: OverallStatus
    summary_counts: SummaryCounts
    evidence_coverage: EvidenceCoverage
    assertions: list[AssertionResult] = Field(default_factory=list)
    artifacts: list[ArtifactResult] = Field(default_factory=list)
    error_detail: str | None = None


@dataclass(frozen=True, kw_only=True)
class RunOutcome:
    """Complete result returned by runner.run_contract."""

    report: EvaluationReport
    trace: NormalizedTrace
    output_dir: Path
    workspace_root: Path | None = None
    exit_code: int


__all__ = [
    "ArtifactOperation",
    "ArtifactResult",
    "AssertionCategory",
    "AssertionResult",
    "AssertionStatus",
    "ContractSummary",
    "EvaluationReport",
    "EvidenceRef",
    "OverallStatus",
    "RunOutcome",
    "SummaryCounts",
]
