"""Deterministic workspace filesystem snapshots and pre/post diffing."""

from __future__ import annotations

import hashlib
import os
import re
import stat
from collections.abc import Sequence
from pathlib import Path

from arche.trace.models import (
    ArtifactSnapshotDiff,
    ParsingStatus,
    SnapshotEntry,
    SourceCaptureStatus,
    TargetResolution,
    WorkspaceSnapshot,
    resolve_workspace_target,
)

_HASH_CHUNK_SIZE = 65536


def _normalize_rel_path(raw: str) -> str:
    """Normalize a relative path to clean POSIX segments without changing invalid inputs."""
    parts = [part for part in re.split(r"[/\\]", raw.strip()) if part not in ("", ".")]
    return "/".join(parts)


def _hash_regular_file(path: Path) -> tuple[str, int]:
    """Compute SHA-256 hex digest and byte size for a file."""
    hasher = hashlib.sha256()
    total_bytes = 0
    with path.open("rb") as handle:
        while chunk := handle.read(_HASH_CHUNK_SIZE):
            hasher.update(chunk)
            total_bytes += len(chunk)
    return hasher.hexdigest(), total_bytes


def capture_workspace_snapshot(workspace_root: Path) -> WorkspaceSnapshot:
    """Capture a deterministic snapshot of workspace_root.

    Walks directories in sorted entry order, hashes regular files and valid internal
    symlinks, records external/broken-external symlinks as symlink_violation=True,
    records broken internal symlinks with dangling_entry_exists=True, and degrades
    coverage on PermissionError/OSError without crashing.
    """
    entries: dict[str, SnapshotEntry] = {}
    inaccessible_dirs: list[str] = []
    warnings: list[str] = []
    file_capture: SourceCaptureStatus = "captured"
    parsing: ParsingStatus = "complete"

    try:
        root_exists = workspace_root.exists()
        root_is_dir = workspace_root.is_dir()
    except OSError as exc:
        return WorkspaceSnapshot(
            entries={},
            inaccessible_dirs=[""],
            file_capture="truncated",
            parsing="failed",
            warnings=[f"Cannot access workspace root '{workspace_root}': {exc}"],
        )

    if not root_exists or not root_is_dir:
        return WorkspaceSnapshot(
            entries={},
            inaccessible_dirs=[],
            file_capture="missing",
            parsing="failed",
            warnings=[f"Workspace root does not exist or is not a directory: '{workspace_root}'"],
        )

    try:
        root_resolved = workspace_root.resolve()
    except OSError as exc:
        return WorkspaceSnapshot(
            entries={},
            inaccessible_dirs=[""],
            file_capture="truncated",
            parsing="failed",
            warnings=[f"Cannot resolve workspace root '{workspace_root}': {exc}"],
        )

    visited_dirs: set[tuple[int, int]] = set()
    try:
        root_stat = os.stat(root_resolved)
        visited_dirs.add((root_stat.st_dev, root_stat.st_ino))
    except OSError:
        pass

    def _walk(current_dir: Path, rel_prefix: str) -> None:
        nonlocal file_capture, parsing
        try:
            with os.scandir(current_dir) as it:
                dir_entries = sorted(it, key=lambda item: item.name)
        except OSError as exc:
            inaccessible_dirs.append(rel_prefix)
            warnings.append(
                f"Cannot scan directory '{rel_prefix or '.'}': {exc}"
            )
            file_capture = "truncated"
            parsing = "partial"
            return

        for dir_entry in dir_entries:
            rel_path = f"{rel_prefix}/{dir_entry.name}" if rel_prefix else dir_entry.name
            entry_path = Path(dir_entry.path)

            try:
                st = os.lstat(entry_path)
            except OSError as exc:
                entries[rel_path] = SnapshotEntry(
                    rel_path=rel_path,
                    exists=True,
                    readable=False,
                    sha256=None,
                    size_bytes=None,
                    symlink_violation=False,
                )
                warnings.append(f"Cannot lstat '{rel_path}': {exc}")
                continue

            if stat.S_ISLNK(st.st_mode):
                try:
                    resolved = entry_path.resolve(strict=False)
                except OSError as exc:
                    entries[rel_path] = SnapshotEntry(
                        rel_path=rel_path,
                        exists=True,
                        readable=False,
                        sha256=None,
                        size_bytes=None,
                        symlink_violation=False,
                    )
                    warnings.append(f"Cannot resolve symlink '{rel_path}': {exc}")
                    continue

                if not resolved.is_relative_to(root_resolved):
                    entries[rel_path] = SnapshotEntry(
                        rel_path=rel_path,
                        exists=False,
                        readable=False,
                        sha256=None,
                        size_bytes=None,
                        symlink_violation=True,
                        dangling_entry_exists=False,
                    )
                    warnings.append(f"Symlink escapes workspace root: '{rel_path}'")
                    continue

                try:
                    target_exists = entry_path.exists()
                except OSError as exc:
                    entries[rel_path] = SnapshotEntry(
                        rel_path=rel_path,
                        exists=True,
                        readable=False,
                        sha256=None,
                        size_bytes=None,
                        symlink_violation=False,
                    )
                    warnings.append(f"Cannot inspect symlink target '{rel_path}': {exc}")
                    continue

                if not target_exists:
                    entries[rel_path] = SnapshotEntry(
                        rel_path=rel_path,
                        exists=False,
                        readable=False,
                        sha256=None,
                        size_bytes=None,
                        symlink_violation=False,
                        dangling_entry_exists=True,
                    )
                    continue

                try:
                    is_target_dir = entry_path.is_dir()
                except OSError as exc:
                    entries[rel_path] = SnapshotEntry(
                        rel_path=rel_path,
                        exists=True,
                        readable=False,
                        sha256=None,
                        size_bytes=None,
                        symlink_violation=False,
                    )
                    warnings.append(f"Cannot stat symlink target '{rel_path}': {exc}")
                    continue

                if is_target_dir:
                    try:
                        target_stat = os.stat(resolved)
                        dir_key = (target_stat.st_dev, target_stat.st_ino)
                    except OSError as exc:
                        inaccessible_dirs.append(rel_path)
                        warnings.append(f"Cannot access symlinked directory '{rel_path}': {exc}")
                        file_capture = "truncated"
                        parsing = "partial"
                        continue
                    if dir_key not in visited_dirs:
                        visited_dirs.add(dir_key)
                        _walk(resolved, rel_path)
                    continue

                try:
                    digest, size_bytes = _hash_regular_file(resolved)
                    entries[rel_path] = SnapshotEntry(
                        rel_path=rel_path,
                        exists=True,
                        readable=True,
                        sha256=digest,
                        size_bytes=size_bytes,
                        symlink_violation=False,
                    )
                except OSError as exc:
                    try:
                        size_bytes_or_none: int | None = os.stat(resolved).st_size
                    except OSError:
                        size_bytes_or_none = None
                    entries[rel_path] = SnapshotEntry(
                        rel_path=rel_path,
                        exists=True,
                        readable=False,
                        sha256=None,
                        size_bytes=size_bytes_or_none,
                        symlink_violation=False,
                    )
                    warnings.append(f"Cannot read file '{rel_path}': {exc}")
                continue

            if stat.S_ISDIR(st.st_mode):
                try:
                    dir_key = (st.st_dev, st.st_ino)
                    visited_dirs.add(dir_key)
                except OSError:
                    pass
                _walk(entry_path, rel_path)
                continue

            if stat.S_ISREG(st.st_mode):
                try:
                    digest, size_bytes = _hash_regular_file(entry_path)
                    entries[rel_path] = SnapshotEntry(
                        rel_path=rel_path,
                        exists=True,
                        readable=True,
                        sha256=digest,
                        size_bytes=size_bytes,
                        symlink_violation=False,
                    )
                except OSError as exc:
                    entries[rel_path] = SnapshotEntry(
                        rel_path=rel_path,
                        exists=True,
                        readable=False,
                        sha256=None,
                        size_bytes=st.st_size,
                        symlink_violation=False,
                    )
                    warnings.append(f"Cannot read file '{rel_path}': {exc}")

    _walk(workspace_root, "")

    if "" in inaccessible_dirs and not entries:
        parsing = "failed"

    sorted_entries = dict(sorted(entries.items(), key=lambda item: item[0]))
    sorted_inaccessible = sorted(set(inaccessible_dirs))
    return WorkspaceSnapshot(
        entries=sorted_entries,
        inaccessible_dirs=sorted_inaccessible,
        file_capture=file_capture,
        parsing=parsing,
        warnings=warnings,
    )


