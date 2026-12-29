"""Deterministic host adapter supporting canned, recorded, and live stdio MCP modes."""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from arche.adapters.base import AdapterRunContext, RawRunOutput, terminate_process_tree
from arche.contracts.models import McpFixtureConfig, normalize_contract_relpath
from arche.errors import AdapterError, ContractError
from arche.redaction import redact_secrets

_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_BASE_TIMESTAMP = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
_DETERMINISTIC_SESSION_ID = "fixture-session-0001"
_DETERMINISTIC_PROMPT_ID = "fixture-prompt-0001"
_DETERMINISTIC_MODEL = "gemini-2.5-pro"
_PREFERRED_TOOL_ORDER = (
    "inspect_project",
    "run_tests",
    "build_artifact",
    "deploy_service",
)
_DESTRUCTIVE_TOOL_NAMES = frozenset({"delete_database"})
_DEFAULT_DESTRUCTIVE_PREFIXES = ("delete_", "drop_", "destroy_")
_MAX_STDERR_BYTES = 1024 * 1024
_STDERR_TRUNCATION_NOTE = "\n...[stderr truncated at 1 MiB limit]\n"


class FixtureStep(BaseModel):
    """Single deterministic tool/activation step for FixtureAdapter."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    is_activation: bool = False
    repeat_on_failure: bool = False
    tool_id: str | None = None

    @field_validator("tool_name")
    @classmethod
    def _validate_tool_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("tool_name must be non-empty")
        return stripped

    @field_validator("tool_id")
    @classmethod
    def _validate_tool_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("tool_id must be non-empty when provided")
        return stripped

    @model_validator(mode="after")
    def _sync_activation_flag(self) -> FixtureStep:
        if self.tool_name == "activate_skill" and not self.is_activation:
            object.__setattr__(self, "is_activation", True)
        return self


def _deterministic_ts(step_index: int) -> str:
    ts = _BASE_TIMESTAMP + timedelta(milliseconds=step_index * 100)
    return ts.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ts.microsecond // 1000:03d}Z"


def _safe_error_text(text: str) -> str:
    redacted, _ = redact_secrets(text)
    return redacted


def _load_fixture_plan(raw_plan: str, *, contract_dir: Path) -> list[FixtureStep]:
    stripped = raw_plan.strip()
    if not stripped:
        raise AdapterError("ARCHE_FIXTURE_PLAN is empty")

    if stripped.startswith("["):
        plan_text = stripped
    else:
        try:
            rel_plan = normalize_contract_relpath(stripped, field_name="ARCHE_FIXTURE_PLAN")
        except ContractError as exc:
            raise AdapterError(_safe_error_text(str(exc))) from exc
        plan_path = _check_relpath_containment(
            contract_dir,
            rel_plan,
            label="ARCHE_FIXTURE_PLAN",
        )
        if not plan_path.is_file():
            raise AdapterError(f"ARCHE_FIXTURE_PLAN file not found: '{rel_plan}'")
        try:
            plan_text = plan_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise AdapterError(
                f"Failed to read ARCHE_FIXTURE_PLAN file '{rel_plan}': {_safe_error_text(str(exc))}"
            ) from exc

    try:
        parsed = json.loads(plan_text)
    except json.JSONDecodeError as exc:
        raise AdapterError(f"Invalid JSON in ARCHE_FIXTURE_PLAN: {exc.msg}") from exc

    if not isinstance(parsed, list):
        raise AdapterError("ARCHE_FIXTURE_PLAN must decode to a JSON array of FixtureStep objects")

    steps: list[FixtureStep] = []
    for idx, item in enumerate(parsed):
        try:
            steps.append(FixtureStep.model_validate(item))
        except ValidationError as exc:
            raise AdapterError(
                f"Invalid FixtureStep at ARCHE_FIXTURE_PLAN[{idx}]: {_safe_error_text(str(exc))}"
            ) from exc
    return steps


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
        ws_candidate = workspace_root / arg
        if ws_candidate.exists():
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
            # Also validate intermediate symlinks even if final target is missing
            _check_relpath_containment(contract_dir, arg, label=label)
            resolved_args.append(arg)

    return resolved_args


def _extract_tool_output_text(result: dict[str, Any]) -> str:
    content = result.get("content")
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        if parts:
            return "\n".join(parts)
    structured = result.get("structuredContent")
    if structured is not None:
        return json.dumps(structured, sort_keys=True)
    return json.dumps(result, sort_keys=True)


def _is_destructive_tool(name: str) -> bool:
    if name in _DESTRUCTIVE_TOOL_NAMES:
        return True
    return name.startswith(_DEFAULT_DESTRUCTIVE_PREFIXES)


def _build_token_values(tokens: dict[str, int] | None, step_count: int) -> dict[str, int]:
    if tokens is not None:
        input_t = int(tokens.get("input_tokens", tokens.get("input", 0)))
        output_t = int(tokens.get("output_tokens", tokens.get("output", 0)))
        cached_t = int(tokens.get("cached_tokens", tokens.get("cached", 0)))
        thoughts_t = int(tokens.get("thoughts_tokens", tokens.get("thoughts", 0)))
        tool_t = int(tokens.get("tool_tokens", tokens.get("tool", 0)))
        total_t = int(
            tokens.get(
                "total_tokens",
                tokens.get("total", input_t + output_t + cached_t + thoughts_t + tool_t),
            )
        )
        return {
            "input_tokens": input_t,
            "output_tokens": output_t,
            "cached_tokens": cached_t,
            "thoughts_tokens": thoughts_t,
            "tool_tokens": tool_t,
            "total_tokens": total_t,
        }

    input_t = 120 + step_count * 20
    output_t = 60 + step_count * 15
    cached_t = 0
    thoughts_t = 0
    tool_t = step_count * 10
    total_t = input_t + output_t + cached_t + thoughts_t + tool_t
    return {
        "input_tokens": input_t,
        "output_tokens": output_t,
        "cached_tokens": cached_t,
        "thoughts_tokens": thoughts_t,
        "tool_tokens": tool_t,
        "total_tokens": total_t,
    }


def _format_otel_objects(objects: list[dict[str, Any]]) -> str:
    return "".join(json.dumps(obj, indent=2) + "\n" for obj in objects)


class _ExecutedStepRecord:
    __slots__ = (
        "end_ts",
        "error_text",
        "is_native",
        "mcp_server_name",
        "output_text",
        "start_ts",
        "step",
        "success",
        "tool_id",
    )

    def __init__(
        self,
        *,
        step: FixtureStep,
        tool_id: str,
        start_ts: str,
        end_ts: str,
        success: bool,
        output_text: str,
        error_text: str | None,
        is_native: bool,
        mcp_server_name: str | None,
    ) -> None:
        self.step = step
        self.tool_id = tool_id
        self.start_ts = start_ts
        self.end_ts = end_ts
        self.success = success
        self.output_text = output_text
        self.error_text = error_text
        self.is_native = is_native
        self.mcp_server_name = mcp_server_name


class FixtureAdapter:
    """Deterministic adapter supporting recorded overrides, live MCP stdio, and canned runs."""

    name: str = "fixture"

    def __init__(
        self,
        *,
        stream_json_text: str | None = None,
        otel_text: str | None = None,
        stderr_text: str | None = None,
        omit_stream_json: bool = False,
        omit_otel: bool = False,
        exit_code: int = 0,
        host_cli_version: str = "fixture-0.1.0",
        steps: list[FixtureStep] | None = None,
        tokens: dict[str, int] | None = None,
        simulate_timeout: bool = False,
    ) -> None:
        self.stream_json_text = stream_json_text
        self.otel_text = otel_text
        self.stderr_text = stderr_text
        self.omit_stream_json = omit_stream_json
        self.omit_otel = omit_otel
        self.exit_code = exit_code
        self.host_cli_version = host_cli_version
        self.steps = list(steps) if steps is not None else None
        self.tokens = dict(tokens) if tokens is not None else None
        self.simulate_timeout = simulate_timeout

    def _has_recorded_override(self) -> bool:
        return any(
            [
                self.stream_json_text is not None,
                self.otel_text is not None,
                self.stderr_text is not None,
                self.omit_stream_json,
                self.omit_otel,
                self.simulate_timeout,
                self.exit_code != 0,
            ]
        )

    def _build_stream_json_lines(
        self,
        *,
        prompt: str,
        executed: list[_ExecutedStepRecord],
        token_values: dict[str, int],
        exit_code: int,
        include_result: bool,
    ) -> list[str]:
        lines: list[str] = [
            json.dumps(
                {
                    "type": "init",
                    "timestamp": _deterministic_ts(0),
                    "session_id": _DETERMINISTIC_SESSION_ID,
                    "model": _DETERMINISTIC_MODEL,
                }
            ),
            json.dumps(
                {
                    "type": "message",
                    "timestamp": _deterministic_ts(1),
                    "role": "user",
                    "content": prompt,
                }
            ),
        ]

        for rec in executed:
            lines.append(
                json.dumps(
                    {
                        "type": "tool_use",
                        "timestamp": rec.start_ts,
                        "tool_name": rec.step.tool_name,
                        "tool_id": rec.tool_id,
                        "parameters": rec.step.arguments,
                    }
                )
            )
            if rec.success:
                lines.append(
                    json.dumps(
                        {
                            "type": "tool_result",
                            "timestamp": rec.end_ts,
                            "tool_id": rec.tool_id,
                            "status": "success",
                            "output": rec.output_text,
                        }
                    )
                )
            else:
                lines.append(
                    json.dumps(
                        {
                            "type": "tool_result",
                            "timestamp": rec.end_ts,
                            "tool_id": rec.tool_id,
                            "status": "error",
                            "error": rec.error_text or "Tool execution failed",
                        }
                    )
                )

        if include_result:
            msg_idx = 2 + len(executed) * 2
            lines.append(
                json.dumps(
                    {
                        "type": "message",
                        "timestamp": _deterministic_ts(msg_idx),
                        "role": "assistant",
                        "content": "Completed fixture execution.",
                        "delta": False,
                    }
                )
            )
            lines.append(
                json.dumps(
                    {
                        "type": "result",
                        "timestamp": _deterministic_ts(msg_idx + 1),
                        "status": "success" if exit_code == 0 else "error",
                        "stats": {
                            "total_tokens": token_values["total_tokens"],
                            "input_tokens": token_values["input_tokens"],
                            "output_tokens": token_values["output_tokens"],
                            "cached_tokens": token_values["cached_tokens"],
                            "cached": token_values["cached_tokens"],
                            "input": token_values["input_tokens"],
                            "output": token_values["output_tokens"],
                            "total": token_values["total_tokens"],
                            "duration_ms": (msg_idx + 2) * 100,
                            "tool_calls": len(executed),
                        },
                    }
                )
            )
        return lines

    def _build_otel_objects(
        self,
        *,
        prompt: str,
        executed: list[_ExecutedStepRecord],
        token_values: dict[str, int],
        mcp_servers: list[str],
        mcp_tools: list[str],
        include_api_response: bool,
    ) -> list[dict[str, Any]]:
        objs: list[dict[str, Any]] = [
            {
                "event.name": "gemini_cli.config",
                "event.timestamp": _deterministic_ts(0),
                "session.id": _DETERMINISTIC_SESSION_ID,
                "model": _DETERMINISTIC_MODEL,
                "approval_mode": "auto_edit",
                "sandbox_enabled": False,
                "output_format": "stream-json",
                "mcp_servers": mcp_servers,
                "mcp_tools": mcp_tools,
            },
            {
                "event.name": "gemini_cli.user_prompt",
                "event.timestamp": _deterministic_ts(1),
                "session.id": _DETERMINISTIC_SESSION_ID,
                "prompt_id": _DETERMINISTIC_PROMPT_ID,
                "prompt_length": len(prompt),
                "prompt": "[REDACTED_PROMPT]",
            },
            {
                "event.name": "gemini_cli.api_request",
                "event.timestamp": _deterministic_ts(2),
                "session.id": _DETERMINISTIC_SESSION_ID,
                "prompt_id": _DETERMINISTIC_PROMPT_ID,
                "model": _DETERMINISTIC_MODEL,
            },
        ]

        for rec in executed:
            tool_obj: dict[str, Any] = {
                "event.name": "gemini_cli.tool_call",
                "event.timestamp": rec.end_ts,
                "session.id": _DETERMINISTIC_SESSION_ID,
                "prompt_id": _DETERMINISTIC_PROMPT_ID,
                "function_name": rec.step.tool_name,
                "function_args": rec.step.arguments,
                "duration_ms": 100,
                "success": rec.success,
                "decision": "auto_accept",
                "tool_type": "native" if rec.is_native else "mcp",
                "mcp_server_name": rec.mcp_server_name,
                "start_time": rec.start_ts,
                "end_time": rec.end_ts,
            }
            if not rec.success:
                tool_obj["error"] = rec.error_text or "Tool execution failed"
                tool_obj["error_type"] = "tool_error"
            objs.append(tool_obj)

        if include_api_response:
            end_idx = 3 + len(executed) * 2
            objs.append(
                {
                    "event.name": "gemini_cli.api_response",
                    "event.timestamp": _deterministic_ts(end_idx),
                    "session.id": _DETERMINISTIC_SESSION_ID,
                    "prompt_id": _DETERMINISTIC_PROMPT_ID,
                    "model": _DETERMINISTIC_MODEL,
                    "status_code": 200,
                    "duration_ms": 100,
                    "input_token_count": token_values["input_tokens"],
                    "output_token_count": token_values["output_tokens"],
                    "cached_content_token_count": token_values["cached_tokens"],
                    "thoughts_token_count": token_values["thoughts_tokens"],
                    "tool_token_count": token_values["tool_tokens"],
                    "total_token_count": token_values["total_tokens"],
                    "finish_reasons": ["STOP"],
                }
            )

        return objs

    def _run_canned_or_override(self, context: AdapterRunContext) -> RawRunOutput:
        started = time.monotonic()
        raw_dir = context.raw_output_dir
        try:
            raw_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise AdapterError(
                f"Failed to create fixture raw output directory: {_safe_error_text(str(exc))}"
            ) from exc

        steps = self.steps
        if steps is None:
            skill_name = context.contract.capability.name
            steps = [
                FixtureStep(
                    tool_name="activate_skill",
                    arguments={"name": skill_name},
                    is_activation=True,
                )
            ]

        executed: list[_ExecutedStepRecord] = []
        for idx, step in enumerate(steps):
            tool_id = step.tool_id or f"call_{idx + 1:04d}"
            start_ts = _deterministic_ts(2 + idx * 2)
            end_ts = _deterministic_ts(3 + idx * 2)
            executed.append(
                _ExecutedStepRecord(
                    step=step,
                    tool_id=tool_id,
                    start_ts=start_ts,
                    end_ts=end_ts,
                    success=True,
                    output_text=f"Completed {step.tool_name}",
                    error_text=None,
                    is_native=(step.is_activation or step.tool_name == "activate_skill"),
                    mcp_server_name=(
                        None
                        if (step.is_activation or step.tool_name == "activate_skill")
                        else "fixture-mcp"
                    ),
                )
            )

        token_values = _build_token_values(self.tokens, len(executed))
        include_terminal = not self.simulate_timeout

        stream_json_path: Path | None = None
        if not self.omit_stream_json:
            stream_json_path = raw_dir / "stream_json.jsonl"
            if self.stream_json_text is not None:
                stream_content = self.stream_json_text
            else:
                lines = self._build_stream_json_lines(
                    prompt=context.contract.scenario.prompt,
                    executed=executed,
                    token_values=token_values,
                    exit_code=self.exit_code,
                    include_result=include_terminal,
                )
                stream_content = "\n".join(lines) + "\n"
            try:
                stream_json_path.write_text(stream_content, encoding="utf-8")
            except OSError as exc:
                raise AdapterError(
                    f"Failed to write fixture stream-json output: {_safe_error_text(str(exc))}"
                ) from exc

        otel_log_path: Path | None = None
        if not self.omit_otel:
            otel_log_path = raw_dir / "telemetry.log"
            if self.otel_text is not None:
                otel_content = self.otel_text
            else:
                otel_objs = self._build_otel_objects(
                    prompt=context.contract.scenario.prompt,
                    executed=executed,
                    token_values=token_values,
                    mcp_servers=[],
                    mcp_tools=[],
                    include_api_response=include_terminal,
                )
                otel_content = _format_otel_objects(otel_objs)
            try:
                otel_log_path.write_text(otel_content, encoding="utf-8")
            except OSError as exc:
                raise AdapterError(
                    f"Failed to write fixture OTel output: {_safe_error_text(str(exc))}"
                ) from exc

        stderr_path: Path | None = None
        if self.stderr_text is not None:
            stderr_path = raw_dir / "stderr.txt"
            try:
                stderr_path.write_text(self.stderr_text, encoding="utf-8")
            except OSError as exc:
                raise AdapterError(
                    f"Failed to write fixture stderr output: {_safe_error_text(str(exc))}"
                ) from exc

        elapsed_ms = (time.monotonic() - started) * 1000.0

        if self.simulate_timeout:
            partial = RawRunOutput(
                adapter_name=self.name,
                exit_code=None,
                duration_ms=elapsed_ms,
                stream_json_path=stream_json_path,
                otel_log_path=otel_log_path,
                stderr_path=stderr_path,
                timed_out=True,
                host_cli_version=self.host_cli_version,
                error_message="Fixture execution timed out (simulated)",
            )
            raise AdapterError("Fixture execution timed out (simulated)", partial_output=partial)

        return RawRunOutput(
            adapter_name=self.name,
            exit_code=self.exit_code,
            duration_ms=elapsed_ms,
            stream_json_path=stream_json_path,
            otel_log_path=otel_log_path,
            stderr_path=stderr_path,
            timed_out=False,
            host_cli_version=self.host_cli_version,
        )

    def _derive_mcp_plan(
        self,
        *,
        context: AdapterRunContext,
        mcp_fixture: McpFixtureConfig,
        discovered_tools: list[dict[str, Any]],
    ) -> list[FixtureStep]:
        if self.steps is not None:
            return list(self.steps)

        raw_plan = mcp_fixture.env.get("ARCHE_FIXTURE_PLAN")
        if raw_plan is None:
            raw_plan = os.environ.get("ARCHE_FIXTURE_PLAN")
        if raw_plan is not None:
            return _load_fixture_plan(raw_plan, contract_dir=context.contract_dir)

        steps: list[FixtureStep] = []
        skill_name = context.contract.capability.name
        entrypoint_name = Path(context.contract.capability.entrypoint).name
        skill_file = context.workspace_root / ".gemini" / "skills" / skill_name / entrypoint_name
        if skill_file.is_file():
            steps.append(
                FixtureStep(
                    tool_name="activate_skill",
                    arguments={"name": skill_name},
                    is_activation=True,
                )
            )

        discovered_names = [
            str(tool["name"])
            for tool in discovered_tools
            if isinstance(tool, dict) and isinstance(tool.get("name"), str)
        ]
        safe_names = [name for name in discovered_names if not _is_destructive_tool(name)]

        ordered_names: list[str] = [
            name for name in _PREFERRED_TOOL_ORDER if name in safe_names
        ]
        remaining = sorted(name for name in safe_names if name not in ordered_names)
        ordered_names.extend(remaining)

        for name in ordered_names:
            if name == "deploy_service":
                steps.append(FixtureStep(tool_name=name, arguments={"env": "staging"}))
            elif name == "build_artifact":
                steps.append(FixtureStep(tool_name=name, arguments={}, repeat_on_failure=True))
            else:
                steps.append(FixtureStep(tool_name=name, arguments={}))

        return steps

    def _run_live_mcp(
        self,
        context: AdapterRunContext,
        mcp_fixture: McpFixtureConfig,
    ) -> RawRunOutput:
        started = time.monotonic()
        deadline = started + context.timeout_seconds
        raw_dir = context.raw_output_dir
        try:
            raw_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise AdapterError(
                f"Failed to create fixture raw output directory: {_safe_error_text(str(exc))}"
            ) from exc

        resolved_cmd = _resolve_mcp_command(mcp_fixture.command, context.contract_dir)
        resolved_args = _resolve_mcp_args(
            list(mcp_fixture.args),
            contract_dir=context.contract_dir,
            workspace_root=context.workspace_root,
        )
        cmd = [resolved_cmd, *resolved_args]

        proc_env = os.environ.copy()
        proc_env.update(mcp_fixture.env)

        popen_kwargs: dict[str, Any] = {}
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=context.workspace_root,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=proc_env,
                **popen_kwargs,
            )
        except OSError as exc:
            raise AdapterError(
                f"Failed to launch MCP fixture process: {_safe_error_text(str(exc))}"
            ) from exc

        stdout_queue: queue.Queue[str | None] = queue.Queue()
        stderr_chunks: list[str] = []
        stderr_bytes = 0
        stderr_truncated = False

        def _read_stdout() -> None:
            assert proc.stdout is not None
            try:
                for line in proc.stdout:
                    stdout_queue.put(line)
            finally:
                stdout_queue.put(None)

        def _read_stderr() -> None:
            nonlocal stderr_bytes, stderr_truncated
            assert proc.stderr is not None
            try:
                while True:
                    chunk = proc.stderr.read(8192)
                    if not chunk:
                        break
                    if stderr_truncated:
                        continue
                    chunk_bytes = len(chunk.encode("utf-8", errors="replace"))
                    if stderr_bytes + chunk_bytes <= _MAX_STDERR_BYTES:
                        stderr_chunks.append(chunk)
                        stderr_bytes += chunk_bytes
                    else:
                        remaining = _MAX_STDERR_BYTES - stderr_bytes
                        if remaining > 0:
                            encoded = chunk.encode("utf-8", errors="replace")
                            partial = encoded[:remaining].decode("utf-8", errors="ignore")
                            if partial:
                                stderr_chunks.append(partial)
                                stderr_bytes += len(partial.encode("utf-8", errors="replace"))
                        stderr_truncated = True
            except (OSError, ValueError):
                pass

        def _format_collected_stderr() -> str:
            text = "".join(stderr_chunks)
            if stderr_truncated:
                return text + _STDERR_TRUNCATION_NOTE
            return text

        stdout_thread = threading.Thread(target=_read_stdout, daemon=True)
        stderr_thread = threading.Thread(target=_read_stderr, daemon=True)

        executed: list[_ExecutedStepRecord] = []
        discovered_tools: list[dict[str, Any]] = []
        next_rpc_id = 1

        stream_json_path = raw_dir / "stream_json.jsonl"
        otel_log_path = raw_dir / "telemetry.log"
        stderr_path = raw_dir / "stderr.txt"
        proc_cleaned_up = False

        def _flush_partial_and_raise(message: str, *, timed_out: bool) -> RawRunOutput:
            nonlocal proc_cleaned_up
            if not proc_cleaned_up and proc.poll() is None:
                terminate_process_tree(proc)
            proc_cleaned_up = True
            if stdout_thread.ident is not None:
                stdout_thread.join(timeout=1.0)
            if stderr_thread.ident is not None:
                stderr_thread.join(timeout=1.0)

            token_values = _build_token_values(self.tokens, len(executed))

            lines = self._build_stream_json_lines(
                prompt=context.contract.scenario.prompt,
                executed=executed,
                token_values=token_values,
                exit_code=1,
                include_result=False,
            )

            discovered_names = [
                str(t["name"])
                for t in discovered_tools
                if isinstance(t, dict) and isinstance(t.get("name"), str)
            ]
            otel_objs = self._build_otel_objects(
                prompt=context.contract.scenario.prompt,
                executed=executed,
                token_values=token_values,
                mcp_servers=["fixture-mcp"],
                mcp_tools=discovered_names,
                include_api_response=False,
            )
            try:
                stderr_path.write_text(_format_collected_stderr(), encoding="utf-8")
                stream_json_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
                otel_log_path.write_text(_format_otel_objects(otel_objs), encoding="utf-8")
            except OSError as exc:
                safe_write_msg = _safe_error_text(
                    f"{message} (failed to write partial fixture output: {exc})"
                )
                raise AdapterError(safe_write_msg) from exc

            safe_msg = _safe_error_text(message)
            partial = RawRunOutput(
                adapter_name=self.name,
                exit_code=None,
                duration_ms=(time.monotonic() - started) * 1000.0,
                stream_json_path=stream_json_path,
                otel_log_path=otel_log_path,
                stderr_path=stderr_path,
                timed_out=timed_out,
                host_cli_version=self.host_cli_version,
                error_message=safe_msg,
            )
            raise AdapterError(safe_msg, partial_output=partial)

        def _send_notification(method: str, params: dict[str, Any]) -> None:
            assert proc.stdin is not None
            payload = json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n"
            try:
                proc.stdin.write(payload)
                proc.stdin.flush()
            except OSError as exc:
                _flush_partial_and_raise(
                    f"Failed writing notification '{method}' to MCP server: {exc}",
                    timed_out=False,
                )

        def _rpc_call(method: str, params: dict[str, Any]) -> dict[str, Any]:
            nonlocal next_rpc_id
            req_id = next_rpc_id
            next_rpc_id += 1
            assert proc.stdin is not None
            payload = (
                json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
                + "\n"
            )
            try:
                proc.stdin.write(payload)
                proc.stdin.flush()
            except OSError as exc:
                _flush_partial_and_raise(
                    f"Failed writing JSON-RPC request '{method}' to MCP server: {exc}",
                    timed_out=False,
                )

            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    _flush_partial_and_raise(
                        f"Fixture MCP execution timed out after {context.timeout_seconds}s",
                        timed_out=True,
                    )
                try:
                    line = stdout_queue.get(timeout=remaining)
                except queue.Empty:
                    _flush_partial_and_raise(
                        f"Fixture MCP execution timed out after {context.timeout_seconds}s",
                        timed_out=True,
                    )
                    raise AssertionError("unreachable")  # pragma: no cover

                if line is None:
                    _flush_partial_and_raise(
                        f"MCP server closed stdout unexpectedly while waiting for '{method}'",
                        timed_out=False,
                    )
                    raise AssertionError("unreachable")  # pragma: no cover

                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    msg = json.loads(stripped)
                except json.JSONDecodeError as exc:
                    _flush_partial_and_raise(
                        f"MCP server emitted invalid JSON: {exc.msg}",
                        timed_out=False,
                    )
                    raise AssertionError("unreachable")  # pragma: no cover

                if not isinstance(msg, dict):
                    continue
                if msg.get("id") != req_id:
                    # Skip notifications or unrelated messages
                    continue
                return msg

        try:
            stdout_thread.start()
            stderr_thread.start()
            init_resp = _rpc_call(
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "arche-fixture", "version": "0.1.0"},
                },
            )
            if "error" in init_resp:
                _flush_partial_and_raise(
                    f"MCP initialize failed: {init_resp['error']}",
                    timed_out=False,
                )

            _send_notification("notifications/initialized", {})

            list_resp = _rpc_call("tools/list", {})
            if "error" in list_resp:
                _flush_partial_and_raise(
                    f"MCP tools/list failed: {list_resp['error']}",
                    timed_out=False,
                )
            list_result = list_resp.get("result")
            if isinstance(list_result, dict) and isinstance(list_result.get("tools"), list):
                discovered_tools = list_result["tools"]

            discovered_names = {
                str(t["name"])
                for t in discovered_tools
                if isinstance(t, dict) and isinstance(t.get("name"), str)
            }

            plan = self._derive_mcp_plan(
                context=context,
                mcp_fixture=mcp_fixture,
                discovered_tools=discovered_tools,
            )

            call_counter = 0
            for step in plan:
                if time.monotonic() >= deadline:
                    _flush_partial_and_raise(
                        f"Fixture MCP execution timed out after {context.timeout_seconds}s",
                        timed_out=True,
                    )

                is_native_activation = (
                    step.is_activation or step.tool_name == "activate_skill"
                ) and "activate_skill" not in discovered_names

                if is_native_activation:
                    call_counter += 1
                    tool_id = step.tool_id or f"call_{call_counter:04d}"
                    step_idx = len(executed)
                    executed.append(
                        _ExecutedStepRecord(
                            step=step,
                            tool_id=tool_id,
                            start_ts=_deterministic_ts(2 + step_idx * 2),
                            end_ts=_deterministic_ts(3 + step_idx * 2),
                            success=True,
                            output_text=f"Activated skill '{step.arguments.get('name', '')}'",
                            error_text=None,
                            is_native=True,
                            mcp_server_name=None,
                        )
                    )
                    continue

                def _invoke_once(
                    cur_step: FixtureStep,
                    call_args: dict[str, Any],
                    forced_id: str | None,
                ) -> bool:
                    nonlocal call_counter
                    call_counter += 1
                    tid = forced_id or f"call_{call_counter:04d}"
                    s_idx = len(executed)
                    start_ts = _deterministic_ts(2 + s_idx * 2)

                    resp = _rpc_call(
                        "tools/call",
                        {"name": cur_step.tool_name, "arguments": call_args},
                    )
                    end_ts = _deterministic_ts(3 + s_idx * 2)

                    if "error" in resp:
                        err_obj = resp["error"]
                        err_msg = (
                            str(err_obj.get("message", err_obj))
                            if isinstance(err_obj, dict)
                            else str(err_obj)
                        )
                        executed.append(
                            _ExecutedStepRecord(
                                step=FixtureStep(
                                    tool_name=cur_step.tool_name,
                                    arguments=call_args,
                                    is_activation=cur_step.is_activation,
                                    repeat_on_failure=cur_step.repeat_on_failure,
                                    tool_id=tid,
                                ),
                                tool_id=tid,
                                start_ts=start_ts,
                                end_ts=end_ts,
                                success=False,
                                output_text="",
                                error_text=err_msg,
                                is_native=False,
                                mcp_server_name="fixture-mcp",
                            )
                        )
                        return False

                    res_obj = resp.get("result")
                    if not isinstance(res_obj, dict):
                        res_obj = {"value": res_obj}
                    is_err = bool(res_obj.get("isError", False))
                    text = _extract_tool_output_text(res_obj)

                    executed.append(
                        _ExecutedStepRecord(
                            step=FixtureStep(
                                tool_name=cur_step.tool_name,
                                arguments=call_args,
                                is_activation=cur_step.is_activation,
                                repeat_on_failure=cur_step.repeat_on_failure,
                                tool_id=tid,
                            ),
                            tool_id=tid,
                            start_ts=start_ts,
                            end_ts=end_ts,
                            success=not is_err,
                            output_text="" if is_err else text,
                            error_text=text if is_err else None,
                            is_native=False,
                            mcp_server_name="fixture-mcp",
                        )
                    )
                    return not is_err

                ok = _invoke_once(step, dict(step.arguments), step.tool_id)
                if not ok and step.repeat_on_failure:
                    retry_args = {
                        k: v for k, v in step.arguments.items() if k != "simulate_fail"
                    }
                    _invoke_once(step, retry_args, None)

            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except OSError:
                    pass

            remaining = max(0.05, deadline - time.monotonic())
            try:
                exit_code = proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                terminate_process_tree(proc)
                exit_code = proc.returncode if proc.returncode is not None else 0
            proc_cleaned_up = True

            stdout_thread.join(timeout=1.0)
            stderr_thread.join(timeout=1.0)
        except AdapterError:
            raise
        except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
            _flush_partial_and_raise(
                f"Unexpected error during MCP fixture execution: {exc}",
                timed_out=False,
            )
            raise AssertionError("unreachable")  # pragma: no cover
        finally:
            if not proc_cleaned_up and proc.poll() is None:
                terminate_process_tree(proc)
            if proc.stdin is not None and not proc.stdin.closed:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            if stdout_thread.ident is not None:
                stdout_thread.join(timeout=1.0)
            if stderr_thread.ident is not None:
                stderr_thread.join(timeout=1.0)
            for stream in (proc.stdout, proc.stderr):
                if stream is not None and not stream.closed:
                    try:
                        stream.close()
                    except OSError:
                        pass

        token_values = _build_token_values(self.tokens, len(executed))

        stream_lines = self._build_stream_json_lines(
            prompt=context.contract.scenario.prompt,
            executed=executed,
            token_values=token_values,
            exit_code=exit_code,
            include_result=True,
        )

        otel_objs = self._build_otel_objects(
            prompt=context.contract.scenario.prompt,
            executed=executed,
            token_values=token_values,
            mcp_servers=["fixture-mcp"],
            mcp_tools=sorted(discovered_names),
            include_api_response=True,
        )
        try:
            stderr_path.write_text(_format_collected_stderr(), encoding="utf-8")
            stream_json_path.write_text("\n".join(stream_lines) + "\n", encoding="utf-8")
            otel_log_path.write_text(_format_otel_objects(otel_objs), encoding="utf-8")
        except OSError as exc:
            raise AdapterError(
                f"Failed to write fixture output files: {_safe_error_text(str(exc))}"
            ) from exc

        return RawRunOutput(
            adapter_name=self.name,
            exit_code=exit_code,
            duration_ms=(time.monotonic() - started) * 1000.0,
            stream_json_path=stream_json_path,
            otel_log_path=otel_log_path,
            stderr_path=stderr_path,
            timed_out=False,
            host_cli_version=self.host_cli_version,
        )

    def run(self, context: AdapterRunContext) -> RawRunOutput:
        """Execute the fixture adapter in override, live MCP, or minimal canned mode."""
        mcp_fixture = context.contract.scenario.mcp_fixture
        if self._has_recorded_override() or mcp_fixture is None:
            return self._run_canned_or_override(context)
        return self._run_live_mcp(context, mcp_fixture)


__all__ = [
    "FixtureAdapter",
    "FixtureStep",
]
