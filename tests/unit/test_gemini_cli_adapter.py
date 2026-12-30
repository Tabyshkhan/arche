"""Unit and mocked-subprocess tests for GeminiCliAdapter."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from arche.adapters.base import AdapterRunContext
from arche.adapters.gemini_cli import ALLOWED_APPROVAL_MODES, GeminiCliAdapter
from arche.contracts import load_contract_bytes
from arche.errors import AdapterError, CliUsageError


def _make_contract(*, with_mcp: bool = False, timeout_seconds: int = 10) -> Any:
    mcp_block = ""
    if with_mcp:
        mcp_block = """\
  mcp_fixture:
    command: python
    args: ["mock_mcp.py"]
    env:
      MCP_TOKEN: "secret-mcp-token-value"
"""
    yaml_text = f"""\
contract_version: "0.1"
capability:
  name: deploy-python-service
  entrypoint: SKILL.md
scenario:
  id: gemini-unit
  prompt: "Run the deploy skill"
  timeout_seconds: {timeout_seconds}
{mcp_block}
expectations:
  activation:
    mode: required
"""
    contract, _ = load_contract_bytes(yaml_text.encode("utf-8"))
    return contract


def _has_live_gemini_auth() -> bool:
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return True
    oauth_creds = Path.home() / ".gemini" / "oauth_creds.json"
    return oauth_creds.is_file()


def test_approval_mode_validation() -> None:
    assert ALLOWED_APPROVAL_MODES == ("default", "auto_edit", "plan")

    for mode in (None, "default", "auto_edit", "plan"):
        adapter = GeminiCliAdapter(approval_mode=mode)
        assert adapter.approval_mode == mode

    with pytest.raises(CliUsageError, match="yolo"):
        GeminiCliAdapter(approval_mode="yolo")

    with pytest.raises(CliUsageError, match="Invalid approval_mode"):
        GeminiCliAdapter(approval_mode="unrestricted")

    with pytest.raises(CliUsageError):
        GeminiCliAdapter(binary="   ")


def test_missing_binary_raises_adapter_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    adapter = GeminiCliAdapter(binary="gemini")
    ws = tmp_path / "ws"
    ws.mkdir()

    with pytest.raises(AdapterError, match="--adapter fixture"):
        adapter.run(
            AdapterRunContext(
                workspace_root=ws,
                contract=_make_contract(),
                contract_dir=tmp_path,
                raw_output_dir=tmp_path / "raw",
                timeout_seconds=10,
            )
        )


def test_windows_shim_resolution_cmd_and_exe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir = tmp_path / "npm_bin"
    bin_dir.mkdir()
    posix_shim = bin_dir / "gemini"
    posix_shim.write_text("#!/bin/sh\n", encoding="utf-8")
    cmd_shim = bin_dir / "gemini.cmd"
    cmd_shim.write_text("@echo off\r\n", encoding="utf-8")

    # Keep pathlib on the host OS while simulating Windows adapter behavior.
    monkeypatch.setattr("arche.adapters.gemini_cli.Path", type(tmp_path))
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setenv("PATHEXT", ".COM;.EXE;.BAT;.CMD")
    monkeypatch.setattr(shutil, "which", lambda name: str(posix_shim) if name == "gemini" else None)

    prefix = GeminiCliAdapter()._resolve_binary()
    assert prefix == ["cmd.exe", "/c", str(cmd_shim)]

    # .exe preferred over .cmd if present
    exe_bin = bin_dir / "gemini.exe"
    exe_bin.write_text("", encoding="utf-8")
    prefix_exe = GeminiCliAdapter()._resolve_binary()
    assert prefix_exe == [str(exe_bin)]

    # Bare extensionless with no .exe/.cmd/.bat wrapper raises AdapterError instead of WinError 193
    exe_bin.unlink()
    cmd_shim.unlink()
    with pytest.raises(AdapterError, match="cannot be executed directly"):
        GeminiCliAdapter()._resolve_binary()

    # .ps1 falls back to .bat wrapper via cmd.exe /c
    ps1_shim = bin_dir / "gemini.ps1"
    ps1_shim.write_text("Write-Output 'hi'\n", encoding="utf-8")
    bat_shim = bin_dir / "gemini.bat"
    bat_shim.write_text("@echo off\r\n", encoding="utf-8")
    monkeypatch.setattr(shutil, "which", lambda name: str(ps1_shim) if name == "gemini" else None)
    assert GeminiCliAdapter()._resolve_binary() == ["cmd.exe", "/c", str(bat_shim)]


def test_mcp_symlink_escape_rejected_before_spawn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import stat as stat_mod
    from types import SimpleNamespace

    contract_dir = tmp_path / "contract"
    contract_dir.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("print('outside')\n", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()

    fake_link = contract_dir / "mock_mcp.py"
    real_lstat = os.lstat
    real_resolve = Path.resolve

    def fake_lstat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> object:
        if Path(path) == fake_link:
            return SimpleNamespace(st_mode=stat_mod.S_IFLNK | 0o777)
        return real_lstat(path)

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == fake_link:
            return outside.resolve()
        return real_resolve(self, strict=strict)

    fake_bin = str(tmp_path / ("gemini.exe" if os.name == "nt" else "gemini"))
    monkeypatch.setattr(shutil, "which", lambda _name: fake_bin)
    monkeypatch.setattr(os, "lstat", fake_lstat)
    monkeypatch.setattr(Path, "resolve", fake_resolve)

    with pytest.raises(AdapterError, match="escapes contract directory"):
        GeminiCliAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=_make_contract(with_mcp=True),
                contract_dir=contract_dir,
                raw_output_dir=tmp_path / "raw",
                timeout_seconds=10,
            )
        )


def test_isolated_home_trust_policy_settings_and_env_without_touching_global_home(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_user_home = tmp_path / "user_home"
    fake_user_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_user_home))

    contract_dir = tmp_path / "contract"
    contract_dir.mkdir()
    (contract_dir / "mock_mcp.py").write_text("print('mcp')\n", encoding="utf-8")

    ws = tmp_path / "ws"
    ws.mkdir()
    raw_dir = tmp_path / "run_out" / "raw"

    fake_bin = str(tmp_path / ("gemini.exe" if os.name == "nt" else "gemini"))
    monkeypatch.setattr(shutil, "which", lambda _name: fake_bin)
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyD1234567890abcdefghijklmno")

    captured: dict[str, Any] = {}

    class FakeProc:
        def __init__(
            self,
            cmd: list[str],
            *,
            cwd: Path,
            stdout: Any,
            stderr: Any,
            env: dict[str, str],
            **_kwargs: Any,
        ) -> None:
            captured["cmd"] = cmd
            captured["cwd"] = cwd
            captured["env"] = dict(env)

            isolated_home = Path(env["GEMINI_CLI_HOME"])
            trusted_file = isolated_home / ".gemini" / "trustedFolders.json"
            captured["trusted_exists_during_run"] = trusted_file.is_file()
            captured["trusted_content"] = json.loads(trusted_file.read_text(encoding="utf-8"))
            captured["isolated_home"] = isolated_home

            stdout.write(b'{"type":"init","session_id":"s1"}\n{"type":"result","status":"success"}\n')
            stderr.write(b"")
            Path(env["GEMINI_TELEMETRY_OUTFILE"]).write_text(
                '{\n  "event.name": "gemini_cli.config"\n}\n',
                encoding="utf-8",
            )
            self.returncode = 0
            self.pid = 12345

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def poll(self) -> int:
            return 0

    monkeypatch.setattr(subprocess, "Popen", FakeProc)

    adapter = GeminiCliAdapter(approval_mode="auto_edit")
    out = adapter.run(
        AdapterRunContext(
            workspace_root=ws,
            contract=_make_contract(with_mcp=True),
            contract_dir=contract_dir,
            raw_output_dir=raw_dir,
            timeout_seconds=15,
        )
    )

    assert out.adapter_name == "gemini_cli"
    assert out.exit_code == 0
    assert out.timed_out is False

    # Global ~/.gemini was NEVER touched
    assert not (fake_user_home / ".gemini").exists()

    # Isolated GEMINI_CLI_HOME was outside workspace_root, contained trustedFolders.json, and was cleaned up
    assert captured["trusted_exists_during_run"] is True
    assert captured["trusted_content"] == {str(ws.resolve()): "TRUST_FOLDER"}
    assert not captured["isolated_home"].is_relative_to(ws)
    assert not captured["isolated_home"].exists()

    # Telemetry & approval flags and env
    cmd = captured["cmd"]
    assert cmd[0] == fake_bin
    assert "-p" in cmd
    assert "--output-format" in cmd
    assert "stream-json" in cmd
    assert "--telemetry-outfile" in cmd
    assert "--approval-mode" in cmd and "auto_edit" in cmd
    assert "--yolo" not in cmd
    assert "windows-native" not in cmd

    env = captured["env"]
    assert env["GEMINI_TELEMETRY_ENABLED"] == "true"
    assert env["GEMINI_TELEMETRY_TRACES_ENABLED"] == "true"
    assert env["GEMINI_TELEMETRY_LOG_PROMPTS"] == "false"
    assert env["GEMINI_TELEMETRY_OUTFILE"] == str(raw_dir / "telemetry.log")

    # Workspace-scoped policy and settings
    policy_path = ws / ".gemini" / "policies" / "arche-scope.toml"
    assert policy_path.is_file()
    policy_text = policy_path.read_text(encoding="utf-8")
    assert 'toolName = "activate_skill"' in policy_text
    assert 'mcpName = "arche_fixture"' in policy_text

    settings_path = ws / ".gemini" / "settings.json"
    assert settings_path.is_file()
    settings_data = json.loads(settings_path.read_text(encoding="utf-8"))
    mcp_cfg = settings_data["mcpServers"]["arche_fixture"]
    assert mcp_cfg["command"] == sys.executable
    assert mcp_cfg["args"] == [str((contract_dir / "mock_mcp.py").resolve())]
    assert mcp_cfg["trust"] is True


def test_timeout_terminates_process_tree_and_preserves_partial_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    raw_dir = tmp_path / "raw"

    fake_bin = str(tmp_path / ("gemini.exe" if os.name == "nt" else "gemini"))
    monkeypatch.setattr(shutil, "which", lambda _name: fake_bin)

    terminated: list[int] = []
    import arche.adapters.gemini_cli as gemini_mod

    monkeypatch.setattr(
        gemini_mod,
        "terminate_process_tree",
        lambda proc: terminated.append(proc.pid),
    )

    class HangingProc:
        def __init__(self, *args: Any, stdout: Any, stderr: Any, **kwargs: Any) -> None:
            stdout.write(b'{"type":"init","session_id":"partial-1"}\n')
            stdout.flush()
            stderr.write(b"hang stderr\n")
            stderr.flush()
            self.pid = 99999
            self.returncode = None

        def wait(self, timeout: float | None = None) -> int:
            raise subprocess.TimeoutExpired(cmd="gemini", timeout=timeout or 1)

        def poll(self) -> int | None:
            return None

    monkeypatch.setattr(subprocess, "Popen", HangingProc)

    with pytest.raises(AdapterError, match="timed out") as exc_info:
        GeminiCliAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=_make_contract(),
                contract_dir=tmp_path,
                raw_output_dir=raw_dir,
                timeout_seconds=1,
            )
        )

    assert terminated == [99999]
    partial = exc_info.value.partial_output
    assert partial is not None
    assert partial.timed_out is True
    assert partial.exit_code is None
    assert partial.stream_json_path is not None
    assert "partial-1" in partial.stream_json_path.read_text(encoding="utf-8")
    assert partial.stderr_path is not None
    assert "hang stderr" in partial.stderr_path.read_text(encoding="utf-8")


def test_error_messages_redact_secrets_and_never_leak_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    secret = "AIzaSyD1234567890abcdefghijklmno"
    monkeypatch.setenv("GEMINI_API_KEY", secret)
    fake_bin = str(tmp_path / ("gemini.exe" if os.name == "nt" else "gemini"))
    monkeypatch.setattr(shutil, "which", lambda _name: fake_bin)

    def failing_popen(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError(f"spawn failed with key {secret}")

    monkeypatch.setattr(subprocess, "Popen", failing_popen)

    with pytest.raises(AdapterError) as exc_info:
        GeminiCliAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=_make_contract(),
                contract_dir=tmp_path,
                raw_output_dir=tmp_path / "raw",
                timeout_seconds=5,
            )
        )

    msg = str(exc_info.value)
    assert secret not in msg
    assert "[REDACTED]" in msg
    assert "GEMINI_API_KEY" not in msg


@pytest.mark.skipif(
    shutil.which("gemini") is None or not _has_live_gemini_auth(),
    reason="gemini CLI binary or live auth credentials are not available",
)
def test_live_gemini_cli_smoke(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    skill_dir = ws / ".gemini" / "skills" / "deploy-python-service"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("---\nname: deploy-python-service\n---\n", encoding="utf-8")

    out = GeminiCliAdapter(approval_mode="plan").run(
        AdapterRunContext(
            workspace_root=ws,
            contract=_make_contract(),
            contract_dir=tmp_path,
            raw_output_dir=tmp_path / "raw",
            timeout_seconds=30,
        )
    )
    assert out.adapter_name == "gemini_cli"


def test_workspace_symlink_escape_and_broken_external_symlink_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import stat as stat_mod
    from types import SimpleNamespace

    contract_dir = tmp_path / "contract"
    contract_dir.mkdir()
    (contract_dir / "mock_mcp.py").write_text("print('ok')\n", encoding="utf-8")
    outside_missing = tmp_path / "outside_missing.py"
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()

    ws = tmp_path / "ws"
    ws.mkdir()

    ws_broken_link = ws / "mock_mcp.py"
    ws_dir_link = ws / "ext_sub"
    real_lstat = os.lstat
    real_resolve = Path.resolve

    def fake_lstat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> object:
        p = Path(path)
        if p in (ws_broken_link, ws_dir_link):
            return SimpleNamespace(st_mode=stat_mod.S_IFLNK | 0o777)
        return real_lstat(path)

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == ws_broken_link:
            return outside_missing.resolve(strict=False)
        if self == ws_dir_link:
            return outside_dir.resolve(strict=False)
        return real_resolve(self, strict=strict)

    fake_bin = str(tmp_path / ("gemini.exe" if os.name == "nt" else "gemini"))
    monkeypatch.setattr(shutil, "which", lambda _name: fake_bin)
    monkeypatch.setattr(os, "lstat", fake_lstat)
    monkeypatch.setattr(Path, "resolve", fake_resolve)

    with pytest.raises(AdapterError, match="escapes workspace directory"):
        GeminiCliAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=_make_contract(with_mcp=True),
                contract_dir=contract_dir,
                raw_output_dir=tmp_path / "raw1",
                timeout_seconds=10,
            )
        )

    contract_inter, _ = load_contract_bytes(
        b"""\
