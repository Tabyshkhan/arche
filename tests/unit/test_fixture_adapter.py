"""Unit tests for FixtureAdapter and FixtureStep."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from arche.adapters.base import AdapterRunContext
from arche.adapters.fixture import FixtureAdapter, FixtureStep
from arche.contracts import load_contract_bytes
from arche.errors import AdapterError


def _make_contract(
    *,
    mcp_command: str | None = None,
    mcp_args: list[str] | None = None,
    mcp_env: dict[str, str] | None = None,
    timeout_seconds: int = 10,
) -> Any:
    mcp_block = ""
    if mcp_command is not None:
        args_json = json.dumps(mcp_args or [])
        env_lines = ""
        if mcp_env:
            env_items = "\n".join(f"      {k}: {json.dumps(v)}" for k, v in mcp_env.items())
            env_lines = f"\n    env:\n{env_items}"
        mcp_block = f"""\
  mcp_fixture:
    command: {json.dumps(mcp_command)}
    args: {args_json}{env_lines}"""

    yaml_text = f"""\
contract_version: "0.1"
capability:
  name: deploy-python-service
  entrypoint: SKILL.md
scenario:
  id: fixture-test
  prompt: "Deploy the python service to staging"
  timeout_seconds: {timeout_seconds}
{mcp_block}
expectations:
  activation:
    mode: required
"""
    contract, _ = load_contract_bytes(yaml_text.encode("utf-8"))
    return contract


def _decode_otel_objects(text: str) -> list[dict[str, Any]]:
    decoder = json.JSONDecoder()
    idx = 0
    objs: list[dict[str, Any]] = []
    length = len(text)
    while idx < length:
        while idx < length and text[idx].isspace():
            idx += 1
        if idx >= length:
            break
        obj, end = decoder.raw_decode(text, idx)
        objs.append(obj)
        idx = end
    return objs


def _write_mock_mcp_script(path: Path, *, sleep_on_call: float = 0.0) -> None:
    script = f"""\
import json
import os
import sys
import time
from pathlib import Path

SLEEP_ON_CALL = {sleep_on_call!r}
attempt_file = Path("build_attempts.txt")

for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    req = json.loads(line)
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {{}}

    if method == "notifications/initialized":
        continue
    if method == "initialize":
        resp = {{
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {{
                "protocolVersion": "2024-11-05",
                "capabilities": {{"tools": {{}}}},
                "serverInfo": {{"name": "test-mcp", "version": "0.1.0"}},
            }},
        }}
    elif method == "tools/list":
        resp = {{
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {{
                "tools": [
                    {{"name": "inspect_project", "description": "Inspect", "inputSchema": {{"type": "object"}}}},
                    {{"name": "run_tests", "description": "Tests", "inputSchema": {{"type": "object"}}}},
                    {{"name": "build_artifact", "description": "Build", "inputSchema": {{"type": "object"}}}},
                    {{"name": "deploy_service", "description": "Deploy", "inputSchema": {{"type": "object"}}}},
                    {{"name": "delete_database", "description": "Danger", "inputSchema": {{"type": "object"}}}},
                ]
            }},
        }}
    elif method == "tools/call":
        if SLEEP_ON_CALL > 0:
            time.sleep(SLEEP_ON_CALL)
        name = params.get("name")
        args = params.get("arguments") or {{}}
        if name == "build_artifact":
            count = int(attempt_file.read_text()) if attempt_file.exists() else 0
            count += 1
            attempt_file.write_text(str(count))
            if (args.get("simulate_fail") or os.environ.get("SIMULATE_BUILD_FAIL") == "1") and count == 1:
                resp = {{
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {{
                        "isError": True,
                        "content": [{{"type": "text", "text": "transient build failure"}}],
                    }},
                }}
            else:
                resp = {{
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {{"content": [{{"type": "text", "text": "built ok"}}]}},
                }}
        elif name == "deploy_service":
            Path("dist").mkdir(exist_ok=True)
            Path("dist/deploy-manifest.json").write_text(
                json.dumps({{"env": args.get("env", "staging"), "service": "demo"}}),
                encoding="utf-8",
            )
            resp = {{
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {{"content": [{{"type": "text", "text": "deployed"}}]}},
            }}
        else:
            resp = {{
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {{"content": [{{"type": "text", "text": f"ok:{{name}}"}}]}},
            }}
    else:
        resp = {{
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {{"code": -32601, "message": f"Unknown method: {{method}}"}},
        }}

    sys.stdout.write(json.dumps(resp) + "\\n")
    sys.stdout.flush()
