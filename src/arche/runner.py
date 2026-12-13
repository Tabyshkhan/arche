"""Contract test runner orchestrating workspace setup, adapter execution, and evaluation."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import stat
import tempfile
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from arche.adapters.base import AdapterRunContext, HostAdapter, RawRunOutput
from arche.adapters.fixture import FixtureAdapter
from arche.adapters.gemini_cli import GeminiCliAdapter
from arche.contracts.loader import load_contract
from arche.contracts.models import normalize_contract_relpath
from arche.errors import AdapterError, CliUsageError, RunnerError
from arche.evaluator.artifacts import evaluate_artifacts
from arche.evaluator.engine import evaluate_contract
from arche.redaction import redact_secrets, redact_value
from arche.reports.json_report import render_json
from arche.reports.junit import render_junit
from arche.reports.models import (
    ArtifactResult,
    AssertionCategory,
    AssertionResult,
    ContractSummary,
    EvaluationReport,
    RunOutcome,
    SummaryCounts,
)
from arche.trace.models import WorkspaceSnapshot
from arche.trace.normalizer import normalize_trace
from arche.trace.snapshot import capture_workspace_snapshot

logger = logging.getLogger(__name__)

_ANSI_ESCAPE_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_STDERR_READ_LIMIT = 4096


def _strip_control_chars(text: str) -> str:
    return _CONTROL_CHAR_RE.sub("", _ANSI_ESCAPE_RE.sub("", text))


def _compute_file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def _verify_no_external_symlinks(base_dir: Path, rel_path: str, *, label: str) -> None:
    resolved_base = base_dir.resolve()
    norm_rel = normalize_contract_relpath(rel_path, field_name=label)
    current = base_dir
    for part in norm_rel.split("/"):
        current = current / part
        try:
            st = os.lstat(current)
        except OSError as exc:
            raise RunnerError(f"{label}: cannot access '{norm_rel}': {exc}") from exc
        if stat.S_ISLNK(st.st_mode):
            resolved_target = current.resolve(strict=False)
            if not resolved_target.is_relative_to(resolved_base):
                raise RunnerError(
                    f"{label}: symlink escapes base directory '{resolved_base}': '{norm_rel}'"
                )


def _stage_fixture_tree(
    src_root: Path,
    dest_root: Path,
) -> None:
    """Recursively copy src_root contents into dest_root, rejecting external symlinks."""
    resolved_src_root = src_root.resolve()
    visited_dirs: set[tuple[int, int]] = set()
    try:
        root_stat = os.stat(resolved_src_root)
        visited_dirs.add((root_stat.st_dev, root_stat.st_ino))
    except OSError as exc:
        raise RunnerError(f"scenario.fixture_dir cannot be accessed: {exc}") from exc

    def _copy_dir(current_src: Path, current_dest: Path, rel_prefix: str) -> None:
        try:
            with os.scandir(current_src) as it:
                entries = sorted(it, key=lambda item: item.name)
        except OSError as exc:
            raise RunnerError(
                f"scenario.fixture_dir: cannot scan '{rel_prefix or '.'}': {exc}"
            ) from exc

        for entry in entries:
            rel_path = f"{rel_prefix}/{entry.name}" if rel_prefix else entry.name
            src_path = Path(entry.path)
            dest_path = current_dest / entry.name

            try:
                st = os.lstat(src_path)
            except OSError as exc:
                raise RunnerError(
                    f"scenario.fixture_dir: cannot stat '{rel_path}': {exc}"
                ) from exc

            if stat.S_ISLNK(st.st_mode):
                resolved_target = src_path.resolve(strict=False)
                if not resolved_target.is_relative_to(resolved_src_root):
                    raise RunnerError(
                        f"scenario.fixture_dir: symlink escapes fixture directory: '{rel_path}'"
                    )
                if not src_path.exists():
                    raise RunnerError(
                        f"scenario.fixture_dir: broken symlink in fixture directory: '{rel_path}'"
                    )
                if src_path.is_dir():
                    target_stat = os.stat(resolved_target)
                    dir_key = (target_stat.st_dev, target_stat.st_ino)
                    if dir_key in visited_dirs:
                        continue
                    visited_dirs.add(dir_key)
                    dest_path.mkdir(parents=True, exist_ok=True)
                    _copy_dir(resolved_target, dest_path, rel_path)
                else:
                    dest_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(resolved_target, dest_path)
                continue

            if stat.S_ISDIR(st.st_mode):
                dir_key = (st.st_dev, st.st_ino)
                if dir_key in visited_dirs:
                    continue
                visited_dirs.add(dir_key)
                dest_path.mkdir(parents=True, exist_ok=True)
                _copy_dir(src_path, dest_path, rel_path)
                continue

            if stat.S_ISREG(st.st_mode):
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_path, dest_path)

    _copy_dir(src_root, dest_root, "")


def _remove_workspace_tree(workspace_root: Path) -> None:
    """Best-effort removal of disposable workspace handling Windows read-only attributes."""

    def _on_rm_error(
        func: Callable[[str], Any],
        path: str,
        exc: BaseException,
    ) -> None:
        del exc
        try:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
            func(path)
        except OSError as retry_exc:
            logger.warning("Could not remove workspace path '%s': %s", path, retry_exc)

    try:
        if workspace_root.exists():
            shutil.rmtree(workspace_root, onexc=_on_rm_error)
    except OSError as exc:
        logger.warning("Failed to remove disposable workspace '%s': %s", workspace_root, exc)


def _resolve_adapter(
    adapter: HostAdapter | str,
    approval_mode: str | None,
) -> HostAdapter:
    if isinstance(adapter, str):
        adapter_name = adapter.strip()
        if adapter_name == "fixture":
            if approval_mode is not None:
                raise CliUsageError(
                    "--approval-mode is not supported when using the 'fixture' adapter."
                )
            return FixtureAdapter()
        if adapter_name == "gemini":
            return GeminiCliAdapter(approval_mode=approval_mode)
        raise CliUsageError(
            f"Unsupported adapter '{adapter}'. Allowed values: 'fixture', 'gemini'."
        )

    if getattr(adapter, "name", None) == "fixture" and approval_mode is not None:
        raise CliUsageError(
            "--approval-mode is not supported when using the 'fixture' adapter."
        )
    return adapter


def _build_error_detail(
    *,
    failure_message: str | None,
    raw_output: RawRunOutput,
    timeout_seconds: int,
) -> str:
    if failure_message:
        raw_msg = failure_message
    elif raw_output.error_message:
        raw_msg = raw_output.error_message
    elif raw_output.timed_out:
        raw_msg = f"Host adapter '{raw_output.adapter_name}' timed out after {timeout_seconds}s"
    else:
        raw_msg = (
            f"Host adapter '{raw_output.adapter_name}' exited with non-zero code "
            f"{raw_output.exit_code}"
        )
        if raw_output.stderr_path is not None and raw_output.stderr_path.is_file():
            try:
                with raw_output.stderr_path.open("rb") as handle:
                    stderr_bytes = handle.read(_STDERR_READ_LIMIT)
                stderr_excerpt = stderr_bytes.decode("utf-8", errors="replace").strip()
            except OSError:
                stderr_excerpt = ""
            if stderr_excerpt:
                clean_excerpt = _strip_control_chars(stderr_excerpt)
                redacted_excerpt, _ = redact_secrets(clean_excerpt)
                if redacted_excerpt:
                    raw_msg = f"{raw_msg}: {redacted_excerpt[:300]}"

    clean_msg = _strip_control_chars(raw_msg)
    redacted, _ = redact_secrets(clean_msg)
    return redacted


def run_contract(
    contract_path: str | Path,
    *,
    adapter: HostAdapter | str = "fixture",
    approval_mode: str | None = None,
    output_dir: str | Path | None = None,
    timeout_override: int | None = None,
    keep_workspace: bool = False,
    write_junit: bool = False,
) -> RunOutcome:
    """Execute a contract inside a disposable workspace, normalize telemetry, and evaluate."""
    if timeout_override is not None and (
        isinstance(timeout_override, bool) or timeout_override <= 0
    ):
        raise CliUsageError("timeout_override must be a positive integer")
    if output_dir is not None:
        try:
            output_dir_str = os.fspath(output_dir)
        except TypeError as exc:
            raise CliUsageError(f"Invalid output_dir '{output_dir}': {exc}") from exc
        if (
            isinstance(output_dir_str, bytes)
            or "\x00" in output_dir_str
            or not output_dir_str.strip()
        ):
            raise CliUsageError("output_dir must be a non-empty path without NUL bytes.")

    host_adapter = _resolve_adapter(adapter, approval_mode)
    loaded = load_contract(contract_path)

    _verify_no_external_symlinks(
        loaded.contract_dir,
        loaded.contract.capability.entrypoint,
        label="capability.entrypoint",
    )
    entrypoint_src = (loaded.contract_dir / loaded.contract.capability.entrypoint).resolve()
    try:
        capability_digest = _compute_file_sha256(entrypoint_src)
    except OSError as exc:
        raise RunnerError(
            f"Failed to read capability entrypoint '{entrypoint_src}': {exc}"
        ) from exc

    run_id = uuid.uuid4().hex
    resolved_output_dir = (
        Path(output_dir) if output_dir is not None else Path(".arche-runs") / run_id
    )
    raw_output_dir = resolved_output_dir / "raw"
    try:
        raw_output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RunnerError(
            f"Failed to create output directory '{raw_output_dir}': {exc}"
        ) from exc

    try:
        workspace_root = Path(tempfile.mkdtemp(prefix="arche_run_"))
    except OSError as exc:
        raise RunnerError(f"Failed to create disposable workspace: {exc}") from exc

    effective_timeout = (
        timeout_override
        if timeout_override is not None
        else loaded.contract.scenario.timeout_seconds
    )

    try:
        entrypoint_basename = Path(loaded.contract.capability.entrypoint).name
        skills_base_dir = (workspace_root / ".gemini" / "skills").resolve(strict=False)
        skill_dest_dir = (skills_base_dir / loaded.contract.capability.name).resolve(strict=False)
        if not skill_dest_dir.is_relative_to(skills_base_dir) or skill_dest_dir == skills_base_dir:
            raise RunnerError(
                f"capability.name '{loaded.contract.capability.name}' escapes workspace skills directory"
            )
        try:
            skill_dest_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(entrypoint_src, skill_dest_dir / entrypoint_basename)
        except OSError as exc:
            raise RunnerError(
                f"Failed to stage capability entrypoint into workspace: {exc}"
            ) from exc

        if loaded.contract.scenario.fixture_dir is not None:
            fixture_src_dir = loaded.contract_dir / loaded.contract.scenario.fixture_dir
            _stage_fixture_tree(fixture_src_dir, workspace_root)

        pre_snapshot = capture_workspace_snapshot(workspace_root)

        adapter_ctx = AdapterRunContext(
            workspace_root=workspace_root,
            contract=loaded.contract,
            contract_dir=loaded.contract_dir,
            raw_output_dir=raw_output_dir,
            timeout_seconds=effective_timeout,
        )

        raw_output: RawRunOutput | None = None
        adapter_failure = False
        runner_failure = False
        failure_message: str | None = None
        started = time.monotonic()

        try:
            raw_output = host_adapter.run(adapter_ctx)
        except AdapterError as exc:
            adapter_failure = True
            failure_message = str(exc)
            raw_output = exc.partial_output
        except RunnerError as exc:
            runner_failure = True
            failure_message = str(exc)
        except (OSError, RuntimeError, ValueError, TypeError, LookupError) as exc:
            runner_failure = True
            failure_message = f"Unexpected runner error during adapter execution: {exc}"

        if raw_output is None:
            raw_output = RawRunOutput(
                adapter_name=host_adapter.name,
                exit_code=None,
                duration_ms=(time.monotonic() - started) * 1000.0,
                stream_json_path=None,
                otel_log_path=None,
                stderr_path=None,
                timed_out=False,
                error_message=failure_message,
            )

        post_snapshot: WorkspaceSnapshot | None = None
        try:
            if workspace_root.exists():
                post_snapshot = capture_workspace_snapshot(workspace_root)
        except OSError as exc:
            logger.warning("Failed to capture post-execution workspace snapshot: %s", exc)

        trace = normalize_trace(
            raw_output,
            loaded.contract,
            run_id=run_id,
            capability_digest=capability_digest,
            contract_digest=loaded.contract_digest,
            pre_snapshot=pre_snapshot,
            post_snapshot=post_snapshot,
        )

        trace_path = resolved_output_dir / "normalized_trace.json"
        try:
            trace_path.write_text(trace.model_dump_json(indent=2), encoding="utf-8")
        except OSError as exc:
            raise RunnerError(
                f"Failed to write normalized trace '{trace_path}': {exc}"
            ) from exc

        is_execution_error = (
            adapter_failure
            or runner_failure
            or raw_output.timed_out
            or raw_output.exit_code not in (0, None)
        )

        if is_execution_error:
            error_detail = _build_error_detail(
                failure_message=failure_message,
                raw_output=raw_output,
                timeout_seconds=effective_timeout,
            )
            err_category: AssertionCategory = (
                "runner" if runner_failure and not adapter_failure else "adapter"
            )
            if raw_output.timed_out:
                actual_str = "timed_out=True"
            elif raw_output.exit_code is not None:
                actual_str = f"exit_code={raw_output.exit_code}"
            else:
                actual_str = "execution_error"

            error_assertion = AssertionResult(
                assertion_id="runner.execution",
                category=err_category,
                status="error",
                evidence_status="unknown",
                message=error_detail,
                expected="Host adapter completes execution with exit code 0",
                actual=actual_str,
            )

            preserved_artifacts: list[ArtifactResult] = []
            if post_snapshot is not None:
                _, preserved_artifacts = evaluate_artifacts(
                    loaded.contract,
                    trace,
                    post_snapshot,
                    workspace_root,
                )

            redacted_metadata, _ = redact_value(dict(loaded.contract.metadata))
            report = EvaluationReport(
                run_id=run_id,
                timestamp_utc=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                adapter=trace.adapter,
                contract_digest=loaded.contract_digest,
                capability_digest=capability_digest,
                contract_summary=ContractSummary(
                    capability_name=loaded.contract.capability.name,
                    scenario_id=loaded.contract.scenario.id,
                    capability_version=loaded.contract.capability.version,
                    metadata=redacted_metadata,
                ),
                overall_status="error",
                summary_counts=SummaryCounts.from_assertions([error_assertion]),
                evidence_coverage=trace.evidence_coverage,
                assertions=[error_assertion],
                artifacts=preserved_artifacts,
                error_detail=error_detail,
            )
        else:
            effective_post = (
                post_snapshot
                if post_snapshot is not None
                else WorkspaceSnapshot(
                    file_capture="missing",
                    parsing="failed",
                    warnings=["Post-execution workspace snapshot missing"],
                )
            )
            report = evaluate_contract(
                loaded.contract,
                trace,
                effective_post,
                workspace_root,
                contract_digest=loaded.contract_digest,
                capability_digest=capability_digest,
            )

        report_path = resolved_output_dir / "report.json"
        try:
            report_path.write_text(render_json(report), encoding="utf-8")
            if write_junit:
                junit_path = resolved_output_dir / "junit.xml"
                junit_path.write_text(render_junit(report), encoding="utf-8")
        except OSError as exc:
            raise RunnerError(f"Failed to write report output: {exc}") from exc
    finally:
        if not keep_workspace:
            _remove_workspace_tree(workspace_root)

    if report.overall_status == "passed":
        exit_code = 0
    elif report.overall_status in ("failed", "inconclusive"):
        exit_code = 1
    else:
        exit_code = 3

    return RunOutcome(
        report=report,
        trace=trace,
        output_dir=resolved_output_dir,
        workspace_root=workspace_root if keep_workspace else None,
        exit_code=exit_code,
    )


__all__ = ["run_contract"]
