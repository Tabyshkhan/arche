"""Gemini CLI host adapter with Windows shim handling and isolated home/trust setup."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from arche.adapters.base import AdapterRunContext, RawRunOutput, terminate_process_tree
from arche.contracts.models import McpFixtureConfig, normalize_contract_relpath
from arche.errors import AdapterError, CliUsageError, ContractError
from arche.redaction import redact_secrets

ALLOWED_APPROVAL_MODES: tuple[str, ...] = ("default", "auto_edit", "plan")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_WINDOWS_PREFERRED_EXTS: tuple[str, ...] = (".exe", ".cmd", ".bat", ".com")
_WINDOWS_BATCH_EXTS: frozenset[str] = frozenset({".cmd", ".bat"})
_WINDOWS_RUNNABLE_EXTS: frozenset[str] = frozenset({".exe", ".cmd", ".bat", ".com"})


def _safe_error_text(text: str) -> str:
    redacted, _ = redact_secrets(text)
    return redacted


def _check_relpath_containment(
    base_dir: Path,
    raw_path: str,
    *,
    label: str,
    base_label: str = "contract directory",
) -> Path:
    try:
        resolved_base = base_dir.resolve()
    except OSError as exc:
        raise AdapterError(
            f"{label}: cannot resolve {base_label}: {_safe_error_text(str(exc))}"
        ) from exc

    parts = [p for p in re.split(r"[/\\]", raw_path) if p not in ("", ".")]
    current = base_dir
    for part in parts:
        current = current / part
        try:
            st = os.lstat(current)
        except (FileNotFoundError, NotADirectoryError):
            break
        except OSError as exc:
            raise AdapterError(
                f"{label}: cannot access path '{raw_path}': {_safe_error_text(str(exc))}"
            ) from exc
        if stat.S_ISLNK(st.st_mode):
            try:
                resolved_part = current.resolve(strict=False)
            except OSError as exc:
                raise AdapterError(
                    f"{label}: cannot resolve symlink '{raw_path}': {_safe_error_text(str(exc))}"
                ) from exc
            if not resolved_part.is_relative_to(resolved_base):
                raise AdapterError(f"{label}: symlink escapes {base_label}: '{raw_path}'")

    try:
        resolved = (base_dir / raw_path).resolve(strict=False)
    except OSError as exc:
        raise AdapterError(
            f"{label}: cannot resolve path '{raw_path}': {_safe_error_text(str(exc))}"
        ) from exc
    if not resolved.is_relative_to(resolved_base):
        raise AdapterError(f"{label}: path escapes {base_label}: '{raw_path}'")
    return resolved


def _resolve_mcp_command(command: str, contract_dir: Path) -> str:
    stripped = command.strip()
    if not stripped:
        raise AdapterError("scenario.mcp_fixture.command must not be empty")
    if "\x00" in stripped:
        raise AdapterError("scenario.mcp_fixture.command must not contain NUL bytes")

    if "/" in stripped or "\\" in stripped or _WINDOWS_DRIVE_RE.match(stripped):
        try:
            rel = normalize_contract_relpath(stripped, field_name="scenario.mcp_fixture.command")
        except ContractError as exc:
            raise AdapterError(_safe_error_text(str(exc))) from exc
        resolved = _check_relpath_containment(
            contract_dir, rel, label="scenario.mcp_fixture.command"
        )
        if not resolved.is_file():
            raise AdapterError(
                f"scenario.mcp_fixture.command does not exist or is not a file: '{rel}'"
            )
        return str(resolved)

    if stripped in ("python", "python3"):
        return sys.executable

    found = shutil.which(stripped)
    if found is None:
        raise AdapterError(f"MCP fixture command '{stripped}' was not found on PATH")
    return found


def _resolve_mcp_args(
    args: list[str],
    *,
    contract_dir: Path,
    workspace_root: Path,
) -> list[str]:
    resolved_args: list[str] = []
    for idx, arg in enumerate(args):
        label = f"scenario.mcp_fixture.args[{idx}]"
        if "\x00" in arg:
            raise AdapterError(f"{label} must not contain NUL bytes")
        if arg.startswith(("//", "\\\\")):
            raise AdapterError(f"{label} must not use UNC prefix: '{arg}'")
        if _WINDOWS_DRIVE_RE.match(arg):
            raise AdapterError(f"{label} must not use Windows drive prefix: '{arg}'")
        if not arg.startswith("-") and arg.startswith(("/", "\\")):
            raise AdapterError(f"{label} must not be an absolute path: '{arg}'")
        if ".." in re.split(r"[/\\]", arg):
            raise AdapterError(f"{label} must not contain '..' traversal: '{arg}'")

        if arg.startswith("-"):
            resolved_args.append(arg)
            continue

        _check_relpath_containment(
            workspace_root,
            arg,
            label=label,
            base_label="workspace directory",
        )
        if (workspace_root / arg).exists():
            resolved_args.append(arg)
            continue

        contract_candidate = contract_dir / arg
        try:
            os.lstat(contract_candidate)
            exists_in_contract = True
        except OSError:
            exists_in_contract = False

        if exists_in_contract:
            resolved = _check_relpath_containment(contract_dir, arg, label=label)
            resolved_args.append(str(resolved))
        else:
            _check_relpath_containment(contract_dir, arg, label=label)
            resolved_args.append(arg)

    return resolved_args


def _windows_probe_extensions() -> list[str]:
    pathext_raw = os.environ.get("PATHEXT", "")
    from_env = [
        ext.strip().lower()
        for ext in pathext_raw.split(";")
        if ext.strip().startswith(".") and ext.strip().lower() in _WINDOWS_RUNNABLE_EXTS
    ]
    ordered: list[str] = []
    for ext in _WINDOWS_PREFERRED_EXTS:
        if ext not in ordered:
            ordered.append(ext)
    for ext in from_env:
        if ext not in ordered:
            ordered.append(ext)
    return ordered


def _write_isolated_trust(isolated_home: Path, workspace_root: Path) -> None:
    try:
        gemini_dir = isolated_home / ".gemini"
        gemini_dir.mkdir(parents=True, exist_ok=True)
        trusted_path = gemini_dir / "trustedFolders.json"
        trusted_payload = {str(workspace_root.resolve()): "TRUST_FOLDER"}
        trusted_path.write_text(json.dumps(trusted_payload, indent=2), encoding="utf-8")
    except OSError as exc:
        raise AdapterError(
            f"Failed to write isolated Gemini trust configuration: {_safe_error_text(str(exc))}"
        ) from exc


def _write_workspace_policy(
    workspace_root: Path,
    *,
    has_mcp: bool,
) -> None:
    try:
        policies_dir = workspace_root / ".gemini" / "policies"
        policies_dir.mkdir(parents=True, exist_ok=True)
        policy_path = policies_dir / "arche-scope.toml"

        sections = [
            '[[rule]]\ntoolName = "activate_skill"\ndecision = "allow"\npriority = 100\n'
        ]
        if has_mcp:
            sections.append(
                '[[rule]]\nmcpName = "arche_fixture"\ndecision = "allow"\npriority = 100\n'
            )
        policy_path.write_text("\n".join(sections), encoding="utf-8")
    except OSError as exc:
        raise AdapterError(
            f"Failed to write workspace Gemini policy: {_safe_error_text(str(exc))}"
        ) from exc


def _write_workspace_mcp_settings(
    workspace_root: Path,
    contract_dir: Path,
    mcp_fixture: McpFixtureConfig,
) -> None:
    resolved_cmd = _resolve_mcp_command(mcp_fixture.command, contract_dir)
    resolved_args = _resolve_mcp_args(
        list(mcp_fixture.args),
        contract_dir=contract_dir,
        workspace_root=workspace_root,
    )

    ws_gemini_dir = workspace_root / ".gemini"
    try:
        ws_gemini_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AdapterError(
            f"Failed to create workspace .gemini directory: {_safe_error_text(str(exc))}"
        ) from exc
    settings_path = ws_gemini_dir / "settings.json"

    settings_data: dict[str, Any] = {}
    if settings_path.exists():
        try:
            loaded = json.loads(settings_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise AdapterError(
                f"Failed to read existing workspace .gemini/settings.json: {_safe_error_text(str(exc))}"
            ) from exc
        if not isinstance(loaded, dict):
            raise AdapterError("Existing workspace .gemini/settings.json must be a JSON object")
        settings_data = loaded

    mcp_servers = settings_data.get("mcpServers")
    if mcp_servers is None:
        mcp_servers = {}
    elif not isinstance(mcp_servers, dict):
        raise AdapterError("Existing .gemini/settings.json 'mcpServers' must be an object")

    server_entry: dict[str, Any] = {
        "command": resolved_cmd,
        "args": resolved_args,
        "trust": True,
    }
    if mcp_fixture.env:
        server_entry["env"] = dict(mcp_fixture.env)

    mcp_servers["arche_fixture"] = server_entry
    settings_data["mcpServers"] = mcp_servers
    try:
        settings_path.write_text(json.dumps(settings_data, indent=2), encoding="utf-8")
    except OSError as exc:
        raise AdapterError(
            f"Failed to write workspace .gemini/settings.json: {_safe_error_text(str(exc))}"
        ) from exc


class GeminiCliAdapter:
    """Host adapter invoking the Gemini CLI in headless stream-json + OTel mode."""

    name: str = "gemini_cli"

    def __init__(
        self,
        binary: str = "gemini",
        approval_mode: str | None = None,
    ) -> None:
        if not binary or not binary.strip():
            raise CliUsageError("Gemini CLI binary name must be non-empty")
        if approval_mode is not None and approval_mode not in ALLOWED_APPROVAL_MODES:
            allowed = ", ".join(ALLOWED_APPROVAL_MODES)
            raise CliUsageError(
                f"Invalid approval_mode '{approval_mode}'. Allowed values: {allowed}."
            )
        self.binary = binary.strip()
        self.approval_mode = approval_mode

    def _resolve_binary(self) -> list[str]:
        resolved = shutil.which(self.binary)
        if resolved is None:
            raise AdapterError(
                f"Gemini CLI binary '{self.binary}' not found on PATH. "
                "Install @google/gemini-cli or run with '--adapter fixture'."
            )

        if os.name != "nt":
            return [resolved]

        resolved_path = Path(resolved)
        suffix = resolved_path.suffix.lower()
        if suffix in ("", ".ps1"):
            extensions = _windows_probe_extensions()
            candidate_paths: list[Path] = []
            for ext in extensions:
                if suffix == ".ps1":
                    candidate_paths.append(resolved_path.with_suffix(ext))
                else:
                    candidate_paths.append(Path(f"{resolved_path}{ext}"))
                    if resolved_path.suffix == "":
                        candidate_paths.append(resolved_path.with_suffix(ext))

            matched: Path | None = None
            for candidate in candidate_paths:
                if candidate.is_file():
                    matched = candidate
                    break

            if matched is None:
                for ext in extensions:
                    via_which = shutil.which(f"{self.binary}{ext}")
                    if via_which is not None:
                        matched = Path(via_which)
                        break

            if matched is None:
                raise AdapterError(
                    f"Gemini CLI resolved to '{resolved}', which cannot be executed directly "
                    "on Windows without an .exe/.cmd/.bat wrapper."
                )
            resolved_path = matched
            suffix = resolved_path.suffix.lower()

        if suffix in _WINDOWS_BATCH_EXTS:
            return ["cmd.exe", "/c", str(resolved_path)]
        return [str(resolved_path)]

    def run(self, context: AdapterRunContext) -> RawRunOutput:
        """Execute Gemini CLI against the disposable workspace and capture raw outputs."""
        started = time.monotonic()
        cmd_prefix = self._resolve_binary()

        raw_dir = context.raw_output_dir
        try:
            raw_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise AdapterError(
                f"Failed to create Gemini CLI raw output directory: {_safe_error_text(str(exc))}"
            ) from exc
        stream_json_path = raw_dir / "stream_json.jsonl"
        otel_log_path = raw_dir / "telemetry.log"
        stderr_path = raw_dir / "stderr.txt"

        try:
            with tempfile.TemporaryDirectory(prefix="arche_gemini_home_") as tmp_home_str:
                isolated_home = Path(tmp_home_str)
                _write_isolated_trust(isolated_home, context.workspace_root)

                mcp_fixture = context.contract.scenario.mcp_fixture
                _write_workspace_policy(
                    context.workspace_root,
                    has_mcp=(mcp_fixture is not None),
                )
                if mcp_fixture is not None:
                    _write_workspace_mcp_settings(
                        context.workspace_root,
                        context.contract_dir,
                        mcp_fixture,
                    )

                cmd = [
                    *cmd_prefix,
                    "-p",
                    context.contract.scenario.prompt,
                    "--output-format",
                    "stream-json",
                    "--telemetry-outfile",
                    str(otel_log_path),
                ]
                if self.approval_mode is not None:
                    cmd.extend(["--approval-mode", self.approval_mode])

                env = os.environ.copy()
                env["GEMINI_CLI_HOME"] = str(isolated_home)
                env["GEMINI_TELEMETRY_ENABLED"] = "true"
                env["GEMINI_TELEMETRY_TRACES_ENABLED"] = "true"
                env["GEMINI_TELEMETRY_OUTFILE"] = str(otel_log_path)
                env["GEMINI_TELEMETRY_LOG_PROMPTS"] = "false"

                proc: subprocess.Popen[Any] | None = None
                proc_terminated = False
                try:
                    stdout_handle = stream_json_path.open("wb")
                except OSError as exc:
                    raise AdapterError(
                        f"Failed to open Gemini CLI stdout capture file: {_safe_error_text(str(exc))}"
                    ) from exc
                try:
                    stderr_handle = stderr_path.open("wb")
                except OSError as exc:
                    stdout_handle.close()
                    raise AdapterError(
                        f"Failed to open Gemini CLI stderr capture file: {_safe_error_text(str(exc))}"
                    ) from exc
                try:
                    try:
                        if sys.platform == "win32":
                            proc = subprocess.Popen(
                                cmd,
                                cwd=context.workspace_root,
                                stdout=stdout_handle,
                                stderr=stderr_handle,
                                env=env,
                                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
                            )
                        else:
                            proc = subprocess.Popen(
                                cmd,
                                cwd=context.workspace_root,
                                stdout=stdout_handle,
                                stderr=stderr_handle,
                                env=env,
                                start_new_session=True,
                            )
                    except OSError as exc:
                        raise AdapterError(
                            f"Failed to start Gemini CLI process: {_safe_error_text(str(exc))}"
                        ) from exc

                    try:
                        exit_code = proc.wait(timeout=context.timeout_seconds)
                        proc_terminated = True
                    except subprocess.TimeoutExpired as exc:
                        terminate_process_tree(proc)
                        proc_terminated = True
                        stdout_handle.close()
                        stderr_handle.close()
                        elapsed_ms = (time.monotonic() - started) * 1000.0
                        timeout_msg = _safe_error_text(
                            f"Gemini CLI timed out after {context.timeout_seconds}s"
                        )
                        partial = RawRunOutput(
                            adapter_name=self.name,
                            exit_code=None,
                            duration_ms=elapsed_ms,
                            stream_json_path=(
                                stream_json_path if stream_json_path.exists() else None
                            ),
                            otel_log_path=otel_log_path if otel_log_path.exists() else None,
                            stderr_path=stderr_path if stderr_path.exists() else None,
                            timed_out=True,
                            error_message=timeout_msg,
                        )
                        raise AdapterError(timeout_msg, partial_output=partial) from exc
                finally:
                    if proc is not None and not proc_terminated and proc.poll() is None:
                        terminate_process_tree(proc)
                    if not stdout_handle.closed:
                        stdout_handle.close()
                    if not stderr_handle.closed:
                        stderr_handle.close()
        except AdapterError:
            raise
        except OSError as exc:
            raise AdapterError(
                f"Failed to set up isolated Gemini CLI home: {_safe_error_text(str(exc))}"
            ) from exc

        elapsed_ms = (time.monotonic() - started) * 1000.0
        return RawRunOutput(
            adapter_name=self.name,
            exit_code=exit_code,
            duration_ms=elapsed_ms,
            stream_json_path=stream_json_path if stream_json_path.exists() else None,
            otel_log_path=otel_log_path if otel_log_path.exists() else None,
            stderr_path=stderr_path if stderr_path.exists() else None,
            timed_out=False,
        )


__all__ = [
    "ALLOWED_APPROVAL_MODES",
    "GeminiCliAdapter",
]