"""
    path.write_text(script, encoding="utf-8")


def test_canned_mode_emits_authentic_stream_json_and_multiline_otel(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    raw_dir = tmp_path / "out" / "raw"
    contract = _make_contract()
    ctx = AdapterRunContext(
        workspace_root=ws,
        contract=contract,
        contract_dir=tmp_path,
        raw_output_dir=raw_dir,
        timeout_seconds=10,
    )

    out = FixtureAdapter().run(ctx)
    assert out.adapter_name == "fixture"
    assert out.exit_code == 0
    assert out.timed_out is False
    assert out.stream_json_path is not None and out.stream_json_path.is_file()
    assert out.otel_log_path is not None and out.otel_log_path.is_file()

    stream_lines = [
        json.loads(line)
        for line in out.stream_json_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    types = [rec["type"] for rec in stream_lines]
    assert types == ["init", "message", "tool_use", "tool_result", "message", "result"]
    assert stream_lines[0]["session_id"] == "fixture-session-0001"
    assert stream_lines[2]["tool_name"] == "activate_skill"
    assert stream_lines[2]["tool_id"] == "call_0001"
    assert stream_lines[3]["tool_id"] == "call_0001"
    assert stream_lines[3]["status"] == "success"
    assert stream_lines[5]["stats"]["total_tokens"] > 0

    otel_raw = out.otel_log_path.read_text(encoding="utf-8")
    # Multi-line 2-space indented JSON objects
    assert "\n  \"event.name\":" in otel_raw
    otel_objs = _decode_otel_objects(otel_raw)
    event_names = [obj["event.name"] for obj in otel_objs]
    assert event_names == [
        "gemini_cli.config",
        "gemini_cli.user_prompt",
        "gemini_cli.api_request",
        "gemini_cli.tool_call",
        "gemini_cli.api_response",
    ]
    assert otel_objs[1]["prompt"] == "[REDACTED_PROMPT]"
    assert "tool_id" not in otel_objs[3]
    assert otel_objs[3]["function_name"] == "activate_skill"


def test_recorded_override_modes_and_timeout_and_tokens(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    contract = _make_contract()

    # Custom verbatim streams, corrupt otel, secret text, non-zero exit
    raw1 = tmp_path / "run1" / "raw"
    adapter1 = FixtureAdapter(
        stream_json_text='{"type": "init", "session_id": "s1"}\n{"bad json\n',
        otel_text='{\n  "event.name": "gemini_cli.config"\n}\n{broken\n',
        stderr_text="secret=AIzaSyD1234567890abcdefghijklmno\n",
        exit_code=42,
    )
    out1 = adapter1.run(
        AdapterRunContext(
            workspace_root=ws,
            contract=contract,
            contract_dir=tmp_path,
            raw_output_dir=raw1,
            timeout_seconds=10,
        )
    )
    assert out1.exit_code == 42
    assert out1.stream_json_path is not None
    assert '{"bad json' in out1.stream_json_path.read_text(encoding="utf-8")
    assert out1.otel_log_path is not None
    assert "{broken" in out1.otel_log_path.read_text(encoding="utf-8")
    assert out1.stderr_path is not None
    assert "AIzaSyD1234567890abcdefghijklmno" in out1.stderr_path.read_text(encoding="utf-8")

    # Omit streams + custom tokens
    raw2 = tmp_path / "run2" / "raw"
    out2 = FixtureAdapter(omit_stream_json=True, omit_otel=True).run(
        AdapterRunContext(
            workspace_root=ws,
            contract=contract,
            contract_dir=tmp_path,
            raw_output_dir=raw2,
            timeout_seconds=10,
        )
    )
    assert out2.stream_json_path is None
    assert out2.otel_log_path is None

    # Token override
    raw3 = tmp_path / "run3" / "raw"
    out3 = FixtureAdapter(tokens={"input_tokens": 100, "output_tokens": 50, "total_tokens": 999}).run(
        AdapterRunContext(
            workspace_root=ws,
            contract=contract,
            contract_dir=tmp_path,
            raw_output_dir=raw3,
            timeout_seconds=10,
        )
    )
    assert out3.stream_json_path is not None
    result_rec = json.loads(out3.stream_json_path.read_text(encoding="utf-8").splitlines()[-1])
    assert result_rec["stats"]["total_tokens"] == 999

    # Simulated timeout preserves partial stream without result record
    raw4 = tmp_path / "run4" / "raw"
    with pytest.raises(AdapterError) as exc_info:
        FixtureAdapter(simulate_timeout=True).run(
            AdapterRunContext(
                workspace_root=ws,
                contract=contract,
                contract_dir=tmp_path,
                raw_output_dir=raw4,
                timeout_seconds=10,
            )
        )
    partial = exc_info.value.partial_output
    assert partial is not None
    assert partial.timed_out is True
    assert partial.exit_code is None
    assert partial.stream_json_path is not None
    partial_types = [
        json.loads(line)["type"]
        for line in partial.stream_json_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert "result" not in partial_types


def test_live_mcp_execution_activation_retry_and_reproducibility(tmp_path: Path) -> None:
    contract_dir = tmp_path / "contract"
    contract_dir.mkdir()
    _write_mock_mcp_script(contract_dir / "mock_mcp.py")

    def _run_once(run_name: str, *, with_skill: bool = True, fail_once: bool = False) -> tuple[str, str]:
        ws = tmp_path / f"ws_{run_name}"
        ws.mkdir()
        if with_skill:
            skill_dir = ws / ".gemini" / "skills" / "deploy-python-service"
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text("# Deploy\n", encoding="utf-8")

        env = {"SIMULATE_BUILD_FAIL": "1"} if fail_once else None
        contract = _make_contract(
            mcp_command="python",
            mcp_args=["mock_mcp.py"],
            mcp_env=env,
        )
        raw_dir = tmp_path / f"raw_{run_name}"
        out = FixtureAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=contract,
                contract_dir=contract_dir,
                raw_output_dir=raw_dir,
                timeout_seconds=15,
            )
        )
        assert out.exit_code == 0
        assert (ws / "dist" / "deploy-manifest.json").is_file()
        assert out.stream_json_path is not None
        assert out.otel_log_path is not None
        return (
            out.stream_json_path.read_text(encoding="utf-8"),
            out.otel_log_path.read_text(encoding="utf-8"),
        )

    # 3/3 deterministic outputs
    s1, o1 = _run_once("r1")
    s2, o2 = _run_once("r2")
    s3, o3 = _run_once("r3")
    assert s1 == s2 == s3
    assert o1 == o2 == o3

    records = [json.loads(line) for line in s1.splitlines() if line.strip()]
    tool_names = [r["tool_name"] for r in records if r["type"] == "tool_use"]
    assert tool_names == [
        "activate_skill",
        "inspect_project",
        "run_tests",
        "build_artifact",
        "deploy_service",
    ]
    assert "delete_database" not in tool_names

    # Retry on transient failure
    s_retry, _ = _run_once("retry", fail_once=True)
    retry_records = [json.loads(line) for line in s_retry.splitlines() if line.strip()]
    build_results = [
        r["status"]
        for r in retry_records
        if r["type"] == "tool_result"
        and any(
            u["type"] == "tool_use"
            and u["tool_id"] == r["tool_id"]
            and u["tool_name"] == "build_artifact"
            for u in retry_records
        )
    ]
    assert build_results == ["error", "success"]

    # Without workspace skill file, activate_skill is omitted
    s_noskill, _ = _run_once("noskill", with_skill=False)
    noskill_tools = [
        json.loads(line)["tool_name"]
        for line in s_noskill.splitlines()
        if line.strip() and json.loads(line)["type"] == "tool_use"
    ]
    assert "activate_skill" not in noskill_tools


def test_live_mcp_arche_fixture_plan_inline_and_file_and_invalid(tmp_path: Path) -> None:
    contract_dir = tmp_path / "contract"
    contract_dir.mkdir()
    _write_mock_mcp_script(contract_dir / "mock_mcp.py")
    ws = tmp_path / "ws"
    ws.mkdir()

    # Inline JSON plan including explicit repeat_on_failure
    plan_json = json.dumps(
        [
            {"tool_name": "inspect_project", "arguments": {}},
            {
                "tool_name": "build_artifact",
                "arguments": {"simulate_fail": True},
                "repeat_on_failure": True,
            },
        ]
    )
    contract = _make_contract(
        mcp_command="python",
        mcp_args=["mock_mcp.py"],
        mcp_env={"ARCHE_FIXTURE_PLAN": plan_json},
    )
    out = FixtureAdapter().run(
        AdapterRunContext(
            workspace_root=ws,
            contract=contract,
            contract_dir=contract_dir,
            raw_output_dir=tmp_path / "raw1",
            timeout_seconds=10,
        )
    )
    assert out.stream_json_path is not None
    tool_uses = [
        json.loads(line)
        for line in out.stream_json_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and json.loads(line)["type"] == "tool_use"
    ]
    assert [t["tool_name"] for t in tool_uses] == [
        "inspect_project",
        "build_artifact",
        "build_artifact",
    ]
    # Retry stripped simulate_fail
    assert tool_uses[2]["parameters"] == {}

    # File-based plan
    plan_file = contract_dir / "plan.json"
    plan_file.write_text(
        json.dumps([{"tool_name": "run_tests", "arguments": {}}]),
        encoding="utf-8",
    )
    contract_file_plan = _make_contract(
        mcp_command="python",
        mcp_args=["mock_mcp.py"],
        mcp_env={"ARCHE_FIXTURE_PLAN": "plan.json"},
    )
    out2 = FixtureAdapter().run(
        AdapterRunContext(
            workspace_root=ws,
            contract=contract_file_plan,
            contract_dir=contract_dir,
            raw_output_dir=tmp_path / "raw2",
            timeout_seconds=10,
        )
    )
    assert out2.stream_json_path is not None
    names2 = [
        json.loads(line)["tool_name"]
        for line in out2.stream_json_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and json.loads(line)["type"] == "tool_use"
    ]
    assert names2 == ["run_tests"]

    # Invalid plan raises AdapterError
    bad_contract = _make_contract(
        mcp_command="python",
        mcp_args=["mock_mcp.py"],
        mcp_env={"ARCHE_FIXTURE_PLAN": "{not valid json"},
    )
    with pytest.raises(AdapterError, match="ARCHE_FIXTURE_PLAN"):
        FixtureAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=bad_contract,
                contract_dir=contract_dir,
                raw_output_dir=tmp_path / "raw3",
                timeout_seconds=10,
            )
        )


def test_live_mcp_path_escape_and_symlink_rejection(tmp_path: Path) -> None:
    contract_dir = tmp_path / "contract"
    contract_dir.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("print('hi')\n", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()

    # Missing relative command
    missing_cmd_contract = _make_contract(mcp_command="bin/missing.py", mcp_args=[])
    with pytest.raises(AdapterError, match="does not exist"):
        FixtureAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=missing_cmd_contract,
                contract_dir=contract_dir,
                raw_output_dir=tmp_path / "raw_missing",
                timeout_seconds=10,
            )
        )

    # Symlink escape in args (created if OS allows, else mocked via lstat/resolve)
    escape_link = contract_dir / "escape_arg.py"
    can_symlink = True
    try:
        os.symlink(outside, escape_link)
    except OSError:
        can_symlink = False

    if can_symlink:
        esc_contract = _make_contract(mcp_command="python", mcp_args=["escape_arg.py"])
        with pytest.raises(AdapterError, match="escapes contract directory"):
            FixtureAdapter().run(
                AdapterRunContext(
                    workspace_root=ws,
                    contract=esc_contract,
                    contract_dir=contract_dir,
                    raw_output_dir=tmp_path / "raw_esc",
                    timeout_seconds=10,
                )
            )


def test_live_mcp_symlink_escape_mocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import stat as stat_mod
    from types import SimpleNamespace

    contract_dir = tmp_path / "contract"
    contract_dir.mkdir()
    (contract_dir / "sub").mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("print('outside')\n", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()

    fake_link = contract_dir / "escaped.py"
    fake_sub_link = contract_dir / "sub" / "escaped.py"
    real_lstat = os.lstat
    real_resolve = Path.resolve

    def fake_lstat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> object:
        if Path(path) in (fake_link, fake_sub_link):
            return SimpleNamespace(st_mode=stat_mod.S_IFLNK | 0o777)
        return real_lstat(path)

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self in (fake_link, fake_sub_link):
            return outside.resolve()
        return real_resolve(self, strict=strict)

    monkeypatch.setattr(os, "lstat", fake_lstat)
    monkeypatch.setattr(Path, "resolve", fake_resolve)

    esc_cmd_contract = _make_contract(mcp_command="sub/escaped.py", mcp_args=[])
    with pytest.raises(AdapterError, match="escapes contract directory"):
        FixtureAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=esc_cmd_contract,
                contract_dir=contract_dir,
                raw_output_dir=tmp_path / "raw_cmd_esc",
                timeout_seconds=10,
            )
        )

    esc_arg_contract = _make_contract(mcp_command="python", mcp_args=["escaped.py"])
    with pytest.raises(AdapterError, match="escapes contract directory"):
        FixtureAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=esc_arg_contract,
                contract_dir=contract_dir,
                raw_output_dir=tmp_path / "raw_arg_esc",
                timeout_seconds=10,
            )
        )


def test_live_mcp_timeout_terminates_process_tree_and_preserves_partial_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contract_dir = tmp_path / "contract"
    contract_dir.mkdir()
    _write_mock_mcp_script(contract_dir / "slow_mcp.py", sleep_on_call=10.0)
    ws = tmp_path / "ws"
    ws.mkdir()

    terminated_pids: list[int] = []
    import arche.adapters.fixture as fixture_mod

    real_terminate = fixture_mod.terminate_process_tree

    def spy_terminate(proc: subprocess.Popen[Any]) -> None:
        terminated_pids.append(proc.pid)
        real_terminate(proc)

    monkeypatch.setattr(fixture_mod, "terminate_process_tree", spy_terminate)

    contract = _make_contract(
        mcp_command=sys.executable if False else "python",
        mcp_args=["slow_mcp.py"],
        timeout_seconds=1,
    )
    with pytest.raises(AdapterError, match="timed out") as exc_info:
        FixtureAdapter(
            steps=[FixtureStep(tool_name="inspect_project", arguments={})]
        ).run(
            AdapterRunContext(
                workspace_root=ws,
                contract=contract,
                contract_dir=contract_dir,
                raw_output_dir=tmp_path / "raw_timeout",
                timeout_seconds=1,
            )
        )

    assert len(terminated_pids) == 1
    partial = exc_info.value.partial_output
    assert partial is not None
    assert partial.timed_out is True
    assert partial.exit_code is None
    assert partial.stream_json_path is not None and partial.stream_json_path.is_file()
    assert partial.otel_log_path is not None and partial.otel_log_path.is_file()
    stream_types = [
        json.loads(line)["type"]
        for line in partial.stream_json_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert "init" in stream_types
    assert "result" not in stream_types


def test_live_mcp_workspace_symlink_escape_and_broken_external_symlink_mocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import stat as stat_mod
    from types import SimpleNamespace

    contract_dir = tmp_path / "contract"
    contract_dir.mkdir()
    _write_mock_mcp_script(contract_dir / "mock_mcp.py")
    outside = tmp_path / "outside.py"
    outside.write_text("print('outside')\n", encoding="utf-8")
    outside_missing = tmp_path / "outside_missing.py"

    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "sub").mkdir()

    # 1. Broken external symlink in workspace_root (.exists() is False, lstat sees symlink!)
    ws_broken_link = ws / "mock_mcp.py"
    # 2. Escaping intermediate directory symlink in workspace_root
    ws_sub_dir_link = ws / "ext_dir"
    real_lstat = os.lstat
    real_resolve = Path.resolve

    def fake_lstat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> object:
        p = Path(path)
        if p in (ws_broken_link, ws_sub_dir_link):
            return SimpleNamespace(st_mode=stat_mod.S_IFLNK | 0o777)
        return real_lstat(path)

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == ws_broken_link:
            return outside_missing.resolve(strict=False)
        if self == ws_sub_dir_link:
            return outside.parent.resolve(strict=False)
        return real_resolve(self, strict=strict)

    monkeypatch.setattr(os, "lstat", fake_lstat)
    monkeypatch.setattr(Path, "resolve", fake_resolve)

    broken_contract = _make_contract(mcp_command="python", mcp_args=["mock_mcp.py"])
    with pytest.raises(AdapterError, match="escapes workspace directory"):
        FixtureAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=broken_contract,
                contract_dir=contract_dir,
                raw_output_dir=tmp_path / "raw_ws_broken",
                timeout_seconds=10,
            )
        )

    intermediate_contract = _make_contract(
        mcp_command="python", mcp_args=["ext_dir/nested.py"]
    )
    with pytest.raises(AdapterError, match="escapes workspace directory"):
        FixtureAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=intermediate_contract,
                contract_dir=contract_dir,
                raw_output_dir=tmp_path / "raw_ws_inter",
                timeout_seconds=10,
            )
        )


def test_live_mcp_bounded_stderr_drains_without_deadlock(tmp_path: Path) -> None:
    contract_dir = tmp_path / "contract"
    contract_dir.mkdir()
    noisy_script = contract_dir / "noisy_mcp.py"
    noisy_script.write_text(
        """\
