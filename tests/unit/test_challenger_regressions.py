"""Adversarial regression tests for bugs discovered during Gate 2 challenge."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from arche.adapters.base import AdapterRunContext, terminate_process_tree
from arche.adapters.fixture import FixtureAdapter
from arche.cli import main as cli_main
from arche.contracts.loader import load_contract_bytes
from arche.errors import AdapterError
from arche.reports.junit import render_junit
from arche.reports.models import (
    AssertionResult,
    ContractSummary,
    EvaluationReport,
    SummaryCounts,
)
from arche.trace.models import (
    CategoriesCoverage,
    EvidenceCoverage,
    SourceCoverage,
    SourcesCoverage,
)


def _is_pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        res = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        )
        return str(pid) in res.stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _force_kill_pid(pid: int) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            capture_output=True,
            check=False,
        )
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def _minimal_coverage() -> EvidenceCoverage:
    return EvidenceCoverage(
        sources=SourcesCoverage(
            stream_json=SourceCoverage(file_capture="captured", parsing="complete"),
            otel_telemetry=SourceCoverage(file_capture="missing", parsing="failed"),
            workspace_fs=SourceCoverage(file_capture="captured", parsing="complete"),
        ),
        categories=CategoriesCoverage(
            activation="complete",
            tool_invocation="complete",
            tool_result="complete",
            token_usage="unavailable",
            approval_event="unavailable",
            artifact_event="complete",
        ),
    )


def test_terminate_process_tree_kills_grandchild_processes(tmp_path: Path) -> None:
    """terminate_process_tree must kill descendants before the parent PID disappears."""
    pid_file = tmp_path / "grandchild.pid"
    launcher_code = (
        "import json, subprocess, sys, time; "
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
        f"open({json.dumps(str(pid_file))}, 'w', encoding='utf-8').write(str(child.pid)); "
        "time.sleep(60)"
    )
    popen_kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(
        [sys.executable, "-c", launcher_code],
        **popen_kwargs,
    )
    grandchild_pid: int | None = None
    try:
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if pid_file.exists():
                raw = pid_file.read_text(encoding="utf-8").strip()
                if raw:
                    grandchild_pid = int(raw)
                    break
            time.sleep(0.05)

        assert grandchild_pid is not None, "Grandchild PID was not recorded in time"
        assert _is_pid_alive(grandchild_pid)

        terminate_process_tree(proc)
        time.sleep(0.2)

        assert not _is_pid_alive(grandchild_pid), (
            f"Orphaned grandchild process {grandchild_pid} remained alive after terminate_process_tree"
        )
    finally:
        if grandchild_pid is not None and _is_pid_alive(grandchild_pid):
            _force_kill_pid(grandchild_pid)
        if proc.poll() is None:
            _force_kill_pid(proc.pid)
        proc.wait(timeout=2.0)


def test_fixture_adapter_terminates_mcp_server_on_invalid_fixture_plan(tmp_path: Path) -> None:
    """Live MCP process must be terminated if _derive_mcp_plan raises AdapterError."""
    contract_dir = tmp_path / "cap"
    contract_dir.mkdir()
    (contract_dir / "SKILL.md").write_text("# skill\n", encoding="utf-8")
    pid_file = tmp_path / "mcp_server.pid"

    server_script = contract_dir / "mcp_srv.py"
    server_script.write_text(
        "import json, os, sys, time\n"
        f"open({json.dumps(str(pid_file))}, 'w', encoding='utf-8').write(str(os.getpid()))\n"
        "for line in sys.stdin:\n"
        "    req = json.loads(line)\n"
        "    if 'id' in req:\n"
        "        print(json.dumps({'jsonrpc': '2.0', 'id': req['id'], 'result': {'tools': []}}), flush=True)\n"
        "        if req.get('method') == 'tools/list':\n"
        "            break\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )

    yaml_text = """\
contract_version: "0.1"
capability:
  name: test-cap
  entrypoint: SKILL.md
scenario:
  id: bad-plan-leak
  prompt: "Run"
  timeout_seconds: 5
  mcp_fixture:
    command: python
    args: ["mcp_srv.py"]
    env:
      ARCHE_FIXTURE_PLAN: "[invalid-json"
expectations: {}
"""
    contract, _ = load_contract_bytes(yaml_text.encode("utf-8"))
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()

    ctx = AdapterRunContext(
        workspace_root=ws_dir,
        contract=contract,
        contract_dir=contract_dir,
        raw_output_dir=raw_dir,
        timeout_seconds=5,
    )

    server_pid: int | None = None
    try:
        with pytest.raises(AdapterError):
            FixtureAdapter().run(ctx)

        assert pid_file.exists()
        server_pid = int(pid_file.read_text(encoding="utf-8").strip())
        time.sleep(0.2)
        assert not _is_pid_alive(server_pid), (
            f"MCP server process {server_pid} leaked after invalid ARCHE_FIXTURE_PLAN"
        )
    finally:
        if server_pid is not None and _is_pid_alive(server_pid):
            _force_kill_pid(server_pid)


def test_render_junit_strips_illegal_xml_control_chars_from_all_fields() -> None:
    """JUnit XML output must remain well-formed even with control chars in suite/assertion fields."""
    report = EvaluationReport(
        run_id="run-ctrl",
        timestamp_utc="2026-12-09T12:00:00Z",
        adapter="fixture",
        contract_digest="a" * 64,
        capability_digest="b" * 64,
        contract_summary=ContractSummary(
            capability_name="cap\x01\x07",
            scenario_id="scen\x0b\x0c",
        ),
        overall_status="failed",
        summary_counts=SummaryCounts(failed=1),
        evidence_coverage=_minimal_coverage(),
        assertions=[
            AssertionResult(
                assertion_id="tools.required.tool\x07bad",
                category="tool_selection",
                status="failed",
                evidence_status="absent",
                message="Missing tool\x00\x07",
                expected="tool 'tool\x07bad' invoked\x08",
                actual="absent\x0e",
            )
        ],
    )

    xml_str = render_junit(report)
    root = ET.fromstring(xml_str)
    assert root.attrib["tests"] == "1"
    assert root.attrib["failures"] == "1"


def test_cli_redacts_secrets_from_arche_error_stderr(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI error output must redact secret patterns from ArcheError messages."""
    secret = "AIzaSyD1234567890abcdefghijklmno"
    contract_file = tmp_path / "contract.yaml"
    contract_file.write_text(
        f"""\
contract_version: "0.1"
capability:
  name: sec-cap
  entrypoint: missing_{secret}.md
scenario:
  id: sec-01
  prompt: "Run"
expectations: {{}}
""",
        encoding="utf-8",
    )

    exit_code = cli_main(["run", str(contract_file), "--output-dir", str(tmp_path / "out")])
    captured = capsys.readouterr()

    assert exit_code == 2
    assert secret not in captured.err
    assert "[REDACTED]" in captured.err
