"""End-to-end integration tests for arche.runner, arche.cli, and examples/deploy-python-service."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from arche import cli
from arche.adapters.base import AdapterRunContext, RawRunOutput
from arche.adapters.fixture import FixtureAdapter, FixtureStep
from arche.contracts.models import CapabilityConfig
from arche.errors import AdapterError, CliUsageError, ContractError, RunnerError
from arche.reports.json_report import parse_report_json
from arche.reports.terminal import render_terminal
from arche.runner import run_contract

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_DIR = REPO_ROOT / "examples" / "deploy-python-service"
EXAMPLE_CONTRACT = EXAMPLE_DIR / "contract.yaml"


def _write_minimal_contract(
    base_dir: Path,
    *,
    activation_mode: str = "required",
    extra_tools_yaml: str = "",
    extra_artifacts_yaml: str = "",
    fixture_dir_line: str = "",
    mcp_yaml: str = "",
) -> Path:
    skill_path = base_dir / "SKILL.md"
    if not skill_path.exists():
        skill_path.write_text(
            "---\nname: demo-skill\ndescription: Demo skill\n---\nInstructions.\n",
            encoding="utf-8",
        )
    contract_path = base_dir / "contract.yaml"
    lines = [
        'contract_version: "0.1"',
        "capability:",
        "  name: demo-skill",
        "  entrypoint: SKILL.md",
        "scenario:",
        "  id: demo-scenario",
        '  prompt: "Run the demo skill"',
    ]
    if fixture_dir_line:
        lines.append(f"  {fixture_dir_line}")
    if mcp_yaml:
        lines.append(mcp_yaml)
    lines.extend(
        [
            "  timeout_seconds: 15",
            "expectations:",
            "  activation:",
            f"    mode: {activation_mode}",
        ]
    )
    if extra_tools_yaml:
        lines.append(extra_tools_yaml)
    if extra_artifacts_yaml:
        lines.append(extra_artifacts_yaml)
    contract_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return contract_path


def _can_create_symlink(tmp_path: Path) -> bool:
    target = tmp_path / "_symlink_probe.txt"
    target.write_text("ok", encoding="utf-8")
    link = tmp_path / "_symlink_probe_link.txt"
    try:
        os.symlink(target, link)
    except OSError:
        return False
    return True


def test_cli_validate_valid_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(["validate", str(EXAMPLE_CONTRACT)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "deploy-python-service" in captured.out
    assert captured.err == ""

    rc_json = cli.main(["validate", str(EXAMPLE_CONTRACT), "--json"])
    captured_json = capsys.readouterr()
    assert rc_json == 0
    payload = json.loads(captured_json.out)
    assert payload["valid"] is True
    assert payload["capability_name"] == "deploy-python-service"
    assert payload["scenario_id"] == "deploy-staging-happy-path"
    assert len(payload["contract_digest"]) == 64


def test_cli_validate_invalid_and_missing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing = tmp_path / "does_not_exist.yaml"
    rc_missing = cli.main(["validate", str(missing)])
    err_missing = capsys.readouterr()
    assert rc_missing == 2
    assert "Traceback" not in err_missing.err
    assert "Error:" in err_missing.err

    bad_contract = tmp_path / "bad.yaml"
    bad_contract.write_text(
        'contract_version: "0.1"\nunknown_key: true\n',
        encoding="utf-8",
    )
    rc_bad = cli.main(["validate", str(bad_contract), "--json"])
    out_bad = capsys.readouterr()
    assert rc_bad == 2
    assert "Traceback" not in out_bad.err
    parsed = json.loads(out_bad.out)
    assert parsed["valid"] is False
    assert parsed["details"]


def test_cli_run_formats_and_output_persistence(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Default --format terminal
    out_term = tmp_path / "run-terminal"
    rc_term = cli.main(
        ["run", str(EXAMPLE_CONTRACT), "--adapter", "fixture", "--output-dir", str(out_term)]
    )
    cap_term = capsys.readouterr()
    assert rc_term == 0
    assert "Overall Status : PASSED" in cap_term.out
    assert (out_term / "raw" / "stream_json.jsonl").is_file()
    assert (out_term / "raw" / "telemetry.log").is_file()
    assert (out_term / "normalized_trace.json").is_file()
    assert (out_term / "report.json").is_file()
    assert not (out_term / "junit.xml").exists()

    # --format json
    out_json = tmp_path / "run-json"
    rc_json = cli.main(
        [
            "run",
            str(EXAMPLE_CONTRACT),
            "--format",
            "json",
            "--output-dir",
            str(out_json),
        ]
    )
    cap_json = capsys.readouterr()
    assert rc_json == 0
    stdout_report = parse_report_json(cap_json.out)
    disk_report = parse_report_json((out_json / "report.json").read_text(encoding="utf-8"))
    assert stdout_report.run_id == disk_report.run_id
    assert stdout_report.overall_status == "passed"
    assert not (out_json / "junit.xml").exists()

    # --format junit
    out_junit = tmp_path / "run-junit"
    rc_junit = cli.main(
        [
            "run",
            str(EXAMPLE_CONTRACT),
            "--format",
            "junit",
            "--output-dir",
            str(out_junit),
        ]
    )
    cap_junit = capsys.readouterr()
    assert rc_junit == 0
    xml_root = ET.fromstring(cap_junit.out)
    assert xml_root.tag == "testsuite"
    assert xml_root.attrib["failures"] == "0"
    assert xml_root.attrib["errors"] == "0"
    assert (out_junit / "junit.xml").is_file()
    assert (out_junit / "junit.xml").read_text(encoding="utf-8").strip() == cap_junit.out.strip()

    # --format json,junit (never concatenate JSON + XML on stdout)
    out_both = tmp_path / "run-both"
    rc_both = cli.main(
        [
            "run",
            str(EXAMPLE_CONTRACT),
            "--format",
            "json,junit",
            "--output-dir",
            str(out_both),
        ]
    )
    cap_both = capsys.readouterr()
    assert rc_both == 0
    assert (out_both / "report.json").is_file()
    assert (out_both / "junit.xml").is_file()
    assert "report.json" in cap_both.out
    assert "junit.xml" in cap_both.out
    assert "{" not in cap_both.out
    assert "<testsuite" not in cap_both.out

    # --format terminal,json,junit
    out_all = tmp_path / "run-all"
    rc_all = cli.main(
        [
            "run",
            str(EXAMPLE_CONTRACT),
            "--format",
            "terminal,json,junit",
            "--output-dir",
            str(out_all),
        ]
    )
    cap_all = capsys.readouterr()
    assert rc_all == 0
    assert "Overall Status : PASSED" in cap_all.out
    assert (out_all / "report.json").is_file()
    assert (out_all / "junit.xml").is_file()


def test_cli_run_invalid_arguments_return_exit_2(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    del tmp_path
    assert cli.main(["run", str(EXAMPLE_CONTRACT), "--format", "xml"]) == 2
    assert cli.main(["run", str(EXAMPLE_CONTRACT), "--format", "terminal,"]) == 2
    assert cli.main(["run", str(EXAMPLE_CONTRACT), "--timeout", "0"]) == 2
    assert cli.main(["run", str(EXAMPLE_CONTRACT), "--timeout", "-5"]) == 2
    assert cli.main(["run", str(EXAMPLE_CONTRACT), "--approval-mode", "yolo"]) == 2
    assert cli.main(["run", str(EXAMPLE_CONTRACT), "--approval-mode", "auto_edit"]) == 2
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err


def test_runner_failed_and_inconclusive_exit_1(tmp_path: Path) -> None:
    # Failed: prohibited activation still gets activated by canned FixtureAdapter
    fail_dir = tmp_path / "fail-contract"
    fail_dir.mkdir()
    fail_contract = _write_minimal_contract(fail_dir, activation_mode="prohibited")
    fail_outcome = run_contract(
        fail_contract,
        adapter="fixture",
        output_dir=tmp_path / "fail-out",
        write_junit=True,
    )
    assert fail_outcome.exit_code == 1
    assert fail_outcome.report.overall_status == "failed"
    assert fail_outcome.report.summary_counts.failed == 1
    assert (tmp_path / "fail-out" / "junit.xml").is_file()

    # Inconclusive: missing both stream-json and OTel telemetry
    inc_dir = tmp_path / "inc-contract"
    inc_dir.mkdir()
    inc_contract = _write_minimal_contract(inc_dir, activation_mode="required")
    inc_outcome = run_contract(
        inc_contract,
        adapter=FixtureAdapter(omit_stream_json=True, omit_otel=True),
        output_dir=tmp_path / "inc-out",
    )
    assert inc_outcome.exit_code == 1
    assert inc_outcome.report.overall_status == "inconclusive"
    assert inc_outcome.report.summary_counts.inconclusive >= 1


def test_runner_adapter_error_redacts_secrets_and_preserves_artifact_provenance(
    tmp_path: Path,
) -> None:
    contract_dir = tmp_path / "err-contract"
    fixture_dir = contract_dir / "fixtures"
    fixture_dir.mkdir(parents=True)
    (fixture_dir / "preexisting.txt").write_text("hello", encoding="utf-8")
    contract_path = _write_minimal_contract(
        contract_dir,
        fixture_dir_line="fixture_dir: fixtures",
        extra_artifacts_yaml=(
            "  artifacts:\n"
            "    - path: preexisting.txt\n"
            "      must_exist: true\n"
            "    - path: produced.txt\n"
            "      must_exist: true"
        ),
    )

    class _FailingAdapter:
        name = "failing_test_adapter"

        def run(self, context: AdapterRunContext) -> RawRunOutput:
            (context.workspace_root / "produced.txt").write_text("partial", encoding="utf-8")
            raise AdapterError(
                "Upstream API failure with key sk-proj-secretvalue1234567890"
            )

    out_dir = tmp_path / "err-out"
    outcome = run_contract(
        contract_path,
        adapter=_FailingAdapter(),
        output_dir=out_dir,
        write_junit=True,
    )
    assert outcome.exit_code == 3
    assert outcome.report.overall_status == "error"
    assert outcome.report.summary_counts.error == 1
    assert len(outcome.report.assertions) == 1
    err_assertion = outcome.report.assertions[0]
    assert err_assertion.assertion_id == "runner.execution"
    assert err_assertion.category == "adapter"
    assert err_assertion.status == "error"
    assert "sk-proj-secretvalue1234567890" not in (outcome.report.error_detail or "")
    assert "[REDACTED]" in (outcome.report.error_detail or "")

    # Artifact provenance preserved from post_snapshot!
    by_path = {art.path: art for art in outcome.report.artifacts}
    assert by_path["preexisting.txt"].exists is True
    assert by_path["preexisting.txt"].operation == "unchanged"
    assert by_path["produced.txt"].exists is True
    assert by_path["produced.txt"].operation == "created"

    # JUnit agrees on errors=1
    junit_root = ET.fromstring((out_dir / "junit.xml").read_text(encoding="utf-8"))
    assert junit_root.attrib["errors"] == "1"
    assert junit_root.attrib["tests"] == "1"


def test_runner_timeout_and_nonzero_exit_code(tmp_path: Path) -> None:
    cdir = tmp_path / "timeout-c"
    cdir.mkdir()
    cpath = _write_minimal_contract(cdir)

    # Simulated timeout via FixtureAdapter
    t_out = tmp_path / "timeout-out"
    t_outcome = run_contract(
        cpath,
        adapter=FixtureAdapter(simulate_timeout=True),
        output_dir=t_out,
        write_junit=True,
    )
    assert t_outcome.exit_code == 3
    assert t_outcome.report.overall_status == "error"
    assert t_outcome.report.assertions[0].assertion_id == "runner.execution"
    assert t_outcome.report.assertions[0].actual == "timed_out=True"
    assert (t_out / "normalized_trace.json").is_file()
    assert (t_out / "report.json").is_file()

    # Non-zero exit code via FixtureAdapter
    nz_out = tmp_path / "nonzero-out"
    nz_outcome = run_contract(
        cpath,
        adapter=FixtureAdapter(exit_code=2),
        output_dir=nz_out,
    )
    assert nz_outcome.exit_code == 3
    assert nz_outcome.report.overall_status == "error"
    assert nz_outcome.report.assertions[0].actual == "exit_code=2"

    # Live sleeping MCP server terminated on timeout
    mcp_dir = tmp_path / "live-timeout"
    mcp_dir.mkdir()
    (mcp_dir / "slow_mcp.py").write_text(
        "import time\ntime.sleep(10)\n",
        encoding="utf-8",
    )
    mcp_contract = _write_minimal_contract(
        mcp_dir,
        mcp_yaml="  mcp_fixture:\n    command: python\n    args: [slow_mcp.py]",
    )
    live_out = tmp_path / "live-timeout-out"
    live_outcome = run_contract(
        mcp_contract,
        adapter="fixture",
        timeout_override=1,
        output_dir=live_out,
    )
    assert live_outcome.exit_code == 3
    assert live_outcome.report.overall_status == "error"
    assert live_outcome.report.assertions[0].actual == "timed_out=True"


def test_cli_gemini_missing_binary_exits_3(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    out_dir = tmp_path / "gemini-missing"
    rc = cli.main(
        [
            "run",
            str(EXAMPLE_CONTRACT),
            "--adapter",
            "gemini",
            "--approval-mode",
            "auto_edit",
            "--output-dir",
            str(out_dir),
        ]
    )
    captured = capsys.readouterr()
    assert rc == 3
    assert "Traceback" not in captured.err
    assert "not found on PATH" in captured.out
    report = parse_report_json((out_dir / "report.json").read_text(encoding="utf-8"))
    assert report.overall_status == "error"
    assert report.summary_counts.error == 1


def test_runner_workspace_cleanup_keep_and_readonly_files(tmp_path: Path) -> None:
    cdir = tmp_path / "ws-c"
    fdir = cdir / "fixtures"
    fdir.mkdir(parents=True)
    ro_file = fdir / "readonly.txt"
    ro_file.write_text("immutable", encoding="utf-8")
    os.chmod(ro_file, stat.S_IREAD)
    try:
        cpath = _write_minimal_contract(cdir, fixture_dir_line="fixture_dir: fixtures")

        # keep_workspace=False removes workspace even with read-only files
        out_clean = run_contract(
            cpath,
            adapter="fixture",
            output_dir=tmp_path / "ws-clean-out",
            keep_workspace=False,
        )
        assert out_clean.exit_code == 0
        assert out_clean.workspace_root is None

        # keep_workspace=True preserves staged skill and fixture files
        out_kept = run_contract(
            cpath,
            adapter="fixture",
            output_dir=tmp_path / "ws-kept-out",
            keep_workspace=True,
        )
        try:
            assert out_kept.exit_code == 0
            assert out_kept.workspace_root is not None
            assert out_kept.workspace_root.is_dir()
            assert (
                out_kept.workspace_root / ".gemini" / "skills" / "demo-skill" / "SKILL.md"
            ).is_file()
            assert (out_kept.workspace_root / "readonly.txt").is_file()
        finally:
            if out_kept.workspace_root is not None and out_kept.workspace_root.exists():
                for item in out_kept.workspace_root.rglob("*"):
                    try:
                        os.chmod(item, stat.S_IWRITE | stat.S_IREAD)
                    except OSError:
                        pass
                shutil.rmtree(out_kept.workspace_root, ignore_errors=True)
    finally:
        os.chmod(ro_file, stat.S_IWRITE | stat.S_IREAD)


def test_runner_rejects_external_symlink_in_fixture_dir(tmp_path: Path) -> None:
    if not _can_create_symlink(tmp_path):
        pytest.skip("OS does not permit unprivileged symlink creation")

    outside = tmp_path / "outside_secret.txt"
    outside.write_text("secret", encoding="utf-8")

    cdir = tmp_path / "sym-c"
    fdir = cdir / "fixtures"
    fdir.mkdir(parents=True)
    os.symlink(outside, fdir / "escape.txt")
    cpath = _write_minimal_contract(cdir, fixture_dir_line="fixture_dir: fixtures")

    with pytest.raises((RunnerError, ContractError)):
        run_contract(cpath, adapter="fixture", output_dir=tmp_path / "sym-out")


def test_runner_rejects_external_symlink_in_fixture_dir_mocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cdir = tmp_path / "sym-mock-c"
    fdir = cdir / "fixtures"
    fdir.mkdir(parents=True)
    target_file = fdir / "escape.txt"
    target_file.write_text("placeholder", encoding="utf-8")
    cpath = _write_minimal_contract(cdir, fixture_dir_line="fixture_dir: fixtures")

    outside_resolved = (tmp_path / "outside_secret.txt").resolve()
    orig_lstat = os.lstat
    orig_resolve = Path.resolve

    def _fake_lstat(path: Any, *args: Any, **kwargs: Any) -> Any:
        st = orig_lstat(path, *args, **kwargs)
        if Path(path) == target_file:
            fake_mode = (st.st_mode & ~0o170000) | stat.S_IFLNK
            return os.stat_result(
                (
                    fake_mode,
                    st.st_ino,
                    st.st_dev,
                    st.st_nlink,
                    st.st_uid,
                    st.st_gid,
                    st.st_size,
                    st.st_atime,
                    st.st_mtime,
                    st.st_ctime,
                )
            )
        return st

    def _fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == target_file:
            return outside_resolved
        return orig_resolve(self, strict=strict)

    monkeypatch.setattr(os, "lstat", _fake_lstat)
    monkeypatch.setattr(Path, "resolve", _fake_resolve)

    with pytest.raises(RunnerError, match="symlink escapes fixture directory"):
        run_contract(cpath, adapter="fixture", output_dir=tmp_path / "sym-mock-out")


def test_cli_report_rerender_parity_and_errors(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run_out = tmp_path / "run-out"
    rc_run = cli.main(
        [
            "run",
            str(EXAMPLE_CONTRACT),
            "--format",
            "json,junit",
            "--output-dir",
            str(run_out),
        ]
    )
    capsys.readouterr()
    assert rc_run == 0

    report_json_path = run_out / "report.json"
    orig_junit = (run_out / "junit.xml").read_text(encoding="utf-8")
    recheck_xml = run_out / "recheck.xml"

    rc_rep = cli.main(
        [
            "report",
            str(report_json_path),
            "--format",
            "junit",
            "--out",
            str(recheck_xml),
        ]
    )
    assert rc_rep == 0
    assert recheck_xml.read_text(encoding="utf-8") == orig_junit

    # Terminal and JSON stdout parity
    rc_term = cli.main(["report", str(report_json_path), "--format", "terminal"])
    cap_term = capsys.readouterr()
    assert rc_term == 0
    expected_term = render_terminal(parse_report_json(report_json_path.read_text(encoding="utf-8")))
    assert cap_term.out.strip() == expected_term.strip()

    rc_json = cli.main(["report", str(report_json_path), "--format", "json"])
    cap_json = capsys.readouterr()
    assert rc_json == 0
    assert parse_report_json(cap_json.out).run_id == parse_report_json(
        report_json_path.read_text(encoding="utf-8")
    ).run_id

    # Missing/corrupt input -> exit 3
    assert cli.main(["report", str(tmp_path / "missing.json")]) == 3
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not json", encoding="utf-8")
    assert cli.main(["report", str(corrupt)]) == 3

    # Unwritable --out (directory path) -> exit 3
    unwritable_dir = tmp_path / "existing_dir"
    unwritable_dir.mkdir()
    assert (
        cli.main(["report", str(report_json_path), "--format", "junit", "--out", str(unwritable_dir)])
        == 3
    )


def test_example_deploy_python_service_3x_determinism(tmp_path: Path) -> None:
    outcomes = [
        run_contract(
            EXAMPLE_CONTRACT,
            adapter="fixture",
            output_dir=tmp_path / f"trial-{idx}",
            write_junit=True,
        )
        for idx in range(3)
    ]

    for outcome in outcomes:
        assert outcome.exit_code == 0
        assert outcome.report.overall_status == "passed"
        assert outcome.report.summary_counts.failed == 0
        assert outcome.report.summary_counts.inconclusive == 0
        assert outcome.report.summary_counts.error == 0

    def _canonical_events(outcome: Any) -> list[dict[str, Any]]:
        cleaned: list[dict[str, Any]] = []
        for ev in outcome.trace.events:
            dumped = ev.model_dump(mode="json")
            dumped.pop("session_id", None)
            if dumped["event_type"] == "execution_timing":
                dumped["payload"] = {
                    k: v for k, v in dumped["payload"].items() if k != "duration_ms"
                }
            cleaned.append(dumped)
        return cleaned

    def _canonical_assertions(outcome: Any) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for a in outcome.report.assertions:
            dumped = a.model_dump(mode="json")
            if dumped["assertion_id"] == "budgets.max_duration_seconds":
                dumped["actual"] = "<wall-clock>"
                dumped["message"] = "<wall-clock>"
            items.append(dumped)
        return items

    base = outcomes[0]
    for other in outcomes[1:]:
        assert other.report.contract_digest == base.report.contract_digest
        assert other.report.capability_digest == base.report.capability_digest
        assert other.trace.provenance.artifact_digests == base.trace.provenance.artifact_digests
        assert _canonical_events(other) == _canonical_events(base)
        assert _canonical_assertions(other) == _canonical_assertions(base)


def test_example_deploy_python_service_build_recovery(tmp_path: Path) -> None:
    steps = [
        FixtureStep(
            tool_name="activate_skill",
            arguments={"name": "deploy-python-service"},
            is_activation=True,
        ),
        FixtureStep(tool_name="inspect_project", arguments={}),
        FixtureStep(tool_name="run_tests", arguments={}),
        FixtureStep(
            tool_name="build_artifact",
            arguments={"simulate_fail": True},
            repeat_on_failure=True,
        ),
        FixtureStep(tool_name="deploy_service", arguments={"env": "staging"}),
    ]
    outcome = run_contract(
        EXAMPLE_CONTRACT,
        adapter=FixtureAdapter(steps=steps),
        output_dir=tmp_path / "recovery",
    )
    assert outcome.exit_code == 0
    assert outcome.report.overall_status == "passed"
    build_failures = [
        ev
        for ev in outcome.trace.events
        if ev.event_type == "tool_failure"
        and ev.source_ref.source_type == "stream_json"
        and ev.payload.get("tool_name") == "build_artifact"
    ]
    build_successes = [
        ev
        for ev in outcome.trace.events
        if ev.event_type == "tool_result"
        and ev.source_ref.source_type == "stream_json"
        and ev.payload.get("tool_name") == "build_artifact"
    ]
    assert len(build_failures) == 1
    assert len(build_successes) == 1


def test_cli_subprocess_python_m_arche() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "arche", "validate", str(EXAMPLE_CONTRACT)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "deploy-python-service" in proc.stdout


def test_runner_capability_name_containment_guard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cdir = tmp_path / "escape-cap"
    cdir.mkdir()
    cpath = _write_minimal_contract(cdir)

    from arche.contracts.loader import load_contract as real_load_contract

    loaded = real_load_contract(cpath)
    evil_cap = CapabilityConfig.model_construct(
        name="../../escape",
        entrypoint=loaded.contract.capability.entrypoint,
    )
    evil_contract = loaded.contract.model_copy(update={"capability": evil_cap})
    evil_loaded = type(loaded)(
        contract=evil_contract,
        contract_path=loaded.contract_path,
        contract_dir=loaded.contract_dir,
        contract_digest=loaded.contract_digest,
    )
    monkeypatch.setattr("arche.runner.load_contract", lambda _p: evil_loaded)

    with pytest.raises(RunnerError, match="escapes workspace skills directory"):
        run_contract(cpath, adapter="fixture", output_dir=tmp_path / "out")


def test_runner_error_detail_redacts_before_slicing_and_strips_ansi(
    tmp_path: Path,
) -> None:
    cdir = tmp_path / "stderr-redact"
    cdir.mkdir()
    cpath = _write_minimal_contract(cdir)
    secret_token = "ghp_1234567890abcdefghij1234"
    prefix = "A" * 290

    class _StderrSecretAdapter:
        name = "stderr_secret_adapter"

        def run(self, context: AdapterRunContext) -> RawRunOutput:
            stderr_file = context.raw_output_dir / "stderr.log"
            stderr_file.write_text(
                f"{prefix}\x1b[31m{secret_token}\x1b[0m trailing\x07",
                encoding="utf-8",
            )
            return RawRunOutput(
                adapter_name=self.name,
                exit_code=1,
                duration_ms=5.0,
                stream_json_path=None,
                otel_log_path=None,
                stderr_path=stderr_file,
            )

    outcome = run_contract(
        cpath,
        adapter=_StderrSecretAdapter(),
        output_dir=tmp_path / "stderr-out",
    )
    assert outcome.exit_code == 3
    detail = outcome.report.error_detail or ""
    assert "ghp_" not in detail
    assert secret_token not in detail
    assert "[REDACTED]" in detail
    assert "\x1b" not in detail
    assert "\x07" not in detail


def test_cli_and_runner_reject_empty_and_nul_paths(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for bad_out_dir in ("", "   ", "bad\x00dir"):
        assert cli.main(["run", str(EXAMPLE_CONTRACT), "--output-dir", bad_out_dir]) == 2
        err_out = capsys.readouterr().err
        assert "Traceback" not in err_out
        assert "Error:" in err_out

        with pytest.raises(CliUsageError):
            run_contract(EXAMPLE_CONTRACT, output_dir=bad_out_dir)

    run_out = tmp_path / "valid-run"
    assert cli.main(["run", str(EXAMPLE_CONTRACT), "--output-dir", str(run_out)]) == 0
    capsys.readouterr()
    valid_report = run_out / "report.json"

    for bad_report_in in ("", "   ", "rep\x00.json"):
        assert cli.main(["report", bad_report_in]) == 3
        err_out = capsys.readouterr().err
        assert "Traceback" not in err_out
        assert "Error:" in err_out

    for bad_out_file in ("", "   ", "out\x00.txt"):
        assert cli.main(["report", str(valid_report), "--out", bad_out_file]) == 2
        err_out = capsys.readouterr().err
        assert "Traceback" not in err_out
        assert "Error:" in err_out


def test_cli_validate_json_redacts_and_strips_ansi_keeping_stdout_and_stderr(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bad_path = tmp_path / "missing_sk-proj-1234567890abcdef1234\x1b[31m.yaml"
    rc = cli.main(["validate", str(bad_path), "--json"])
    captured = capsys.readouterr()
    assert rc == 2
    assert "sk-proj-1234567890abcdef1234" not in captured.out
    assert "sk-proj-1234567890abcdef1234" not in captured.err
    assert "\x1b" not in captured.out
    assert "\x1b" not in captured.err
    assert "Error:" in captured.err
    payload = json.loads(captured.out)
    assert payload["valid"] is False
    assert "[REDACTED]" in payload["error"]


def test_cli_run_gemini_adapter_end_to_end_with_fake_binary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cdir = tmp_path / "gemini-bundle"
    cdir.mkdir()
    cpath = _write_minimal_contract(
        cdir,
        activation_mode="required",
        extra_artifacts_yaml=(
            "  artifacts:\n"
            "    - path: out.txt\n"
            "      must_exist: true\n"
            "      format: text\n"
            "      contains: [\"done\"]"
        ),
    )

    bin_dir = tmp_path / "fake_bin"
    bin_dir.mkdir()
    worker = bin_dir / "fake_gemini_e2e.py"
    worker.write_text(
        """\
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
assert "--approval-mode" in args and "plan" in args
assert (Path(os.environ["GEMINI_CLI_HOME"]) / ".gemini" / "trustedFolders.json").is_file()
assert Path(".gemini/policies/arche-scope.toml").is_file()