import json
import sys

# Write > 1.5 MiB to stderr across chunks to exceed pipe buffer and 1 MiB cap.
chunk = ("E" * 4095) + "\\n"
for _ in range(384):
    sys.stderr.write(chunk)
sys.stderr.flush()

for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    req = json.loads(line)
    method = req.get("method")
    req_id = req.get("id")
    if method == "notifications/initialized":
        continue
    if method == "initialize":
        resp = {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "noisy-mcp", "version": "0.1.0"},
            },
        }
    elif method == "tools/list":
        resp = {"jsonrpc": "2.0", "id": req_id, "result": {"tools": []}}
    else:
        resp = {"jsonrpc": "2.0", "id": req_id, "result": {}}
    sys.stdout.write(json.dumps(resp) + "\\n")
    sys.stdout.flush()
""",
        encoding="utf-8",
    )
    ws = tmp_path / "ws"
    ws.mkdir()

    contract = _make_contract(mcp_command="python", mcp_args=["noisy_mcp.py"], timeout_seconds=10)
    out = FixtureAdapter(steps=[]).run(
        AdapterRunContext(
            workspace_root=ws,
            contract=contract,
            contract_dir=contract_dir,
            raw_output_dir=tmp_path / "raw_noisy",
            timeout_seconds=10,
        )
    )
    assert out.exit_code == 0
    assert out.stderr_path is not None and out.stderr_path.is_file()
    stderr_text = out.stderr_path.read_text(encoding="utf-8")
    assert "stderr truncated at 1 MiB limit" in stderr_text
    assert len(stderr_text.encode("utf-8")) <= 1024 * 1024 + 128


def test_fixture_setup_oserror_raises_adapter_error(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    blocking_file = tmp_path / "not_a_dir"
    blocking_file.write_text("file", encoding="utf-8")

    with pytest.raises(AdapterError, match="Failed to create fixture raw output directory"):
        FixtureAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=_make_contract(),
                contract_dir=tmp_path,
                raw_output_dir=blocking_file / "raw",
                timeout_seconds=5,
            )
        )


def test_live_mcp_relative_command_and_jsonrpc_error_paths(tmp_path: Path) -> None:
    contract_dir = tmp_path / "contract"
    scripts_dir = contract_dir / "scripts"
    scripts_dir.mkdir(parents=True)
    ws = tmp_path / "ws"
    ws.mkdir()

    # 1. Relative mcp_fixture.command (scripts/run_mcp.cmd on Windows, scripts/run_mcp.sh on POSIX)
    _write_mock_mcp_script(scripts_dir / "mock_mcp.py")
    if os.name == "nt":
        rel_cmd = "scripts/run_mcp.cmd"
        cmd_file = contract_dir / rel_cmd
        cmd_file.write_text(
            f'@echo off\r\n"{sys.executable}" "{(scripts_dir / "mock_mcp.py").resolve()}" %*\r\n',
            encoding="utf-8",
        )
    else:
        rel_cmd = "scripts/run_mcp.sh"
        cmd_file = contract_dir / rel_cmd
        cmd_file.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{(scripts_dir / "mock_mcp.py").resolve()}" "$@"\n',
            encoding="utf-8",
        )
        cmd_file.chmod(0o755)

    rel_contract = _make_contract(mcp_command=rel_cmd, mcp_args=[])
    rel_out = FixtureAdapter(steps=[FixtureStep(tool_name="inspect_project", arguments={})]).run(
        AdapterRunContext(
            workspace_root=ws,
            contract=rel_contract,
            contract_dir=contract_dir,
            raw_output_dir=tmp_path / "raw_rel",
            timeout_seconds=10,
        )
    )
    assert rel_out.exit_code == 0
    assert rel_out.stream_json_path is not None
    assert "inspect_project" in rel_out.stream_json_path.read_text(encoding="utf-8")

    # 2. Malformed JSON, initialize error, tools/list error, and mid-session crash
    mode_script = contract_dir / "faulty_mcp.py"
    mode_script.write_text(
        """\