contract_version: "0.1"
capability:
  name: deploy-python-service
  entrypoint: SKILL.md
scenario:
  id: gemini-ws-inter
  prompt: "Run"
  mcp_fixture:
    command: python
    args: ["ext_sub/script.py"]
expectations: {}
"""
    )
    with pytest.raises(AdapterError, match="escapes workspace directory"):
        GeminiCliAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=contract_inter,
                contract_dir=contract_dir,
                raw_output_dir=tmp_path / "raw2",
                timeout_seconds=10,
            )
        )


def test_setup_oserror_wrapped_into_adapter_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    fake_bin = str(tmp_path / ("gemini.exe" if os.name == "nt" else "gemini"))
    monkeypatch.setattr(shutil, "which", lambda _name: fake_bin)

    blocking_file = tmp_path / "not_a_dir"
    blocking_file.write_text("file", encoding="utf-8")

    with pytest.raises(AdapterError, match="Failed to create Gemini CLI raw output directory"):
        GeminiCliAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=_make_contract(),
                contract_dir=tmp_path,
                raw_output_dir=blocking_file / "raw",
                timeout_seconds=5,
            )
        )

    # Also test OSError when opening stdout/stderr capture files
    raw_dir = tmp_path / "raw_open_fail"
    raw_dir.mkdir()
    (raw_dir / "stream_json.jsonl").mkdir()
    with pytest.raises(AdapterError, match="Failed to open Gemini CLI stdout capture file"):
        GeminiCliAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=_make_contract(),
                contract_dir=tmp_path,
                raw_output_dir=raw_dir,
                timeout_seconds=5,
            )
        )


def test_existing_settings_merge_and_invalid_settings_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contract_dir = tmp_path / "contract"
    contract_dir.mkdir()
    (contract_dir / "mock_mcp.py").write_text("print('ok')\n", encoding="utf-8")
    fake_bin = str(tmp_path / ("gemini.exe" if os.name == "nt" else "gemini"))
    monkeypatch.setattr(shutil, "which", lambda _name: fake_bin)

    class _OkProc:
        pid = 111
        returncode = 0

        def __init__(self, *args: Any, stdout: Any, stderr: Any, env: dict[str, str], **kwargs: Any) -> None:
            del args, kwargs
            stdout.write(b'{"type":"init","session_id":"s-merge"}\n{"type":"result","status":"success"}\n')
            stderr.write(b"")
            Path(env["GEMINI_TELEMETRY_OUTFILE"]).write_text("", encoding="utf-8")

        def wait(self, timeout: float | None = None) -> int:
            del timeout
            return 0

        def poll(self) -> int:
            return 0

    monkeypatch.setattr(subprocess, "Popen", _OkProc)

    # 1. Valid existing .gemini/settings.json preserves unrelated settings & other mcpServers
    ws_merge = tmp_path / "ws_merge"
    (ws_merge / ".gemini").mkdir(parents=True)
    settings_path = ws_merge / ".gemini" / "settings.json"
    settings_path.write_text(
        json.dumps(
            {
                "theme": "dark",
                "mcpServers": {"existing_srv": {"command": "node", "args": ["srv.js"]}},
            }
        ),
        encoding="utf-8",
    )
    out = GeminiCliAdapter().run(
        AdapterRunContext(
            workspace_root=ws_merge,
            contract=_make_contract(with_mcp=True),
            contract_dir=contract_dir,
            raw_output_dir=tmp_path / "raw_merge",
            timeout_seconds=10,
        )
    )
    assert out.exit_code == 0
    merged = json.loads(settings_path.read_text(encoding="utf-8"))
    assert merged["theme"] == "dark"
    assert merged["mcpServers"]["existing_srv"] == {"command": "node", "args": ["srv.js"]}
    assert merged["mcpServers"]["arche_fixture"]["trust"] is True

    # 2. Invalid JSON, non-object JSON, and non-object mcpServers raise AdapterError
    for idx, bad_text in enumerate(
        [
            "{not json",
            json.dumps(["not", "an", "object"]),
            json.dumps({"mcpServers": ["bad"]}),
        ]
    ):
        ws_bad = tmp_path / f"ws_bad_{idx}"
        (ws_bad / ".gemini").mkdir(parents=True)
        (ws_bad / ".gemini" / "settings.json").write_text(bad_text, encoding="utf-8")
        with pytest.raises(AdapterError, match="settings\\.json"):
            GeminiCliAdapter().run(
                AdapterRunContext(
                    workspace_root=ws_bad,
                    contract=_make_contract(with_mcp=True),
                    contract_dir=contract_dir,
                    raw_output_dir=tmp_path / f"raw_bad_{idx}",
                    timeout_seconds=10,
                )
            )


def test_policy_omits_mcp_when_has_mcp_false_and_approval_mode_flags(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    fake_bin = str(tmp_path / ("gemini.exe" if os.name == "nt" else "gemini"))
    monkeypatch.setattr(shutil, "which", lambda _name: fake_bin)
    recorded_cmds: list[list[str]] = []

    class _CapProc:
        pid = 222
        returncode = 0

        def __init__(self, cmd: list[str], *args: Any, stdout: Any, stderr: Any, **kwargs: Any) -> None:
            del args, kwargs
            recorded_cmds.append(cmd)
            stdout.write(b'{"type":"init","session_id":"s-pol"}\n{"type":"result","status":"success"}\n')
            stderr.write(b"")

        def wait(self, timeout: float | None = None) -> int:
            del timeout
            return 0

        def poll(self) -> int:
            return 0

    monkeypatch.setattr(subprocess, "Popen", _CapProc)

    for mode in (None, "default", "plan"):
        GeminiCliAdapter(approval_mode=mode).run(
            AdapterRunContext(
                workspace_root=ws,
                contract=_make_contract(with_mcp=False),
                contract_dir=tmp_path,
                raw_output_dir=tmp_path / f"raw_{mode or 'none'}",
                timeout_seconds=10,
            )
        )

    policy_text = (ws / ".gemini" / "policies" / "arche-scope.toml").read_text(encoding="utf-8")
    assert 'toolName = "activate_skill"' in policy_text
    assert "arche_fixture" not in policy_text
    assert not (ws / ".gemini" / "settings.json").exists()

    assert "--approval-mode" not in recorded_cmds[0]
    assert "--approval-mode" in recorded_cmds[1] and "default" in recorded_cmds[1]
    assert "--approval-mode" in recorded_cmds[2] and "plan" in recorded_cmds[2]


def test_windows_cmd_shim_subprocess_execution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if os.name != "nt":
        pytest.skip("Windows .cmd shim execution test applies only on Windows")

    fake_user_home = tmp_path / "user_home"
    fake_user_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_user_home))

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    worker_py = bin_dir / "fake_gemini_worker.py"
    worker_py.write_text(
        """\
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
otel_idx = args.index("--telemetry-outfile") + 1
otel_path = Path(args[otel_idx])
isolated_home = Path(os.environ["GEMINI_CLI_HOME"])
assert (isolated_home / ".gemini" / "trustedFolders.json").is_file()

