"""Unit tests for arche.trace.snapshot."""

from __future__ import annotations

import os
import stat as stat_mod
from pathlib import Path
from types import SimpleNamespace

import pytest

from arche.trace.models import WorkspaceSnapshot
from arche.trace.snapshot import (
    capture_workspace_snapshot,
    diff_snapshots,
    resolve_workspace_target,
)


def _can_create_symlink(tmp_path: Path) -> bool:
    target = tmp_path / "_probe.txt"
    target.write_text("x", encoding="utf-8")
    link = tmp_path / "_probe_link.txt"
    try:
        os.symlink(target, link)
    except OSError:
        return False
    return True


def test_capture_and_diff_all_basic_operations(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "keep.txt").write_text("same", encoding="utf-8")
    (ws / "edit.txt").write_text("v1", encoding="utf-8")
    (ws / "remove.txt").write_text("gone", encoding="utf-8")

    pre = capture_workspace_snapshot(ws)
    assert pre.file_capture == "captured"
    assert pre.parsing == "complete"
    assert list(pre.entries.keys()) == ["edit.txt", "keep.txt", "remove.txt"]
    assert pre.entries["keep.txt"].size_bytes == 4
    assert pre.entries["keep.txt"].sha256 is not None

    # Mutate workspace
    (ws / "edit.txt").write_text("v2-updated", encoding="utf-8")
    (ws / "remove.txt").unlink()
    (ws / "dist").mkdir()
    (ws / "dist" / "out.json").write_text('{"ok": true}', encoding="utf-8")

    post = capture_workspace_snapshot(ws)
    assert list(post.entries.keys()) == ["dist/out.json", "edit.txt", "keep.txt"]

    diffs = diff_snapshots(
        pre,
        post,
        target_paths=["dist\\out.json", "missing.txt", "remove.txt"],
    )
    by_path = {d.path: d for d in diffs}
    assert list(by_path.keys()) == [
        "dist/out.json",
        "edit.txt",
        "keep.txt",
        "missing.txt",
        "remove.txt",
    ]
    assert by_path["dist/out.json"].operation == "created"
    assert by_path["dist/out.json"].exists is True
    assert by_path["dist/out.json"].sha256 is not None
    assert by_path["edit.txt"].operation == "modified"
    assert by_path["keep.txt"].operation == "unchanged"
    assert by_path["remove.txt"].operation == "deleted"
    assert by_path["remove.txt"].exists is False
    assert by_path["remove.txt"].sha256 is None
    assert by_path["missing.txt"].operation == "absent"
    assert by_path["missing.txt"].exists is False


def test_diff_without_pre_snapshot_yields_unknown(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "a.txt").write_text("hello", encoding="utf-8")
    post = capture_workspace_snapshot(ws)

    diffs = diff_snapshots(None, post, target_paths=["missing.txt"])
    by_path = {d.path: d for d in diffs}
    assert by_path["a.txt"].operation == "unknown"
    assert by_path["a.txt"].exists is True
    assert by_path["missing.txt"].operation == "unknown"
    assert by_path["missing.txt"].exists is False


def test_capture_missing_workspace_root(tmp_path: Path) -> None:
    snap = capture_workspace_snapshot(tmp_path / "nonexistent")
    assert snap.file_capture == "missing"
    assert snap.parsing == "failed"
    assert snap.entries == {}


def test_snapshot_symlinks_os(tmp_path: Path) -> None:
    if not _can_create_symlink(tmp_path):
        pytest.skip("OS does not permit unprivileged symlink creation")

    ws = tmp_path / "ws"
    ws.mkdir()
    real_file = ws / "real.txt"
    real_file.write_text("hello", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")

    os.symlink(real_file, ws / "internal_link.txt")
    os.symlink(ws / "missing_target.txt", ws / "broken_internal.txt")
    os.symlink(outside, ws / "external_link.txt")
    os.symlink(tmp_path / "missing_outside.txt", ws / "broken_external.txt")

    pre = WorkspaceSnapshot()
    post = capture_workspace_snapshot(ws)

    assert post.entries["internal_link.txt"].exists is True
    assert post.entries["internal_link.txt"].symlink_violation is False
    assert post.entries["internal_link.txt"].sha256 == post.entries["real.txt"].sha256

    assert post.entries["broken_internal.txt"].exists is False
    assert post.entries["broken_internal.txt"].dangling_entry_exists is True
    assert post.entries["broken_internal.txt"].symlink_violation is False

    assert post.entries["external_link.txt"].symlink_violation is True
    assert post.entries["broken_external.txt"].symlink_violation is True

    diffs = {d.path: d for d in diff_snapshots(pre, post)}
    assert diffs["internal_link.txt"].operation == "created"
    assert diffs["external_link.txt"].operation == "unknown"
    assert diffs["external_link.txt"].symlink_violation is True
    assert diffs["broken_external.txt"].operation == "unknown"
    assert diffs["broken_external.txt"].symlink_violation is True


def test_snapshot_permissions_and_symlinks_mocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "ok.txt").write_text("ok", encoding="utf-8")
    (ws / "denied_dir").mkdir()
    (ws / "locked.txt").write_text("secret", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")

    ext_link = ws / "ext.txt"
    ext_link.write_text("placeholder", encoding="utf-8")

    real_scandir = os.scandir
    real_lstat = os.lstat
    real_resolve = Path.resolve
    real_open = Path.open

    def fake_scandir(path: os.PathLike[str] | str) -> object:
        if Path(path) == ws / "denied_dir":
            raise PermissionError("denied dir")
        return real_scandir(path)

    def fake_lstat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> object:
        if Path(path) == ext_link:
            return SimpleNamespace(st_mode=stat_mod.S_IFLNK | 0o777, st_size=0, st_dev=1, st_ino=999)
        return real_lstat(path)

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == ext_link:
            return outside.resolve()
        return real_resolve(self, strict=strict)

    def fake_open(self: Path, *args: object, **kwargs: object) -> object:
        if self == ws / "locked.txt":
            raise PermissionError("cannot read locked.txt")
        return real_open(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "scandir", fake_scandir)
    monkeypatch.setattr(os, "lstat", fake_lstat)
    monkeypatch.setattr(Path, "resolve", fake_resolve)
    monkeypatch.setattr(Path, "open", fake_open)

    snap = capture_workspace_snapshot(ws)
    assert snap.file_capture == "truncated"
    assert snap.parsing == "partial"
    assert snap.inaccessible_dirs == ["denied_dir"]
    assert snap.entries["ok.txt"].readable is True
    assert snap.entries["locked.txt"].exists is True
    assert snap.entries["locked.txt"].readable is False
    assert snap.entries["locked.txt"].sha256 is None
    assert snap.entries["ext.txt"].symlink_violation is True

    pre = WorkspaceSnapshot(file_capture="captured", parsing="complete")
    diffs = {
        d.path: d
        for d in diff_snapshots(
            pre,
            snap,
            target_paths=["denied_dir/child.txt", "ok.txt", "locked.txt", "absent.txt"],
        )
    }
    assert diffs["denied_dir/child.txt"].operation == "unknown"
    assert diffs["locked.txt"].operation == "unknown"
    assert diffs["locked.txt"].exists is True
    assert diffs["ext.txt"].operation == "unknown"
    assert diffs["ext.txt"].symlink_violation is True
    assert diffs["ok.txt"].operation == "created"
    assert diffs["absent.txt"].operation == "absent"


def test_reexported_resolve_workspace_target(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    res = resolve_workspace_target(tmp_path, "a.txt")
    assert res.exists is True
    assert res.symlink_violation is False