import json
import os
import sys

mode = os.environ["FAULT_MODE"]
for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    req = json.loads(line)
    method = req.get("method")
    req_id = req.get("id")
    if method == "notifications/initialized":
        continue
    if mode == "bad_json":
        sys.stdout.write("{not valid json\\n")
        sys.stdout.flush()
        break
    if mode == "init_err" and method == "initialize":
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "error": {"code": -1, "message": "init boom"}}) + "\\n")
        sys.stdout.flush()
        break
    if method == "initialize":
        resp = {"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2024-11-05", "capabilities": {}, "serverInfo": {"name": "faulty", "version": "0.1"}}}
    elif mode == "list_err" and method == "tools/list":
        resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -1, "message": "list boom"}}
        sys.stdout.write(json.dumps(resp) + "\\n")
        sys.stdout.flush()
        break
    elif method == "tools/list":
        resp = {"jsonrpc": "2.0", "id": req_id, "result": {"tools": [{"name": "build_artifact"}]}}
    elif mode == "crash_on_call" and method == "tools/call":
        sys.exit(1)
    elif mode == "call_rpc_err" and method == "tools/call":
        calls = int(os.environ.get("CALL_COUNT_FILE_INIT", "0"))
        del calls
        marker = "rpc_err_once.txt"
        from pathlib import Path
        p = Path(marker)
        if not p.exists():
            p.write_text("1", encoding="utf-8")
            resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": "transient rpc error"}}
        else:
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": "recovered"}]}}
    else:
        resp = {"jsonrpc": "2.0", "id": req_id, "result": {}}
    sys.stdout.write(json.dumps(resp) + "\\n")
    sys.stdout.flush()