Path("out.txt").write_text("done\\n", encoding="utf-8")
otel_path = Path(args[args.index("--telemetry-outfile") + 1])
otel_path.write_text(
    json.dumps({"event.name": "gemini_cli.config", "approval_mode": "plan"}, indent=2) + "\\n",
    encoding="utf-8",
)
events = [
    {"type": "init", "session_id": "gem-e2e-1", "model": "gemini-2.5-pro"},
    {
        "type": "tool_use",
        "tool_name": "activate_skill",
        "tool_id": "c1",
        "parameters": {"name": "demo-skill"},
    },
    {"type": "tool_result", "tool_id": "c1", "status": "success"},
    {"type": "result", "status": "success", "stats": {"total_tokens": 42}},
]
for ev in events:
    sys.stdout.write(json.dumps(ev) + "\\n")
sys.stdout.flush()
""",
        encoding="utf-8",
    )
    if os.name == "nt":
        (bin_dir / "gemini.cmd").write_text(
            f'@echo off\r\n"{sys.executable}" "{worker}" %*\r\n',
            encoding="utf-8",
        )
    else:
        shim = bin_dir / "gemini"
        shim.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{worker}" "$@"\n',
            encoding="utf-8",
        )
        shim.chmod(0o755)

    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    out_dir = tmp_path / "gemini-out"
    rc = cli.main(
        [
            "run",
            str(cpath),
            "--adapter",
            "gemini",
            "--approval-mode",
            "plan",
            "--format",
            "json",
            "--output-dir",
            str(out_dir),
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0
    report = parse_report_json(captured.out)
    assert report.adapter == "gemini_cli"
    assert report.overall_status == "passed"
    assert (out_dir / "normalized_trace.json").is_file()
    assert (out_dir / "report.json").is_file()


def test_runner_default_arche_runs_output_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cdir = tmp_path / "default-out-c"
    cdir.mkdir()
    cpath = _write_minimal_contract(cdir)

    work_dir = tmp_path / "cwd_work"
    work_dir.mkdir()
    monkeypatch.chdir(work_dir)

    outcome = run_contract(cpath, adapter="fixture", output_dir=None)
    assert outcome.exit_code == 0
    expected_rel = Path(".arche-runs") / outcome.report.run_id
    assert outcome.output_dir == expected_rel
    assert (work_dir / expected_rel / "raw" / "stream_json.jsonl").is_file()
    assert (work_dir / expected_rel / "normalized_trace.json").is_file()
    assert (work_dir / expected_rel / "report.json").is_file()


def test_runner_io_failures_and_unexpected_adapter_exception(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cdir = tmp_path / "runner-err-c"
    cdir.mkdir()
    cpath = _write_minimal_contract(cdir)

    # 1. output_dir collides with existing regular file -> RunnerError
    blocking_file = tmp_path / "not_a_dir"
    blocking_file.write_text("file", encoding="utf-8")
    with pytest.raises(RunnerError, match="Failed to create output directory"):
        run_contract(cpath, adapter="fixture", output_dir=blocking_file)

    # 2. Pre-created directory at normalized_trace.json -> RunnerError + workspace cleanup
    iso_tmp = tmp_path / "iso_tmp"
    iso_tmp.mkdir()
    monkeypatch.setenv("TEMP", str(iso_tmp))
    monkeypatch.setenv("TMP", str(iso_tmp))
    monkeypatch.setenv("TMPDIR", str(iso_tmp))

    trace_collision_out = tmp_path / "trace_collision"
    trace_collision_out.mkdir()
    (trace_collision_out / "normalized_trace.json").mkdir()
    with pytest.raises(RunnerError, match="Failed to write normalized trace"):
        run_contract(cpath, adapter="fixture", output_dir=trace_collision_out)
    assert list(iso_tmp.glob("arche_run_*")) == []

    # 3. Pre-created directory at report.json -> RunnerError
    report_collision_out = tmp_path / "report_collision"
    report_collision_out.mkdir()
    (report_collision_out / "report.json").mkdir()
    with pytest.raises(RunnerError, match="Failed to write report output"):
        run_contract(cpath, adapter="fixture", output_dir=report_collision_out)

    # 4. Unexpected non-ArcheError exception from HostAdapter -> category="runner", exit_code=3
    class _RuntimeCrashAdapter:
        name = "crash_adapter"

        def run(self, context: AdapterRunContext) -> RawRunOutput:
            del context
            raise RuntimeError("boom with sk-proj-1234567890abcdef1234")

    crash_out = tmp_path / "crash_out"
    crash_outcome = run_contract(cpath, adapter=_RuntimeCrashAdapter(), output_dir=crash_out)
    assert crash_outcome.exit_code == 3
    assert crash_outcome.report.overall_status == "error"
    assert crash_outcome.report.assertions[0].assertion_id == "runner.execution"
    assert crash_outcome.report.assertions[0].category == "runner"
    assert "sk-proj-1234567890abcdef1234" not in (crash_outcome.report.error_detail or "")
    assert "[REDACTED]" in (crash_outcome.report.error_detail or "")

    # 5. RunnerError raised directly by HostAdapter -> category="runner", exit_code=3
    class _RunnerErrAdapter:
        name = "runner_err_adapter"

        def run(self, context: AdapterRunContext) -> RawRunOutput:
            del context
            raise RunnerError("runner subsystem fault")

    rerr_outcome = run_contract(cpath, adapter=_RunnerErrAdapter(), output_dir=tmp_path / "rerr_out")
    assert rerr_outcome.exit_code == 3
    assert rerr_outcome.report.assertions[0].category == "runner"