sys.stdout.write(json.dumps({"type": "init", "session_id": "cmd-sess"}) + "\\n")
sys.stdout.write(json.dumps({"type": "result", "status": "success"}) + "\\n")
sys.stdout.flush()
otel_path.write_text(json.dumps({"event.name": "gemini_cli.config"}, indent=2) + "\\n", encoding="utf-8")
""",
        encoding="utf-8",
    )
    cmd_shim = bin_dir / "gemini.cmd"
    cmd_shim.write_text(
        f'@echo off\r\n"{sys.executable}" "{worker_py}" %*\r\n',
        encoding="utf-8",
    )
    # Create an extensionless POSIX shim too so _resolve_binary resolves to gemini.cmd -> cmd.exe /c
    (bin_dir / "gemini").write_text("#!/bin/sh\n", encoding="utf-8")

    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    ws = tmp_path / "ws"
    ws.mkdir()
    raw_dir = tmp_path / "raw_cmd"

    out = GeminiCliAdapter(approval_mode="plan").run(
        AdapterRunContext(
            workspace_root=ws,
            contract=_make_contract(with_mcp=False),
            contract_dir=tmp_path,
            raw_output_dir=raw_dir,
            timeout_seconds=15,
        )
    )
    assert out.exit_code == 0
    assert out.timed_out is False
    assert out.stream_json_path is not None
    assert "cmd-sess" in out.stream_json_path.read_text(encoding="utf-8")
    assert out.otel_log_path is not None
    assert "gemini_cli.config" in out.otel_log_path.read_text(encoding="utf-8")
    assert not (fake_user_home / ".gemini").exists()