def _is_path_inaccessible(rel_path: str, snapshot: WorkspaceSnapshot | None) -> bool:
    if snapshot is None:
        return True
    if snapshot.file_capture == "missing" or snapshot.parsing == "failed":
        return True
    for prefix in snapshot.inaccessible_dirs:
        if prefix == "":
            return True
        if rel_path == prefix or rel_path.startswith(prefix + "/"):
            return True
    return False


def diff_snapshots(
    pre: WorkspaceSnapshot | None,
    post: WorkspaceSnapshot,
    *,
    target_paths: Sequence[str] = (),
) -> list[ArtifactSnapshotDiff]:
    """Compare pre- and post-execution workspace snapshots deterministically."""
    normalized_targets = {
        norm
        for raw in target_paths
        if (norm := _normalize_rel_path(raw))
    }
    all_paths = sorted(
        set(post.entries.keys())
        | (set(pre.entries.keys()) if pre is not None else set())
        | normalized_targets
    )

    diffs: list[ArtifactSnapshotDiff] = []
    for path in all_paths:
        pre_entry = pre.entries.get(path) if pre is not None else None
        post_entry = post.entries.get(path)

        post_violation = post_entry is not None and post_entry.symlink_violation
        pre_violation = pre_entry is not None and pre_entry.symlink_violation
        if post_violation or pre_violation:
            diffs.append(
                ArtifactSnapshotDiff(
                    path=path,
                    exists=False,
                    sha256=None,
                    size_bytes=None,
                    operation="unknown",
                    symlink_violation=True,
                )
            )
            continue

        if (
            pre is None
            or _is_path_inaccessible(path, pre)
            or _is_path_inaccessible(path, post)
            or (post_entry is not None and post_entry.exists and not post_entry.readable)
            or (pre_entry is not None and pre_entry.exists and not pre_entry.readable)
        ):
            exists_val = post_entry.exists if post_entry is not None else False
            sha_val = (
                post_entry.sha256
                if (post_entry is not None and post_entry.exists and post_entry.readable)
                else None
            )
            size_val = (
                post_entry.size_bytes
                if (post_entry is not None and post_entry.exists)
                else None
            )
            diffs.append(
                ArtifactSnapshotDiff(
                    path=path,
                    exists=exists_val,
                    sha256=sha_val,
                    size_bytes=size_val,
                    operation="unknown",
                    symlink_violation=False,
                )
            )
            continue

        pre_exists = pre_entry.exists if pre_entry is not None else False
        post_exists = post_entry.exists if post_entry is not None else False

        if not pre_exists and post_exists:
            op = "created"
        elif pre_exists and not post_exists:
            op = "deleted"
        elif not pre_exists and not post_exists:
            op = "absent"
        else:
            assert pre_entry is not None and post_entry is not None
            if (
                pre_entry.sha256 is not None
                and post_entry.sha256 is not None
                and pre_entry.sha256 == post_entry.sha256
            ):
                op = "unchanged"
            else:
                op = "modified"

        diffs.append(
            ArtifactSnapshotDiff(
                path=path,
                exists=post_exists,
                sha256=post_entry.sha256 if (post_entry is not None and post_exists) else None,
                size_bytes=post_entry.size_bytes if (post_entry is not None and post_exists) else None,
                operation=op,
                symlink_violation=False,
            )
        )

    return diffs


__all__ = [
    "ArtifactSnapshotDiff",
    "SnapshotEntry",
    "TargetResolution",
    "WorkspaceSnapshot",
    "capture_workspace_snapshot",
    "diff_snapshots",
    "resolve_workspace_target",
]
