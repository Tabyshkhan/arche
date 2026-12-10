"""Normalized trace v0.1 models, snapshot types, and workspace target resolution."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

EvidenceStatus = Literal["observed", "absent", "redacted", "unknown"]

EventType = Literal[
    "session_start",
    "session_end",
    "model_response",
    "capability_activation",
    "tool_invocation",
    "tool_result",
    "tool_failure",
    "artifact_event",
    "token_usage",
    "execution_timing",
    "approval_event",
]

SourceCaptureStatus = Literal["captured", "truncated", "missing"]
ParsingStatus = Literal["complete", "partial", "failed"]
CategoryCoverageStatus = Literal["complete", "partial", "unavailable"]

_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")


class SourceCoverage(BaseModel):
    file_capture: SourceCaptureStatus
    parsing: ParsingStatus
    warnings: list[str] = Field(default_factory=list)


class SourcesCoverage(BaseModel):
    stream_json: SourceCoverage
    otel_telemetry: SourceCoverage
    workspace_fs: SourceCoverage


class CategoriesCoverage(BaseModel):
    activation: CategoryCoverageStatus
    tool_invocation: CategoryCoverageStatus
    tool_result: CategoryCoverageStatus
    token_usage: CategoryCoverageStatus
    approval_event: CategoryCoverageStatus
    artifact_event: CategoryCoverageStatus


class EvidenceCoverage(BaseModel):
    sources: SourcesCoverage
    categories: CategoriesCoverage


class ProvenanceInfo(BaseModel):
    capability_digest: str
    contract_digest: str
    artifact_digests: dict[str, str | None] = Field(default_factory=dict)
    host_cli_version: str | None = None
    model_name: str | None = None


class SourceRef(BaseModel):
    source_type: Literal["stream_json", "otel", "workspace_fs", "runner"]
    file: str
    offset_or_line: int | None = None
    raw_type: str


class ProvenanceMeta(BaseModel):
    confidence: Literal["direct", "provisional_ordinal", "uncorrelated"]
    correlation_status: Literal["direct", "uncorrelated", "none"]
    ordering_reliable: bool = True
    truncated: bool = False
    notes: str | None = None


class NormalizedEvent(BaseModel):
    event_id: str
    event_type: EventType
    sequence_index: int = Field(ge=0)
    timestamp: str | None = None
    session_id: str | None = None
    turn_id: str | None = None
    parent_id: str | None = None
    tool_call_id: str | None = None
    capability_name: str | None = None
    source_adapter: str
    source_ref: SourceRef
    payload: dict[str, Any] = Field(default_factory=dict)
    evidence_status: EvidenceStatus
    field_evidence: dict[str, EvidenceStatus] = Field(default_factory=dict)
    provenance_meta: ProvenanceMeta


class NormalizedTrace(BaseModel):
    schema_version: Literal["0.1"] = "0.1"
    run_id: str
    session_id: str | None = None
    adapter: str
    evidence_coverage: EvidenceCoverage
    provenance: ProvenanceInfo
    events: list[NormalizedEvent] = Field(default_factory=list)


class SnapshotEntry(BaseModel):
    rel_path: str
    exists: bool
    readable: bool = True
    sha256: str | None = None
    size_bytes: int | None = None
    symlink_violation: bool = False
    dangling_entry_exists: bool = False


class WorkspaceSnapshot(BaseModel):
    entries: dict[str, SnapshotEntry] = Field(default_factory=dict)
    inaccessible_dirs: list[str] = Field(default_factory=list)
    file_capture: SourceCaptureStatus = "captured"
    parsing: ParsingStatus = "complete"
    warnings: list[str] = Field(default_factory=list)


class ArtifactSnapshotDiff(BaseModel):
    path: str
    exists: bool
    sha256: str | None = None
    size_bytes: int | None = None
    operation: Literal["created", "modified", "deleted", "unchanged", "absent", "unknown"]
    symlink_violation: bool = False


class TargetResolution(BaseModel):
    rel_path: str
    exists: bool | None
    resolved_path: Path | None = None
    symlink_violation: bool = False
    is_broken_symlink: bool = False
    dangling_entry_exists: bool = False
    inaccessible: bool = False
    error: str | None = None


def resolve_workspace_target(workspace_root: Path, rel_path: str) -> TargetResolution:
    """Safely resolve rel_path inside workspace_root without escaping via symlinks.

    Inspects every path component from workspace_root down to the target using lstat.
    """
    if (
        not rel_path
        or not rel_path.strip()
        or "\x00" in rel_path
        or rel_path.lstrip().startswith(("/", "\\"))
        or _WINDOWS_DRIVE_RE.match(rel_path.lstrip())
    ):
        return TargetResolution(
            rel_path=rel_path,
            exists=None,
            symlink_violation=True,
            error=f"Invalid or escaping workspace path: '{rel_path}'",
        )

    raw_parts = re.split(r"[/\\]", rel_path.strip())
    if ".." in raw_parts:
        return TargetResolution(
            rel_path=rel_path,
            exists=None,
            symlink_violation=True,
            error=f"Parent traversal '..' is not allowed: '{rel_path}'",
        )

    parts = [part for part in raw_parts if part not in ("", ".")]
    if not parts:
        return TargetResolution(
            rel_path=rel_path,
            exists=None,
            error="Target path resolves to workspace root '.'",
        )
    norm_rel = "/".join(parts)

    try:
        root_resolved = workspace_root.resolve()
    except OSError as exc:
        return TargetResolution(
            rel_path=norm_rel,
            exists=None,
            inaccessible=True,
            error=f"Cannot resolve workspace root: {exc}",
        )

    current = workspace_root
    for idx, part in enumerate(parts):
        is_last = idx == len(parts) - 1
        current = current / part
        try:
            st = os.lstat(current)
        except (FileNotFoundError, NotADirectoryError):
            return TargetResolution(rel_path=norm_rel, exists=False)
        except OSError as exc:
            return TargetResolution(
                rel_path=norm_rel,
                exists=None,
                inaccessible=True,
                error=str(exc),
            )

        if stat.S_ISLNK(st.st_mode):
            try:
                resolved = current.resolve(strict=False)
            except OSError as exc:
                return TargetResolution(
                    rel_path=norm_rel,
                    exists=None,
                    inaccessible=True,
                    error=str(exc),
                )

            if not resolved.is_relative_to(root_resolved):
                try:
                    target_exists = resolved.exists()
                except OSError:
                    target_exists = False
                return TargetResolution(
                    rel_path=norm_rel,
                    exists=None,
                    resolved_path=resolved,
                    symlink_violation=True,
                    is_broken_symlink=not target_exists,
                    error=f"Symlink escapes workspace root: '{norm_rel}'",
                )

            if not is_last:
                current = resolved
                continue

            try:
                target_exists = current.exists()
            except OSError as exc:
                return TargetResolution(
                    rel_path=norm_rel,
                    exists=None,
                    resolved_path=resolved,
                    inaccessible=True,
                    error=str(exc),
                )

            if not target_exists:
                return TargetResolution(
                    rel_path=norm_rel,
                    exists=False,
                    resolved_path=resolved,
                    symlink_violation=False,
                    is_broken_symlink=True,
                    dangling_entry_exists=True,
                )

            if current.is_dir():
                return TargetResolution(
                    rel_path=norm_rel,
                    exists=False,
                    resolved_path=resolved,
                    symlink_violation=False,
                    error="Target is a directory, not a regular file",
                )

            return TargetResolution(
                rel_path=norm_rel,
                exists=True,
                resolved_path=resolved,
                symlink_violation=False,
            )

        if is_last:
            try:
                resolved = current.resolve(strict=False)
            except OSError as exc:
                return TargetResolution(
                    rel_path=norm_rel,
                    exists=None,
                    inaccessible=True,
                    error=str(exc),
                )
            if not resolved.is_relative_to(root_resolved):
                return TargetResolution(
                    rel_path=norm_rel,
                    exists=None,
                    resolved_path=resolved,
                    symlink_violation=True,
                    error=f"Path escapes workspace root: '{norm_rel}'",
                )
            if stat.S_ISREG(st.st_mode):
                return TargetResolution(
                    rel_path=norm_rel,
                    exists=True,
                    resolved_path=resolved,
                    symlink_violation=False,
                )
            if stat.S_ISDIR(st.st_mode):
                return TargetResolution(
                    rel_path=norm_rel,
                    exists=False,
                    resolved_path=resolved,
                    symlink_violation=False,
                    error="Target is a directory, not a regular file",
                )
            return TargetResolution(
                rel_path=norm_rel,
                exists=False,
                resolved_path=resolved,
                symlink_violation=False,
            )

    return TargetResolution(rel_path=norm_rel, exists=False)


__all__ = [
    "ArtifactSnapshotDiff",
    "CategoriesCoverage",
    "CategoryCoverageStatus",
    "EventType",
    "EvidenceCoverage",
    "EvidenceStatus",
    "NormalizedEvent",
    "NormalizedTrace",
    "ParsingStatus",
    "ProvenanceInfo",
    "ProvenanceMeta",
    "SnapshotEntry",
    "SourceCaptureStatus",
    "SourceCoverage",
    "SourceRef",
    "SourcesCoverage",
    "TargetResolution",
    "WorkspaceSnapshot",
    "resolve_workspace_target",
]
