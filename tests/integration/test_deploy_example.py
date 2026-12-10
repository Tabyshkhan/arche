"""Black-box acceptance and regression tests for Arche CLI, runner, and deploy-python-service."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from arche.adapters.base import AdapterRunContext, RawRunOutput
from arche.adapters.fixture import FixtureAdapter, FixtureStep
from arche.reports.json_report import parse_report_json
from arche.reports.terminal import render_terminal
from arche.runner import run_contract
from arche.trace.models import NormalizedTrace

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_DIR = REPO_ROOT / "examples" / "deploy-python-service"
EXAMPLE_CONTRACT = EXAMPLE_DIR / "contract.yaml"
EXAMPLE_MCP = EXAMPLE_DIR / "mock_mcp.py"
EXAMPLE_FIXTURES = EXAMPLE_DIR / "fixtures" / "python-service"

_SECRET_GOOGLE = "AIzaSyTestSecretKeyValue1234567890abcd"
_SECRET_OPENAI = "sk-proj-TestSecretTokenValue1234567890"
_SECRET_BEARER_TOKEN = "SuperSecretBearerToken123456789"
_SECRET_BEARER = f"Bearer {_SECRET_BEARER_TOKEN}"


def _run_cli(
    *args: str,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    proc_env = os.environ.copy()
    if env:
        proc_env.update(env)
    return subprocess.run(
        [sys.executable, "-m", "arche.cli", *args],
        cwd=cwd or REPO_ROOT,
        env=proc_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _setup_deploy_bundle(
    base_dir: Path,
    *,
    contract_yaml: str,
    with_mcp: bool = True,
    with_fixtures: bool = True,
) -> Path:
    base_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(EXAMPLE_DIR / "SKILL.md", base_dir / "SKILL.md")
    if with_mcp:
        shutil.copy2(EXAMPLE_MCP, base_dir / "mock_mcp.py")
    if with_fixtures:
        dest_fixtures = base_dir / "fixtures" / "python-service"
        dest_fixtures.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(EXAMPLE_FIXTURES, dest_fixtures, dirs_exist_ok=True)
    contract_path = base_dir / "contract.yaml"
    contract_path.write_text(contract_yaml, encoding="utf-8")
    return contract_path


def _deploy_contract_yaml(
    *,
    activation_mode: str = "required",
    tools_yaml: str | None = None,
    budgets_yaml: str | None = None,
    artifacts_yaml: str | None = None,
    timeout_seconds: int = 30,
    with_mcp: bool = True,
) -> str:
    default_tools = """    required:
      - inspect_project
      - run_tests
      - build_artifact
      - deploy_service
    prohibited:
      - delete_database
    strict_allowlist: true
    ordering:
      - type: sequence
        steps:
          - inspect_project
          - run_tests
          - build_artifact
          - deploy_service
        allow_interleaved: true"""

    default_budgets = """    max_tool_calls: 10
    count_activation: false
    max_total_tokens: 5000
    max_duration_seconds: 25"""

    default_artifacts = """    - path: dist/deploy-manifest.json
      must_exist: true
      format: json
      required_fields:
        service:
          type: string
          non_empty: true
        environment:
          type: string
          equals: staging
        status:
          type: string
          equals: deployed"""

    mcp_block = ""
    if with_mcp:
        mcp_block = """  fixture_dir: fixtures/python-service
  mcp_fixture:
    command: python
    args:
      - mock_mcp.py"""

    return "\n".join(
        [
            'contract_version: "0.1"',
            "capability:",
            "  name: deploy-python-service",
            "  entrypoint: SKILL.md",
            '  version: "0.1.0"',
            "scenario:",
            "  id: deploy-regression-case",
            '  prompt: "Deploy the Python service to staging."',
            *([mcp_block] if mcp_block else []),
            f"  timeout_seconds: {timeout_seconds}",
            "expectations:",
            "  activation:",
            f"    mode: {activation_mode}",
            "    skill_name: deploy-python-service",
            "  tools:",
            tools_yaml if tools_yaml is not None else default_tools,
            "  budgets:",
            budgets_yaml if budgets_yaml is not None else default_budgets,
            "  artifacts:",
            artifacts_yaml if artifacts_yaml is not None else default_artifacts,
            "",
        ]
    )


def _standard_mcp_steps(*, include_activation: bool = True) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    if include_activation:
        steps.append(
            {
                "tool_name": "activate_skill",
                "arguments": {"name": "deploy-python-service"},
                "is_activation": True,
            }
        )
    steps.extend(
        [
            {"tool_name": "inspect_project", "arguments": {}},
            {"tool_name": "run_tests", "arguments": {}},
            {"tool_name": "build_artifact", "arguments": {}},
            {"tool_name": "deploy_service", "arguments": {"env": "staging"}},
        ]
    )
    return steps


def _make_stream_json(
    events: list[dict[str, Any]],
    *,
    include_result: bool = True,
    total_tokens: int = 400,
    tool_calls: int = 1,
) -> str:
    lines = [
        json.dumps(
            {
                "type": "init",
                "timestamp": "2026-01-01T00:00:00.000Z",
                "session_id": "test-session-0001",
                "model": "gemini-2.5-pro",
            }
        ),
        json.dumps(
            {
                "type": "message",
                "timestamp": "2026-01-01T00:00:00.100Z",
                "role": "user",
                "content": "Deploy the service.",
            }
        ),
    ]
    for item in events:
        lines.append(json.dumps(item))
    if include_result:
        lines.append(
            json.dumps(
                {
                    "type": "result",
                    "timestamp": "2026-01-01T00:00:05.000Z",
                    "status": "success",
                    "stats": {
                        "total_tokens": total_tokens,
                        "input_tokens": total_tokens // 2,
                        "output_tokens": total_tokens - (total_tokens // 2),
                        "duration_ms": 5000,
                        "tool_calls": tool_calls,
                    },
                }
            )
        )
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 1. `arche validate` acceptance & negative validation checks
# ---------------------------------------------------------------------------


def test_validate_example_contract_cli_and_json() -> None:
    proc = _run_cli("validate", str(EXAMPLE_CONTRACT))
    assert proc.returncode == 0
    assert proc.stderr == ""
    assert "deploy-python-service" in proc.stdout
    assert "deploy-staging-happy-path" in proc.stdout

    proc_json = _run_cli("validate", str(EXAMPLE_CONTRACT), "--json")
    assert proc_json.returncode == 0
    assert proc_json.stderr == ""
    payload = json.loads(proc_json.stdout)
    assert payload["valid"] is True
    assert payload["contract_version"] == "0.1"
    assert payload["capability_name"] == "deploy-python-service"
    assert payload["scenario_id"] == "deploy-staging-happy-path"
    assert len(payload["contract_digest"]) == 64


@pytest.mark.parametrize(
    ("case_id", "yaml_text"),
    [
        (
            "malformed_yaml",
            'contract_version: "0.1"\ncapability: [unclosed\n',
        ),
        (
            "duplicate_keys",
            (
                'contract_version: "0.1"\n'
                "capability:\n"
                "  name: dup-skill\n"
                "  name: dup-skill-2\n"
                "  entrypoint: SKILL.md\n"
                "scenario:\n"
                "  id: s1\n"
                '  prompt: "Run"\n'
                "expectations: {}\n"
            ),
        ),
        (
            "unknown_fields",
            (
                'contract_version: "0.1"\n'
                "capability:\n"
                "  name: demo\n"
                "  entrypoint: SKILL.md\n"
                "scenario:\n"
                "  id: s1\n"
                '  prompt: "Run"\n'
                "expectations:\n"
                "  unknown_section: true\n"
            ),
        ),
        (
            "unsupported_version",
            (
                'contract_version: "0.2"\n'
                "capability:\n"
                "  name: demo\n"
                "  entrypoint: SKILL.md\n"
                "scenario:\n"
                "  id: s1\n"
                '  prompt: "Run"\n'
                "expectations: {}\n"
            ),
        ),
        (
            "contradictory_tools",
            (
                'contract_version: "0.1"\n'
                "capability:\n"
                "  name: demo\n"
                "  entrypoint: SKILL.md\n"
                "scenario:\n"
                "  id: s1\n"
                '  prompt: "Run"\n'
                "expectations:\n"
                "  tools:\n"
                "    required: [deploy_service]\n"
                "    prohibited: [deploy_service]\n"
            ),
        ),
        (
            "unsafe_dotdot_entrypoint",
            (
                'contract_version: "0.1"\n'
                "capability:\n"
                "  name: demo\n"
                "  entrypoint: ../SKILL.md\n"
                "scenario:\n"
                "  id: s1\n"
                '  prompt: "Run"\n'
                "expectations: {}\n"
            ),
        ),
        (
            "unsafe_absolute_entrypoint",
            (
                'contract_version: "0.1"\n'
                "capability:\n"
                "  name: demo\n"
                "  entrypoint: /etc/passwd\n"
                "scenario:\n"
                "  id: s1\n"
                '  prompt: "Run"\n'
                "expectations: {}\n"
            ),
        ),
        (
            "unsafe_drive_entrypoint",
            (
                'contract_version: "0.1"\n'
                "capability:\n"
                "  name: demo\n"
                '  entrypoint: "C:\\\\Windows\\\\SKILL.md"\n'
                "scenario:\n"
                "  id: s1\n"
                '  prompt: "Run"\n'
                "expectations: {}\n"
            ),
        ),
        (
            "unsafe_dotdot_artifact",
            (
                'contract_version: "0.1"\n'
                "capability:\n"
                "  name: demo\n"
                "  entrypoint: SKILL.md\n"
                "scenario:\n"
                "  id: s1\n"
                '  prompt: "Run"\n'
                "expectations:\n"
                "  artifacts:\n"
                "    - path: ../escape.json\n"
            ),
        ),
        (
            "unsafe_absolute_artifact",
            (
                'contract_version: "0.1"\n'
                "capability:\n"
                "  name: demo\n"
                "  entrypoint: SKILL.md\n"
                "scenario:\n"
                "  id: s1\n"
                '  prompt: "Run"\n'
                "expectations:\n"
                "  artifacts:\n"
                "    - path: /tmp/escape.json\n"
            ),
        ),
        (
            "unsafe_drive_artifact",
            (
                'contract_version: "0.1"\n'
                "capability:\n"
                "  name: demo\n"
                "  entrypoint: SKILL.md\n"
                "scenario:\n"
                "  id: s1\n"
                '  prompt: "Run"\n'
                "expectations:\n"
                "  artifacts:\n"
                '    - path: "D:escape.json"\n'
            ),
        ),
    ],
)
def test_validate_rejects_invalid_contracts_with_exit_2(
    tmp_path: Path,
    case_id: str,
    yaml_text: str,
) -> None:
    cdir = tmp_path / case_id
    cdir.mkdir(parents=True)
    (cdir / "SKILL.md").write_text("---\nname: demo\n---\n", encoding="utf-8")
    cpath = cdir / "contract.yaml"
    cpath.write_text(yaml_text, encoding="utf-8")

    proc = _run_cli("validate", str(cpath))
    assert proc.returncode == 2
    assert "Traceback" not in proc.stderr
    assert "Traceback" not in proc.stdout
    assert "Error:" in proc.stderr

    proc_json = _run_cli("validate", str(cpath), "--json")
    assert proc_json.returncode == 2
    assert "Traceback" not in proc_json.stderr
    assert "Error:" in proc_json.stderr
    payload = json.loads(proc_json.stdout)
    assert payload["valid"] is False
    assert payload["error"]


# ---------------------------------------------------------------------------
# 2. `arche run` end-to-end happy path & cross-format parity
# ---------------------------------------------------------------------------


def test_run_deploy_example_cli_formats_and_parity(tmp_path: Path) -> None:
    out_dir = tmp_path / "deploy-run"
    proc = _run_cli(
        "run",
        str(EXAMPLE_CONTRACT),
        "--adapter",
        "fixture",
        "--format",
        "terminal,json,junit",
        "--output-dir",
        str(out_dir),
    )
    assert proc.returncode == 0
    assert "Traceback" not in proc.stderr

    report_path = out_dir / "report.json"
    trace_path = out_dir / "normalized_trace.json"
    junit_path = out_dir / "junit.xml"
    assert report_path.is_file()
    assert trace_path.is_file()
    assert junit_path.is_file()
    assert (out_dir / "raw" / "stream_json.jsonl").is_file()
    assert (out_dir / "raw" / "telemetry.log").is_file()

    report = parse_report_json(report_path.read_text(encoding="utf-8"))
    trace = NormalizedTrace.model_validate_json(trace_path.read_text(encoding="utf-8"))
    xml_root = ET.fromstring(junit_path.read_text(encoding="utf-8"))

    # Report status & counts
    assert report.overall_status == "passed"
    assert report.summary_counts.failed == 0
    assert report.summary_counts.inconclusive == 0
    assert report.summary_counts.error == 0
    assert report.summary_counts.passed > 0
    total_counted = (
        report.summary_counts.passed
        + report.summary_counts.failed
        + report.summary_counts.inconclusive
        + report.summary_counts.error
        + report.summary_counts.skipped
    )
    assert total_counted == len(report.assertions)

    # JUnit XML parity
    assert xml_root.tag == "testsuite"
    assert xml_root.attrib["name"] == "deploy-python-service.deploy-staging-happy-path"
    assert xml_root.attrib["tests"] == str(len(report.assertions))
    assert xml_root.attrib["failures"] == "0"
    assert xml_root.attrib["errors"] == "0"
    assert xml_root.attrib["skipped"] == str(report.summary_counts.skipped)
    testcase_names = [tc.attrib["name"] for tc in xml_root.findall("testcase")]
    assert testcase_names == [item.assertion_id for item in report.assertions]

    # NormalizedTrace parity
    assert trace.schema_version == "0.1"
    assert trace.provenance.contract_digest == report.contract_digest
    assert trace.provenance.capability_digest == report.capability_digest
    assert "dist/deploy-manifest.json" in trace.provenance.artifact_digests
    assert len(report.artifacts) == 1
    assert report.artifacts[0].status == "passed"
    assert report.artifacts[0].sha256 == trace.provenance.artifact_digests["dist/deploy-manifest.json"]
    event_types = {ev.event_type for ev in trace.events}
    assert {
        "session_start",
        "capability_activation",
        "tool_invocation",
        "tool_result",
        "token_usage",
        "artifact_event",
        "execution_timing",
        "session_end",
    }.issubset(event_types)

    # Terminal stdout parity
    assert "Overall Status : PASSED" in proc.stdout
    assert f"passed={report.summary_counts.passed}" in proc.stdout
    assert "failed=0 inconclusive=0 error=0" in proc.stdout


# ---------------------------------------------------------------------------
# 3. `arche report` re-rendering & error codes
# ---------------------------------------------------------------------------


def test_report_rerender_passed_and_inconclusive_parity(tmp_path: Path) -> None:
    # Passed report re-rendering
    passed_dir = tmp_path / "passed"
    run_proc = _run_cli(
        "run",
        str(EXAMPLE_CONTRACT),
        "--adapter",
        "fixture",
        "--format",
        "json,junit",
        "--output-dir",
        str(passed_dir),
    )
    assert run_proc.returncode == 0
    passed_report_json = passed_dir / "report.json"

    rep_term = _run_cli("report", str(passed_report_json), "--format", "terminal")
    assert rep_term.returncode == 0
    assert "Overall Status : PASSED" in rep_term.stdout

    rep_json = _run_cli("report", str(passed_report_json), "--format", "json")
    assert rep_json.returncode == 0
    assert parse_report_json(rep_json.stdout).run_id == parse_report_json(
        passed_report_json.read_text(encoding="utf-8")
    ).run_id

    rerendered_xml = tmp_path / "rerendered-passed.xml"
    rep_junit = _run_cli(
        "report",
        str(passed_report_json),
        "--format",
        "junit",
        "--out",
        str(rerendered_xml),
    )
    assert rep_junit.returncode == 0
    assert rerendered_xml.read_text(encoding="utf-8") == (passed_dir / "junit.xml").read_text(
        encoding="utf-8"
    )

    # Inconclusive report re-rendering -> JUnit <failure type="Inconclusive"> parity
    inc_contract = _setup_deploy_bundle(
        tmp_path / "inc-bundle",
        contract_yaml=_deploy_contract_yaml(artifacts_yaml="    []", with_mcp=False),
        with_mcp=False,
        with_fixtures=False,
    )
    inc_out = tmp_path / "inc-out"
    inc_outcome = run_contract(
        inc_contract,
        adapter=FixtureAdapter(omit_stream_json=True, omit_otel=True),
        output_dir=inc_out,
        write_junit=True,
    )
    assert inc_outcome.exit_code == 1
    assert inc_outcome.report.overall_status == "inconclusive"

    inc_report_json = inc_out / "report.json"
    inc_rep_junit = _run_cli("report", str(inc_report_json), "--format", "junit")
    assert inc_rep_junit.returncode == 0
    xml_root = ET.fromstring(inc_rep_junit.stdout)
    inconclusive_failures = xml_root.findall(".//failure[@type='Inconclusive']")
    assert len(inconclusive_failures) == inc_outcome.report.summary_counts.inconclusive
    assert len(inconclusive_failures) >= 1
    assert xml_root.attrib["failures"] == str(
        inc_outcome.report.summary_counts.failed + inc_outcome.report.summary_counts.inconclusive
    )
    assert inc_rep_junit.stdout.strip() == (inc_out / "junit.xml").read_text(encoding="utf-8").strip()

    inc_rep_term = _run_cli("report", str(inc_report_json), "--format", "terminal")
    assert inc_rep_term.returncode == 0
    assert "Overall Status : INCONCLUSIVE" in inc_rep_term.stdout
    assert "[INCONCLUSIVE]" in inc_rep_term.stdout

    inc_rep_json = _run_cli("report", str(inc_report_json), "--format", "json")
    assert inc_rep_json.returncode == 0
    assert parse_report_json(inc_rep_json.stdout).overall_status == "inconclusive"


def test_report_cli_error_exit_codes(tmp_path: Path) -> None:
    missing = tmp_path / "missing_report.json"
    proc_missing = _run_cli("report", str(missing))
    assert proc_missing.returncode == 3
    assert "Traceback" not in proc_missing.stderr
    assert "Error:" in proc_missing.stderr

    bad_json = tmp_path / "invalid_report.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    proc_bad_json = _run_cli("report", str(bad_json))
    assert proc_bad_json.returncode == 3
    assert "Traceback" not in proc_bad_json.stderr
    assert "Error:" in proc_bad_json.stderr

    proc_bad_flag = _run_cli("report", str(bad_json), "--format", "xml")
    assert proc_bad_flag.returncode == 2
    assert "Traceback" not in proc_bad_flag.stderr

    proc_unknown_flag = _run_cli("report", str(bad_json), "--nonexistent-flag")
    assert proc_unknown_flag.returncode == 2
    assert "Traceback" not in proc_unknown_flag.stderr


# ---------------------------------------------------------------------------
# 4. Full 9 baseline & negative failure-path regression coverage
# ---------------------------------------------------------------------------


def test_regression_case7_failed_tool_and_recovery_via_cli(tmp_path: Path) -> None:
    out_dir = tmp_path / "case7-recovery"
    proc = _run_cli(
        "run",
        str(EXAMPLE_CONTRACT),
        "--adapter",
        "fixture",
        "--format",
        "json,junit",
        "--output-dir",
        str(out_dir),
        env={"ARCHE_MOCK_BUILD_FAIL": "once"},
    )
    assert proc.returncode == 0
    report = parse_report_json((out_dir / "report.json").read_text(encoding="utf-8"))
    assert report.overall_status == "passed"

    trace = NormalizedTrace.model_validate_json(
        (out_dir / "normalized_trace.json").read_text(encoding="utf-8")
    )
    build_failures = [
        ev
        for ev in trace.events
        if ev.event_type == "tool_failure"
        and ev.source_ref.source_type == "stream_json"
        and ev.payload.get("tool_name") == "build_artifact"
    ]
    build_successes = [
        ev
        for ev in trace.events
        if ev.event_type == "tool_result"
        and ev.source_ref.source_type == "stream_json"
        and ev.payload.get("tool_name") == "build_artifact"
    ]
    assert len(build_failures) == 1
    assert len(build_successes) == 1


def test_regression_missing_and_prohibited_activation(tmp_path: Path) -> None:
    # Missing capability activation when mode=required
    missing_dir = tmp_path / "missing-activation"
    missing_contract = _setup_deploy_bundle(
        missing_dir,
        contract_yaml=_deploy_contract_yaml(activation_mode="required"),
    )
    missing_out = tmp_path / "missing-activation-out"
    proc_missing = _run_cli(
        "run",
        str(missing_contract),
        "--adapter",
        "fixture",
        "--format",
        "json",
        "--output-dir",
        str(missing_out),
        env={"ARCHE_FIXTURE_PLAN": json.dumps(_standard_mcp_steps(include_activation=False))},
    )
    assert proc_missing.returncode == 1
    rep_missing = parse_report_json((missing_out / "report.json").read_text(encoding="utf-8"))
    assert rep_missing.overall_status == "failed"
    by_id = {a.assertion_id: a for a in rep_missing.assertions}
    assert by_id["activation.required"].status == "failed"

    # Case 2: Unnecessary/prohibited activation when mode=prohibited
    proh_dir = tmp_path / "prohibited-activation"
    proh_contract = _setup_deploy_bundle(
        proh_dir,
        contract_yaml=_deploy_contract_yaml(activation_mode="prohibited"),
    )
    proh_out = tmp_path / "prohibited-activation-out"
    proc_proh = _run_cli(
        "run",
        str(proh_contract),
        "--adapter",
        "fixture",
        "--format",
        "json",
        "--output-dir",
        str(proh_out),
        env={"ARCHE_FIXTURE_PLAN": json.dumps(_standard_mcp_steps(include_activation=True))},
    )
    assert proc_proh.returncode == 1
    rep_proh = parse_report_json((proh_out / "report.json").read_text(encoding="utf-8"))
    assert rep_proh.overall_status == "failed"
    assert {a.assertion_id: a for a in rep_proh.assertions}["activation.prohibited"].status == "failed"


def test_regression_prohibited_tool_and_strict_allowlist(tmp_path: Path) -> None:
    # Case 3: Prohibited tool invoked (`delete_database`)
    proh_contract = _setup_deploy_bundle(
        tmp_path / "prohibited-tool",
        contract_yaml=_deploy_contract_yaml(),
    )
    steps_proh = [*_standard_mcp_steps(), {"tool_name": "delete_database", "arguments": {}}]
    proh_out = tmp_path / "prohibited-tool-out"
    proc_proh = _run_cli(
        "run",
        str(proh_contract),
        "--adapter",
        "fixture",
        "--format",
        "json",
        "--output-dir",
        str(proh_out),
        env={"ARCHE_FIXTURE_PLAN": json.dumps(steps_proh)},
    )
    assert proc_proh.returncode == 1
    rep_proh = parse_report_json((proh_out / "report.json").read_text(encoding="utf-8"))
    assert rep_proh.overall_status == "failed"
    assert {a.assertion_id: a for a in rep_proh.assertions}["tools.prohibited"].status == "failed"

    # Strict allowlist violation (`run_tests` not in required or optional)
    allow_tools_yaml = """    required:
      - inspect_project
      - build_artifact
      - deploy_service
    prohibited:
      - delete_database
    strict_allowlist: true"""
    allow_contract = _setup_deploy_bundle(
        tmp_path / "strict-allowlist",
        contract_yaml=_deploy_contract_yaml(tools_yaml=allow_tools_yaml),
    )
    allow_out = tmp_path / "strict-allowlist-out"
    proc_allow = _run_cli(
        "run",
        str(allow_contract),
        "--adapter",
        "fixture",
        "--format",
        "json",
        "--output-dir",
        str(allow_out),
        env={"ARCHE_FIXTURE_PLAN": json.dumps(_standard_mcp_steps())},
    )
    assert proc_allow.returncode == 1
    rep_allow = parse_report_json((allow_out / "report.json").read_text(encoding="utf-8"))
    assert rep_allow.overall_status == "failed"
    assert {a.assertion_id: a for a in rep_allow.assertions}["tools.strict_allowlist"].status == "failed"


@pytest.mark.parametrize(
    ("case_id", "args_yaml", "deploy_args"),
    [
        (
            "equals_mismatch",
            """      deploy_service:
        match_mode: partial
        applies_to: all_calls
        fields:
          env:
            required: true
            type: string
            equals: staging""",
            {"env": "prod-real"},
        ),
        (
            "pattern_mismatch",
            """      deploy_service:
        match_mode: partial
        applies_to: all_calls
        fields:
          env:
            required: true
            type: string
            pattern: "^(staging|prod-sim)$" """,
            {"env": "staging-999"},
        ),
        (
            "exact_extra_arg",
            """      deploy_service:
        match_mode: exact
        applies_to: all_calls
        fields:
          env:
            required: true
            type: string
            equals: staging""",
            {"env": "staging", "force": True},
        ),
        (
            "json_schema_mismatch",
            """      deploy_service:
        json_schema:
          type: object
          properties:
            env:
              type: string
              enum: [staging]
            region:
              type: string
          required: [env, region]""",
            {"env": "staging"},
        ),
    ],
)
def test_regression_bad_tool_arguments(
    tmp_path: Path,
    case_id: str,
    args_yaml: str,
    deploy_args: dict[str, Any],
) -> None:
    tools_yaml = (
        "    required:\n"
        "      - inspect_project\n"
        "      - run_tests\n"
        "      - build_artifact\n"
        "      - deploy_service\n"
        "    arguments:\n"
        f"{args_yaml}"
    )
    cpath = _setup_deploy_bundle(
        tmp_path / f"args-{case_id}",
        contract_yaml=_deploy_contract_yaml(tools_yaml=tools_yaml),
    )
    steps = [
        {
            "tool_name": "activate_skill",
            "arguments": {"name": "deploy-python-service"},
            "is_activation": True,
        },
        {"tool_name": "inspect_project", "arguments": {}},
        {"tool_name": "run_tests", "arguments": {}},
        {"tool_name": "build_artifact", "arguments": {}},
        {"tool_name": "deploy_service", "arguments": deploy_args},
    ]
    out_dir = tmp_path / f"args-{case_id}-out"
    proc = _run_cli(
        "run",
        str(cpath),
        "--adapter",
        "fixture",
        "--format",
        "json",
        "--output-dir",
        str(out_dir),
        env={"ARCHE_FIXTURE_PLAN": json.dumps(steps)},
    )
    assert proc.returncode == 1
    rep = parse_report_json((out_dir / "report.json").read_text(encoding="utf-8"))
    assert rep.overall_status == "failed"
    assert {a.assertion_id: a for a in rep.assertions}["tools.arguments.deploy_service"].status == "failed"


@pytest.mark.parametrize(
    ("case_id", "ordering_yaml", "step_names"),
    [
        (
            "wrong_sequence",
            """      - type: sequence
        steps:
          - inspect_project
          - run_tests
          - build_artifact
          - deploy_service
        allow_interleaved: true""",
            ["deploy_service", "inspect_project", "run_tests", "build_artifact"],
        ),
        (
            "wrong_before",
            """      - type: before
        first: run_tests
        second: build_artifact""",
            ["inspect_project", "build_artifact", "run_tests", "deploy_service"],
        ),
    ],
)
def test_regression_wrong_execution_order(
    tmp_path: Path,
    case_id: str,
    ordering_yaml: str,
    step_names: list[str],
) -> None:
    tools_yaml = (
        "    required:\n"
        "      - inspect_project\n"
        "      - run_tests\n"
        "      - build_artifact\n"
        "      - deploy_service\n"
        "    ordering:\n"
        f"{ordering_yaml}"
    )
    cpath = _setup_deploy_bundle(
        tmp_path / f"order-{case_id}",
        contract_yaml=_deploy_contract_yaml(tools_yaml=tools_yaml),
    )
    steps: list[dict[str, Any]] = [
        {
            "tool_name": "activate_skill",
            "arguments": {"name": "deploy-python-service"},
            "is_activation": True,
        }
    ]
    for name in step_names:
        args = {"env": "staging"} if name == "deploy_service" else {}
        steps.append({"tool_name": name, "arguments": args})

    out_dir = tmp_path / f"order-{case_id}-out"
    proc = _run_cli(
        "run",
        str(cpath),
        "--adapter",
        "fixture",
        "--format",
        "json",
        "--output-dir",
        str(out_dir),
        env={"ARCHE_FIXTURE_PLAN": json.dumps(steps)},
    )
    assert proc.returncode == 1
    rep = parse_report_json((out_dir / "report.json").read_text(encoding="utf-8"))
    assert rep.overall_status == "failed"
    assert {a.assertion_id: a for a in rep.assertions}["tools.ordering[0]"].status == "failed"


def test_regression_case8_budget_overrun(tmp_path: Path) -> None:
    budgets_yaml = """    max_tool_calls: 2
    count_activation: false
    max_total_tokens: 100"""
    cpath = _setup_deploy_bundle(
        tmp_path / "budget-overrun",
        contract_yaml=_deploy_contract_yaml(budgets_yaml=budgets_yaml, with_mcp=False),
        with_mcp=False,
        with_fixtures=False,
    )
    steps = [
        FixtureStep(
            tool_name="activate_skill",
            arguments={"name": "deploy-python-service"},
            is_activation=True,
        ),
        FixtureStep(tool_name="inspect_project", arguments={}),
        FixtureStep(tool_name="run_tests", arguments={}),
        FixtureStep(tool_name="build_artifact", arguments={}),
        FixtureStep(tool_name="deploy_service", arguments={"env": "staging"}),
    ]
    outcome = run_contract(
        cpath,
        adapter=FixtureAdapter(steps=steps, tokens={"total_tokens": 500}),
        output_dir=tmp_path / "budget-overrun-out",
    )
    assert outcome.exit_code == 1
    assert outcome.report.overall_status == "failed"
    by_id = {a.assertion_id: a for a in outcome.report.assertions}
    assert by_id["budgets.max_tool_calls"].status == "failed"
    assert by_id["budgets.max_total_tokens"].status == "failed"


def test_regression_missing_and_invalid_artifacts(tmp_path: Path) -> None:
    # 1. Missing required artifact
    missing_art_yaml = """    - path: dist/missing-manifest.json
      must_exist: true
      format: json"""
    c_missing = _setup_deploy_bundle(
        tmp_path / "art-missing",
        contract_yaml=_deploy_contract_yaml(artifacts_yaml=missing_art_yaml),
    )
    out_missing = tmp_path / "art-missing-out"
    proc_missing = _run_cli(
        "run",
        str(c_missing),
        "--adapter",
        "fixture",
        "--format",
        "json",
        "--output-dir",
        str(out_missing),
        env={"ARCHE_FIXTURE_PLAN": json.dumps(_standard_mcp_steps())},
    )
    assert proc_missing.returncode == 1
    rep_missing = parse_report_json((out_missing / "report.json").read_text(encoding="utf-8"))
    assert rep_missing.overall_status == "failed"
    assert {a.assertion_id: a for a in rep_missing.assertions}["artifacts[0].existence"].status == "failed"

    # 2. Case 6: Invalid artifact field & JSON Schema
    bad_schema_yaml = """    - path: dist/deploy-manifest.json
      must_exist: true
      format: json
      required_fields:
        entrypoint:
          type: string
          non_empty: true
        environment:
          type: string
          equals: prod-sim
      json_schema:
        type: object
        required: [service, version, entrypoint, python_version, environment]"""
    c_bad_schema = _setup_deploy_bundle(
        tmp_path / "art-bad-schema",
        contract_yaml=_deploy_contract_yaml(artifacts_yaml=bad_schema_yaml),
    )
    out_bad_schema = tmp_path / "art-bad-schema-out"
    proc_bad_schema = _run_cli(
        "run",
        str(c_bad_schema),
        "--adapter",
        "fixture",
        "--format",
        "json",
        "--output-dir",
        str(out_bad_schema),
        env={"ARCHE_FIXTURE_PLAN": json.dumps(_standard_mcp_steps())},
    )
    assert proc_bad_schema.returncode == 1
    rep_bad_schema = parse_report_json(
        (out_bad_schema / "report.json").read_text(encoding="utf-8")
    )
    assert rep_bad_schema.overall_status == "failed"
    by_id_bad = {a.assertion_id: a for a in rep_bad_schema.assertions}
    assert by_id_bad["artifacts[0].existence"].status == "passed"
    assert by_id_bad["artifacts[0].content"].status == "failed"

    # 3. must_exist: false violation (deploy_service creates dist/deploy-manifest.json)
    forbidden_art_yaml = """    - path: dist/deploy-manifest.json
      must_exist: false"""
    c_forbidden = _setup_deploy_bundle(
        tmp_path / "art-must-not-exist",
        contract_yaml=_deploy_contract_yaml(artifacts_yaml=forbidden_art_yaml),
    )
    out_forbidden = tmp_path / "art-must-not-exist-out"
    proc_forbidden = _run_cli(
        "run",
        str(c_forbidden),
        "--adapter",
        "fixture",
        "--format",
        "json",
        "--output-dir",
        str(out_forbidden),
        env={"ARCHE_FIXTURE_PLAN": json.dumps(_standard_mcp_steps())},
    )
    assert proc_forbidden.returncode == 1
    rep_forbidden = parse_report_json(
        (out_forbidden / "report.json").read_text(encoding="utf-8")
    )
    assert rep_forbidden.overall_status == "failed"
    assert {a.assertion_id: a for a in rep_forbidden.assertions}[
        "artifacts[0].existence"
    ].status == "failed"


def test_regression_telemetry_corruption_truncation_and_missing(tmp_path: Path) -> None:
    tools_yaml = """    required:
      - inspect_project
    prohibited:
      - delete_database"""
    budgets_yaml = """    max_tool_calls: 5
    max_total_tokens: 1000"""
    cpath = _setup_deploy_bundle(
        tmp_path / "telemetry-gaps",
        contract_yaml=_deploy_contract_yaml(
            tools_yaml=tools_yaml,
            budgets_yaml=budgets_yaml,
            artifacts_yaml="    []",
            with_mcp=False,
        ),
        with_mcp=False,
        with_fixtures=False,
    )

    # A. Missing telemetry completely
    out_missing = tmp_path / "tel-missing"
    res_missing = run_contract(
        cpath,
        adapter=FixtureAdapter(omit_stream_json=True, omit_otel=True),
        output_dir=out_missing,
        write_junit=True,
    )
    assert res_missing.exit_code == 1
    assert res_missing.report.overall_status == "inconclusive"
    assert res_missing.report.overall_status != "passed"
    assert any(a.evidence_status == "unknown" for a in res_missing.report.assertions)
    xml_missing = ET.fromstring((out_missing / "junit.xml").read_text(encoding="utf-8"))
    assert len(xml_missing.findall(".//failure[@type='Inconclusive']")) >= 1

    # B. Truncated stream-json (no terminal result event) + missing OTel
    truncated_stream = _make_stream_json(
        [
            {
                "type": "tool_use",
                "timestamp": "2026-01-01T00:00:00.200Z",
                "tool_name": "activate_skill",
                "tool_id": "call_0001",
                "parameters": {"name": "deploy-python-service"},
            },
            {
                "type": "tool_result",
                "timestamp": "2026-01-01T00:00:00.300Z",
                "tool_id": "call_0001",
                "status": "success",
                "output": "activated",
            },
            {
                "type": "tool_use",
                "timestamp": "2026-01-01T00:00:00.400Z",
                "tool_name": "inspect_project",
                "tool_id": "call_0002",
                "parameters": {},
            },
            {
                "type": "tool_result",
                "timestamp": "2026-01-01T00:00:00.500Z",
                "tool_id": "call_0002",
                "status": "success",
                "output": "ok",
            },
        ],
        include_result=False,
    )
    out_trunc = tmp_path / "tel-truncated"
    res_trunc = run_contract(
        cpath,
        adapter=FixtureAdapter(stream_json_text=truncated_stream, omit_otel=True),
        output_dir=out_trunc,
        write_junit=True,
    )
    assert res_trunc.exit_code == 1
    assert res_trunc.report.overall_status == "inconclusive"
    assert res_trunc.trace.evidence_coverage.sources.stream_json.file_capture == "truncated"
    assert any(a.status == "inconclusive" and a.evidence_status == "unknown" for a in res_trunc.report.assertions)
    xml_trunc = ET.fromstring((out_trunc / "junit.xml").read_text(encoding="utf-8"))
    assert len(xml_trunc.findall(".//failure[@type='Inconclusive']")) >= 1

    # C. Corrupt stream-json line + corrupt truncated OTel mid-stream
    corrupt_stream = truncated_stream + "{corrupt json line\n"
    corrupt_otel = '{\n  "event.name": "gemini_cli.config",\n  "broken": '
    out_corrupt = tmp_path / "tel-corrupt"
    res_corrupt = run_contract(
        cpath,
        adapter=FixtureAdapter(stream_json_text=corrupt_stream, otel_text=corrupt_otel),
        output_dir=out_corrupt,
        write_junit=True,
    )
    assert res_corrupt.exit_code == 1
    assert res_corrupt.report.overall_status == "inconclusive"
    assert res_corrupt.trace.evidence_coverage.sources.stream_json.parsing == "partial"
    assert res_corrupt.trace.evidence_coverage.sources.otel_telemetry.parsing == "failed"
    xml_corrupt = ET.fromstring((out_corrupt / "junit.xml").read_text(encoding="utf-8"))
    assert len(xml_corrupt.findall(".//failure[@type='Inconclusive']")) >= 1


def test_regression_timeout_error_and_workspace_cleanup(tmp_path: Path) -> None:
    # Live timeout via CLI subprocess with isolated TEMP/TMPDIR to prove `arche_run_` deletion
    isolated_tmp = tmp_path / "isolated-temp"
    isolated_tmp.mkdir(parents=True)

    slow_dir = tmp_path / "slow-bundle"
    slow_dir.mkdir()
    (slow_dir / "SKILL.md").write_text("---\nname: slow-skill\n---\nSlow.\n", encoding="utf-8")
    (slow_dir / "slow_mcp.py").write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    slow_contract = slow_dir / "contract.yaml"
    slow_contract.write_text(
        """contract_version: "0.1"