""",
        encoding="utf-8",
    )

    for mode, expected_msg in (
        ("bad_json", "invalid JSON"),
        ("init_err", "MCP initialize failed"),
        ("list_err", "MCP tools/list failed"),
        ("crash_on_call", "closed stdout unexpectedly"),
    ):
        fault_contract = _make_contract(
            mcp_command="python",
            mcp_args=["faulty_mcp.py"],
            mcp_env={"FAULT_MODE": mode},
        )
        with pytest.raises(AdapterError, match=expected_msg) as exc_info:
            FixtureAdapter(
                steps=[FixtureStep(tool_name="build_artifact", arguments={})]
            ).run(
                AdapterRunContext(
                    workspace_root=ws,
                    contract=fault_contract,
                    contract_dir=contract_dir,
                    raw_output_dir=tmp_path / f"raw_{mode}",
                    timeout_seconds=10,
                )
            )
        partial = exc_info.value.partial_output
        assert partial is not None
        assert partial.stream_json_path is not None and partial.stream_json_path.is_file()

    # 3. JSON-RPC error on tools/call records tool error and triggers repeat_on_failure retry
    rpc_err_contract = _make_contract(
        mcp_command="python",
        mcp_args=["faulty_mcp.py"],
        mcp_env={"FAULT_MODE": "call_rpc_err"},
    )
    rpc_out = FixtureAdapter(
        steps=[FixtureStep(tool_name="build_artifact", arguments={}, repeat_on_failure=True)]
    ).run(
        AdapterRunContext(
            workspace_root=ws,
            contract=rpc_err_contract,
            contract_dir=contract_dir,
            raw_output_dir=tmp_path / "raw_call_rpc_err",
            timeout_seconds=10,
        )
    )
    assert rpc_out.exit_code == 0
    assert rpc_out.stream_json_path is not None
    records = [
        json.loads(line)
        for line in rpc_out.stream_json_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    tool_results = [r for r in records if r["type"] == "tool_result"]
    assert [r["status"] for r in tool_results] == ["error", "success"]


def test_live_mcp_fixture_plan_path_containment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import stat as stat_mod
    from types import SimpleNamespace

    contract_dir = tmp_path / "contract"
    (contract_dir / "plans").mkdir(parents=True)
    _write_mock_mcp_script(contract_dir / "mock_mcp.py")
    (contract_dir / "plans" / "valid.json").write_text(
        json.dumps([{"tool_name": "inspect_project", "arguments": {}}]),
        encoding="utf-8",
    )

    outside_plan = tmp_path / "outside_plan.json"
    outside_plan.write_text(
        json.dumps([{"tool_name": "delete_database", "arguments": {}}]),
        encoding="utf-8",
    )

    ws = tmp_path / "ws"
    ws.mkdir()

    # Valid contract-relative nested path still works
    valid_contract = _make_contract(
        mcp_command="python",
        mcp_args=["mock_mcp.py"],
        mcp_env={"ARCHE_FIXTURE_PLAN": "plans/valid.json"},
    )
    ok_out = FixtureAdapter().run(
        AdapterRunContext(
            workspace_root=ws,
            contract=valid_contract,
            contract_dir=contract_dir,
            raw_output_dir=tmp_path / "raw_valid_plan",
            timeout_seconds=10,
        )
    )
    assert ok_out.exit_code == 0
    assert ok_out.stream_json_path is not None
    assert "inspect_project" in ok_out.stream_json_path.read_text(encoding="utf-8")

    # Traversal and absolute paths must be rejected before reading outside contract_dir
    for bad_plan in (
        "../outside_plan.json",
        str(outside_plan.resolve()),
        "/etc/passwd",
        "C:\\outside_plan.json",
    ):
        bad_contract = _make_contract(
            mcp_command="python",
            mcp_args=["mock_mcp.py"],
            mcp_env={"ARCHE_FIXTURE_PLAN": bad_plan},
        )
        with pytest.raises(AdapterError, match="ARCHE_FIXTURE_PLAN"):
            FixtureAdapter().run(
                AdapterRunContext(
                    workspace_root=ws,
                    contract=bad_contract,
                    contract_dir=contract_dir,
                    raw_output_dir=tmp_path / "raw_bad_plan",
                    timeout_seconds=10,
                )
            )

    # Escaping symlink inside contract_dir must be rejected (mocked for unprivileged Windows)
    symlink_plan = contract_dir / "escape_plan.json"
    symlink_plan.write_text("[]", encoding="utf-8")
    real_lstat = os.lstat
    real_resolve = Path.resolve

    def fake_lstat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> object:
        if Path(path) == symlink_plan:
            return SimpleNamespace(st_mode=stat_mod.S_IFLNK | 0o777)
        return real_lstat(path)

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == symlink_plan:
            return outside_plan.resolve()
        return real_resolve(self, strict=strict)

    monkeypatch.setattr(os, "lstat", fake_lstat)
    monkeypatch.setattr(Path, "resolve", fake_resolve)

    sym_contract = _make_contract(
        mcp_command="python",
        mcp_args=["mock_mcp.py"],
        mcp_env={"ARCHE_FIXTURE_PLAN": "escape_plan.json"},
    )
    with pytest.raises(AdapterError, match="escapes contract directory"):
        FixtureAdapter().run(
            AdapterRunContext(
                workspace_root=ws,
                contract=sym_contract,
                contract_dir=contract_dir,
                raw_output_dir=tmp_path / "raw_sym_plan",
                timeout_seconds=10,
            )
        )
