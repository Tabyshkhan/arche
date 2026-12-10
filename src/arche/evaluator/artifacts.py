"""Post-execution workspace artifact evaluator."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from arche.contracts.loader import StrictYamlLoader
from arche.contracts.models import (
    ArtifactExpectation,
    ArtifactFieldSpec,
    Contract,
    json_values_equal,
    matches_json_type,
)
from arche.redaction import redact_secrets
from arche.reports.models import (
    ArtifactOperation,
    ArtifactResult,
    AssertionResult,
    AssertionStatus,
    EvidenceRef,
)
from arche.trace.models import (
    EvidenceStatus,
    NormalizedTrace,
    SnapshotEntry,
    TargetResolution,
    WorkspaceSnapshot,
    resolve_workspace_target,
)

_VALID_OPERATIONS: frozenset[str] = frozenset(
    {"created", "modified", "deleted", "unchanged", "absent", "unknown"}
)


def _redact_text(text: str) -> str:
    redacted, _ = redact_secrets(text)
    return redacted


def _redact_opt(text: str | None) -> str | None:
    if text is None:
        return None
    redacted, _ = redact_secrets(text)
    return redacted


def _has_inaccessible_ancestor(norm_path: str, post_snapshot: WorkspaceSnapshot) -> bool:
    for d in post_snapshot.inaccessible_dirs:
        norm_dir = d.strip().rstrip("/")
        if norm_dir in {"", "."}:
            return True
        if norm_path == norm_dir or norm_path.startswith(f"{norm_dir}/"):
            return True
    return False


def _trace_operation_for_path(
    trace: NormalizedTrace,
    norm_path: str,
) -> ArtifactOperation | None:
    for ev in trace.events:
        if ev.event_type == "artifact_event" and ev.payload.get("path") == norm_path:
            op = ev.payload.get("operation")
            if isinstance(op, str) and op in _VALID_OPERATIONS:
                return op  # type: ignore[return-value]
    return None


def _lookup_dot_path(data: dict[str, Any], dot_path: str) -> tuple[bool, Any]:
    parts = dot_path.split(".")
    current: Any = data
    for part in parts:
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return False, None
    return True, current


def _validate_artifact_field(
    field_path: str,
    val: Any,
    spec: ArtifactFieldSpec,
) -> list[str]:
    failures: list[str] = []

    if spec.type is not None and not matches_json_type(val, spec.type):
        failures.append(
            f"field '{field_path}' expected type '{spec.type}', got {type(val).__name__}"
        )

    if spec.non_empty is not None:
        if spec.non_empty:
            if isinstance(val, str):
                ok = len(val.strip()) > 0
            elif isinstance(val, (list, dict)):
                ok = len(val) > 0
            else:
                ok = False
            if not ok:
                failures.append(f"field '{field_path}' must be non-empty")
        else:
            if isinstance(val, str):
                ok = len(val.strip()) == 0
            elif isinstance(val, (list, dict)):
                ok = len(val) == 0
            else:
                ok = False
            if not ok:
                failures.append(f"field '{field_path}' must be empty")

    if spec.enum is not None and not any(json_values_equal(val, item) for item in spec.enum):
        failures.append(
            f"field '{field_path}' value {val!r} not in enum {spec.enum!r}"
        )

    if "equals" in spec.model_fields_set and not json_values_equal(val, spec.equals):
        failures.append(
            f"field '{field_path}' expected {spec.equals!r}, got {val!r}"
        )

    if spec.pattern is not None:
        if not isinstance(val, str):
            failures.append(
                f"field '{field_path}' expected string for pattern '{spec.pattern}', "
                f"got {type(val).__name__}"
            )
        elif re.search(spec.pattern, val) is None:
            failures.append(
                f"field '{field_path}' value {val!r} does not match pattern '{spec.pattern}'"
            )

    return failures


def _evaluate_content_assertion(
    *,
    index: int,
    spec: ArtifactExpectation,
    norm_path: str,
    resolution: TargetResolution,
    snap_entry: SnapshotEntry | None,
) -> AssertionResult:
    assertion_id = f"artifacts[{index}].content"
    ref = [EvidenceRef(artifact_path=norm_path)]
    expected_desc = f"artifact '{norm_path}' format={spec.format} content rules"

    if snap_entry is not None and snap_entry.exists and not snap_entry.readable:
        return AssertionResult(
            assertion_id=assertion_id,
            category="artifact",
            status="inconclusive",
            evidence_status="unknown",
            message=_redact_text(f"Artifact '{norm_path}' exists but is unreadable."),
            evidence_refs=ref,
            expected=expected_desc,
            actual="<unreadable>",
        )

    target_path = resolution.resolved_path
    if target_path is None:
        return AssertionResult(
            assertion_id=assertion_id,
            category="artifact",
            status="inconclusive",
            evidence_status="unknown",
            message=_redact_text(f"Artifact '{norm_path}' has no resolved disk path."),
            evidence_refs=ref,
            expected=expected_desc,
            actual="<unknown>",
        )

    try:
        raw_bytes = target_path.read_bytes()
    except OSError as exc:
        return AssertionResult(
            assertion_id=assertion_id,
            category="artifact",
            status="inconclusive",
            evidence_status="unknown",
            message=_redact_text(f"Artifact '{norm_path}' cannot be read: {exc}"),
            evidence_refs=ref,
            expected=expected_desc,
            actual="<unreadable>",
        )

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        return AssertionResult(
            assertion_id=assertion_id,
            category="artifact",
            status="failed",
            evidence_status="observed",
            message=_redact_text(f"Artifact '{norm_path}' is not valid UTF-8: {exc}"),
            evidence_refs=ref,
            expected=expected_desc,
            actual="<invalid_utf8>",
        )

    parsed: Any = None
    if spec.format == "json":
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            return AssertionResult(
                assertion_id=assertion_id,
                category="artifact",
                status="failed",
                evidence_status="observed",
                message=_redact_text(f"Artifact '{norm_path}' is not valid JSON: {exc}"),
                evidence_refs=ref,
                expected=expected_desc,
                actual=_redact_opt(text[:200]),
            )
    elif spec.format == "yaml":
        try:
            parsed = yaml.load(text, Loader=StrictYamlLoader)
        except yaml.YAMLError as exc:
            return AssertionResult(
                assertion_id=assertion_id,
                category="artifact",
                status="failed",
                evidence_status="observed",
                message=_redact_text(f"Artifact '{norm_path}' is not valid YAML: {exc}"),
                evidence_refs=ref,
                expected=expected_desc,
                actual=_redact_opt(text[:200]),
            )
    elif spec.format == "toml":
        try:
            parsed = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            return AssertionResult(
                assertion_id=assertion_id,
                category="artifact",
                status="failed",
                evidence_status="observed",
                message=_redact_text(f"Artifact '{norm_path}' is not valid TOML: {exc}"),
                evidence_refs=ref,
                expected=expected_desc,
                actual=_redact_opt(text[:200]),
            )

    failures: list[str] = []

    if spec.required_fields or spec.optional_fields:
        if not isinstance(parsed, dict):
            failures.append(
                f"expected mapping/object root for field checks, got {type(parsed).__name__}"
            )
        else:
            for field_path, field_spec in spec.required_fields.items():
                found, val = _lookup_dot_path(parsed, field_path)
                if not found:
                    failures.append(f"missing required field '{field_path}'")
                else:
                    failures.extend(_validate_artifact_field(field_path, val, field_spec))

            for field_path, field_spec in spec.optional_fields.items():
                found, val = _lookup_dot_path(parsed, field_path)
                if found:
                    failures.extend(_validate_artifact_field(field_path, val, field_spec))

    if spec.json_schema is not None:
        validator = Draft202012Validator(spec.json_schema)
        schema_errors = sorted(validator.iter_errors(parsed), key=lambda e: list(e.path))
        for err in schema_errors:
            path_str = ".".join(str(p) for p in err.path) or "<root>"
            failures.append(f"json_schema({path_str}): {err.message}")

    for substr in spec.contains:
        if substr not in text:
            failures.append(f"missing required substring {substr!r}")

    if failures:
        return AssertionResult(
            assertion_id=assertion_id,
            category="artifact",
            status="failed",
            evidence_status="observed",
            message=_redact_text(
                f"Artifact '{norm_path}' failed content validation: {'; '.join(failures)}"
            ),
            evidence_refs=ref,
            expected=expected_desc,
            actual=_redact_opt(text[:200]),
        )

    return AssertionResult(
        assertion_id=assertion_id,
        category="artifact",
        status="passed",
        evidence_status="observed",
        message=_redact_text(f"Artifact '{norm_path}' passed content validation."),
        evidence_refs=ref,
        expected=expected_desc,
        actual=f"format={spec.format}, bytes={len(raw_bytes)}",
    )


def evaluate_artifacts(
    contract: Contract,
    trace: NormalizedTrace,
    post_snapshot: WorkspaceSnapshot,
    workspace_root: Path,
) -> tuple[list[AssertionResult], list[ArtifactResult]]:
    """Evaluate all expectations.artifacts against disk and workspace snapshot."""
    assertions: list[AssertionResult] = []
    artifacts: list[ArtifactResult] = []

    ws_cov = trace.evidence_coverage.sources.workspace_fs
    artifact_cov = trace.evidence_coverage.categories.artifact_event

    for index, spec in enumerate(contract.expectations.artifacts):
        resolution = resolve_workspace_target(workspace_root, spec.path)
        norm_path = resolution.rel_path
        snap_entry = post_snapshot.entries.get(norm_path)
        ref = [EvidenceRef(artifact_path=norm_path)]
        existence_id = f"artifacts[{index}].existence"
        expected_existence = f"path '{norm_path}' must_exist={spec.must_exist}"

        symlink_violation = resolution.symlink_violation or (
            snap_entry is not None and snap_entry.symlink_violation
        )
        if symlink_violation:
            msg = _redact_text(
                f"Workspace boundary violation: symlink at '{norm_path}' escapes workspace root."
            )
            assertions.append(
                AssertionResult(
                    assertion_id=existence_id,
                    category="artifact",
                    status="failed",
                    evidence_status="observed",
                    message=msg,
                    evidence_refs=ref,
                    expected=expected_existence,
                    actual="symlink_violation=True",
                )
            )
            artifacts.append(
                ArtifactResult(
                    path=norm_path,
                    must_exist=spec.must_exist,
                    exists=None,
                    operation="unknown",
                    sha256=None,
                    size_bytes=None,
                    symlink_violation=True,
                    status="failed",
                    message=msg,
                )
            )
            continue

        ancestor_inaccessible = (
            resolution.inaccessible
            or _has_inaccessible_ancestor(norm_path, post_snapshot)
            or post_snapshot.file_capture == "missing"
            or ws_cov.file_capture == "missing"
        )
        unscoped_partial = (
            resolution.exists is False
            and not resolution.dangling_entry_exists
            and not post_snapshot.inaccessible_dirs
            and (
                post_snapshot.parsing != "complete"
                or ws_cov.parsing != "complete"
                or artifact_cov == "unavailable"
            )
        )

        if ancestor_inaccessible or unscoped_partial:
            msg = _redact_text(
                f"Cannot verify existence of '{norm_path}': workspace filesystem evidence is incomplete."
            )
            assertions.append(
                AssertionResult(
                    assertion_id=existence_id,
                    category="artifact",
                    status="inconclusive",
                    evidence_status="unknown",
                    message=msg,
                    evidence_refs=ref,
                    expected=expected_existence,
                    actual="<unknown>",
                )
            )
            artifacts.append(
                ArtifactResult(
                    path=norm_path,
                    must_exist=spec.must_exist,
                    exists=None,
                    operation="unknown",
                    sha256=None,
                    size_bytes=None,
                    symlink_violation=False,
                    status="inconclusive",
                    message=msg,
                )
            )
            continue

        trace_op = _trace_operation_for_path(trace, norm_path)
        operation: ArtifactOperation = trace_op if trace_op is not None else "unknown"

        exists_bool = resolution.exists is True
        sha256_val: str | None = snap_entry.sha256 if snap_entry is not None else None
        size_val: int | None = snap_entry.size_bytes if snap_entry is not None else None
        if (
            exists_bool
            and sha256_val is None
            and (snap_entry is None or snap_entry.readable)
            and resolution.resolved_path is not None
        ):
            try:
                data = resolution.resolved_path.read_bytes()
                sha256_val = hashlib.sha256(data).hexdigest()
                size_val = len(data)
            except OSError:
                sha256_val = None
                size_val = None
                operation = "unknown"

        # Evaluate existence assertion
        if spec.must_exist:
            if exists_bool:
                ex_status: AssertionStatus = "passed"
                ex_ev_status: EvidenceStatus = "observed"
                ex_msg = f"Artifact '{norm_path}' exists."
                ex_actual = "exists=True"
            elif resolution.dangling_entry_exists:
                ex_status = "failed"
                ex_ev_status = "observed"
                ex_msg = f"Artifact '{norm_path}' is a broken internal symlink."
                ex_actual = "dangling_symlink"
            else:
                ex_status = "failed"
                ex_ev_status = "absent"
                ex_msg = f"Required artifact '{norm_path}' does not exist."
                ex_actual = "absent"
        else:
            if exists_bool:
                ex_status = "failed"
                ex_ev_status = "observed"
                ex_msg = f"Artifact '{norm_path}' exists on disk but must_exist=false."
                ex_actual = "exists=True"
            elif resolution.dangling_entry_exists:
                ex_status = "failed"
                ex_ev_status = "observed"
                ex_msg = f"Dangling symlink '{norm_path}' exists on disk but must_exist=false."
                ex_actual = "dangling_symlink"
            else:
                ex_status = "passed"
                ex_ev_status = "absent"
                ex_msg = f"Artifact '{norm_path}' is absent as expected."
                ex_actual = "absent"

        ex_assertion = AssertionResult(
            assertion_id=existence_id,
            category="artifact",
            status=ex_status,
            evidence_status=ex_ev_status,
            message=_redact_text(ex_msg),
            evidence_refs=ref,
            expected=expected_existence,
            actual=ex_actual,
        )
        assertions.append(ex_assertion)

        item_assertions: list[AssertionResult] = [ex_assertion]
        has_content_checks = (
            spec.format != "any"
            or bool(spec.required_fields)
            or bool(spec.optional_fields)
            or spec.json_schema is not None
            or bool(spec.contains)
        )
        if spec.must_exist and exists_bool and has_content_checks:
            content_assertion = _evaluate_content_assertion(
                index=index,
                spec=spec,
                norm_path=norm_path,
                resolution=resolution,
                snap_entry=snap_entry,
            )
            assertions.append(content_assertion)
            item_assertions.append(content_assertion)

        if any(a.status == "failed" for a in item_assertions):
            art_status = "failed"
            art_msg = next(a.message for a in item_assertions if a.status == "failed")
        elif any(a.status == "inconclusive" for a in item_assertions):
            art_status = "inconclusive"
            art_msg = next(a.message for a in item_assertions if a.status == "inconclusive")
        else:
            art_status = "passed"
            art_msg = item_assertions[-1].message

        artifacts.append(
            ArtifactResult(
                path=norm_path,
                must_exist=spec.must_exist,
                exists=exists_bool,
                operation=operation,
                sha256=sha256_val,
                size_bytes=size_val,
                symlink_violation=False,
                status=art_status,
                message=_redact_text(art_msg),
            )
        )

    return assertions, artifacts


__all__ = ["evaluate_artifacts"]