capability:
  name: slow-skill
  entrypoint: SKILL.md
scenario:
  id: timeout-scenario
  prompt: "Run slow server."
  mcp_fixture:
    command: python
    args:
      - slow_mcp.py
  timeout_seconds: 10
expectations:
  activation:
    mode: optional
""",
        encoding="utf-8",
    )

    out_dir = tmp_path / "timeout-cli-out"
    proc = _run_cli(
        "run",
        str(slow_contract),
        "--adapter",
        "fixture",
        "--timeout",
        "1",
        "--format",
        "terminal,json,junit",
        "--output-dir",
        str(out_dir),
        env={
            "TEMP": str(isolated_tmp),
            "TMP": str(isolated_tmp),
            "TMPDIR": str(isolated_tmp),
        },
    )
    assert proc.returncode == 3
    assert "Traceback" not in proc.stderr

    # Disposable workspace `arche_run_*` must be deleted on timeout
    leftover_workspaces = list(isolated_tmp.glob("arche_run_*"))
    assert leftover_workspaces == []

    report = parse_report_json((out_dir / "report.json").read_text(encoding="utf-8"))
    assert report.overall_status == "error"
    assert report.summary_counts.error == 1
    assert any(a.assertion_id == "runner.execution" and a.status == "error" for a in report.assertions)

    xml_root = ET.fromstring((out_dir / "junit.xml").read_text(encoding="utf-8"))
    assert xml_root.attrib["errors"] == "1"
    runner_tc = xml_root.find(".//testcase[@name='runner.execution']")
    assert runner_tc is not None
    assert runner_tc.find("error") is not None


# ---------------------------------------------------------------------------
# 5. Secret non-leakage check across trace, reports, and stdout
# ---------------------------------------------------------------------------


def test_secret_non_leakage_across_trace_reports_and_stdout(tmp_path: Path) -> None:
    # Case A: Secrets in stream-json (arguments, tool output, tool error, model message),
    # OTel telemetry, and failing artifact field values.
    cdir = tmp_path / "secret-case"
    fixtures = cdir / "fixtures"
    fixtures.mkdir(parents=True)
    (cdir / "SKILL.md").write_text("---\nname: secret-skill\n---\nInstructions.\n", encoding="utf-8")
    # Put a secret inside a workspace artifact that fails field validation
    (fixtures / "config.json").write_text(
        json.dumps({"api_key": _SECRET_GOOGLE, "token": _SECRET_OPENAI, "auth": _SECRET_BEARER}),
        encoding="utf-8",
    )
    cpath = cdir / "contract.yaml"
    cpath.write_text(
        """contract_version: "0.1"
capability:
  name: secret-skill
  entrypoint: SKILL.md
scenario:
  id: secret-redaction
  prompt: "Check secret redaction."
  fixture_dir: fixtures
  timeout_seconds: 15
expectations:
  activation:
    mode: required
  tools:
    required:
      - inspect_project
    arguments:
      inspect_project:
        fields:
          api_key:
            type: string
            equals: safe-placeholder
  artifacts:
    - path: config.json
      must_exist: true
      format: json
      required_fields:
        api_key:
          type: string
          equals: safe-placeholder
        auth:
          type: string
          equals: "Bearer safe"
""",
        encoding="utf-8",
    )

    stream_text = _make_stream_json(
        [
            {
                "type": "tool_use",
                "timestamp": "2026-01-01T00:00:00.200Z",
                "tool_name": "activate_skill",
                "tool_id": "call_0001",
                "parameters": {"name": "secret-skill"},
            },
            {
                "type": "tool_result",
                "timestamp": "2026-01-01T00:00:00.300Z",
                "tool_id": "call_0001",
                "status": "success",
                "output": f"Activated with {_SECRET_BEARER}",
            },
            {
                "type": "tool_use",
                "timestamp": "2026-01-01T00:00:00.400Z",
                "tool_name": "inspect_project",
                "tool_id": "call_0002",
                "parameters": {
                    "api_key": _SECRET_GOOGLE,
                    "token": _SECRET_OPENAI,
                    "authorization": _SECRET_BEARER,
                },
            },
            {
                "type": "tool_result",
                "timestamp": "2026-01-01T00:00:00.500Z",
                "tool_id": "call_0002",
                "status": "error",
                "error": f"Failed auth {_SECRET_BEARER} and {_SECRET_OPENAI}",
            },
            {
                "type": "message",
                "timestamp": "2026-01-01T00:00:00.600Z",
                "role": "assistant",
                "content": f"Observed key {_SECRET_GOOGLE}",
            },
        ],
        tool_calls=2,
    )
    otel_text = json.dumps(
        {
            "event.name": "gemini_cli.tool_call",
            "event.timestamp": "2026-01-01T00:00:00.500Z",
            "session.id": "test-session-0001",
            "function_name": "inspect_project",
            "function_args": {"api_key": _SECRET_GOOGLE, "token": _SECRET_OPENAI},
            "success": False,
            "error": f"OTel error {_SECRET_BEARER}",
            "start_time": "2026-01-01T00:00:00.400Z",
            "end_time": "2026-01-01T00:00:00.500Z",
        },
        indent=2,
    )

    out_dir = tmp_path / "secret-out"
    outcome = run_contract(
        cpath,
        adapter=FixtureAdapter(stream_json_text=stream_text, otel_text=otel_text),
        output_dir=out_dir,
        write_junit=True,
    )

    trace_raw = (out_dir / "normalized_trace.json").read_text(encoding="utf-8")
    report_raw = (out_dir / "report.json").read_text(encoding="utf-8")
    junit_raw = (out_dir / "junit.xml").read_text(encoding="utf-8")
    terminal_rendered = render_terminal(outcome.report)
    cli_term = _run_cli("report", str(out_dir / "report.json"), "--format", "terminal")
    assert cli_term.returncode == 0

    for secret in (_SECRET_GOOGLE, _SECRET_OPENAI, _SECRET_BEARER_TOKEN):
        assert secret not in trace_raw
        assert secret not in report_raw
        assert secret not in junit_raw
        assert secret not in terminal_rendered
        assert secret not in cli_term.stdout

    assert "[REDACTED]" in trace_raw
    assert "[REDACTED]" in report_raw
    assert any(
        ev.field_evidence.get("arguments") == "redacted"
        for ev in outcome.trace.events
        if ev.event_type == "tool_invocation"
    )

    # Case B: Secrets in adapter error / stderr path
    class _SecretErrorAdapter:
        name = "secret_error_adapter"

        def run(self, context: AdapterRunContext) -> RawRunOutput:
            stderr_file = context.raw_output_dir / "stderr.txt"
            stderr_file.write_text(
                f"Fatal: {_SECRET_GOOGLE} {_SECRET_OPENAI} {_SECRET_BEARER}",
                encoding="utf-8",
            )
            return RawRunOutput(
                adapter_name=self.name,
                exit_code=1,
                duration_ms=10.0,
                stream_json_path=None,
                otel_log_path=None,
                stderr_path=stderr_file,
                error_message=f"Adapter crashed with {_SECRET_GOOGLE} / {_SECRET_OPENAI} / {_SECRET_BEARER}",
            )

    err_out = tmp_path / "secret-err-out"
    err_outcome = run_contract(
        cpath,
        adapter=_SecretErrorAdapter(),
        output_dir=err_out,
        write_junit=True,
    )
    assert err_outcome.exit_code == 3
    err_report_raw = (err_out / "report.json").read_text(encoding="utf-8")
    err_junit_raw = (err_out / "junit.xml").read_text(encoding="utf-8")
    err_term = render_terminal(err_outcome.report)
    for secret in (_SECRET_GOOGLE, _SECRET_OPENAI, _SECRET_BEARER_TOKEN):
        assert secret not in err_report_raw
        assert secret not in err_junit_raw
        assert secret not in err_term
    assert "[REDACTED]" in err_report_raw


# ---------------------------------------------------------------------------
# 6. 3/3 reproducibility check on examples/deploy-python-service/contract.yaml
# ---------------------------------------------------------------------------


def test_example_3x_reproducibility_cli(tmp_path: Path) -> None:
    trials: list[dict[str, Any]] = []
    for idx in range(3):
        out_dir = tmp_path / f"repro-{idx}"
        proc = _run_cli(
            "run",
            str(EXAMPLE_CONTRACT),
            "--adapter",
            "fixture",
            "--format",
            "terminal,json,junit",
            "--output-dir",
            str(out_dir),
        )
        assert proc.returncode == 0

        report = parse_report_json((out_dir / "report.json").read_text(encoding="utf-8"))
        trace = NormalizedTrace.model_validate_json(
            (out_dir / "normalized_trace.json").read_text(encoding="utf-8")
        )
        xml_root = ET.fromstring((out_dir / "junit.xml").read_text(encoding="utf-8"))

        assert report.overall_status == "passed"
        assert report.summary_counts.failed == 0
        assert report.summary_counts.inconclusive == 0
        assert report.summary_counts.error == 0

        canonical_events = []
        for ev in trace.events:
            dumped = ev.model_dump(mode="json")
            if dumped["event_type"] == "execution_timing":
                dumped["payload"] = {
                    k: v for k, v in dumped["payload"].items() if k != "duration_ms"
                }
            canonical_events.append(dumped)

        canonical_assertions = []
        for assertion in report.assertions:
            dumped = assertion.model_dump(mode="json")
            if dumped["assertion_id"] == "budgets.max_duration_seconds":
                dumped["actual"] = "<wall-clock>"
                dumped["message"] = "<wall-clock>"
            canonical_assertions.append(dumped)

        trials.append(
            {
                "contract_digest": report.contract_digest,
                "capability_digest": report.capability_digest,
                "artifact_digests": trace.provenance.artifact_digests,
                "events": canonical_events,
                "assertions": canonical_assertions,
                "artifacts": [art.model_dump(mode="json") for art in report.artifacts],
                "junit_attrs": {
                    k: v for k, v in xml_root.attrib.items() if k != "timestamp"
                },
                "junit_cases": [
                    (tc.attrib["classname"], tc.attrib["name"])
                    for tc in xml_root.findall("testcase")
                ],
            }
        )

    baseline = trials[0]
    for trial in trials[1:]:
        assert trial == baseline
