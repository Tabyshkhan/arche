"""Unit tests for strict YAML loading and contract schema validation."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from arche.contracts import (
    Contract,
    LoadedContract,
    StrictYamlLoader,
    json_values_equal,
    load_contract,
    load_contract_bytes,
    matches_json_type,
    normalize_contract_relpath,
)
from arche.errors import ContractError

MINIMAL_CONTRACT_YAML = """\
contract_version: "0.1"
capability:
  name: hello-skill
  entrypoint: SKILL.md
scenario:
  id: basic-greeting
  prompt: "Use hello-skill to create greeting.txt"
expectations:
  activation:
    mode: required
  artifacts:
    - path: greeting.txt
      must_exist: true
"""


def _can_create_symlink(tmp_path: Path) -> bool:
    target = tmp_path / "_symlink_probe_target.txt"
    target.write_text("ok", encoding="utf-8")
    link = tmp_path / "_symlink_probe_link.txt"
    try:
        os.symlink(target, link)
    except OSError:
        return False
    return True


def test_load_minimal_contract_bytes_and_effective_skill_name() -> None:
    contract, digest = load_contract_bytes(MINIMAL_CONTRACT_YAML.encode("utf-8"))
    assert isinstance(contract, Contract)
    assert len(digest) == 64
    assert contract.contract_version == "0.1"
    assert contract.capability.name == "hello-skill"
    assert contract.effective_skill_name() == "hello-skill"
    assert contract.scenario.timeout_seconds == 120


def test_effective_skill_name_uses_activation_override() -> None:
    yaml_text = MINIMAL_CONTRACT_YAML.replace(
        "mode: required",
        "mode: required\n    skill_name: custom-skill-name",
    )
    contract, _ = load_contract_bytes(yaml_text.encode("utf-8"))
    assert contract.effective_skill_name() == "custom-skill-name"


def test_full_contract_schema_features() -> None:
    yaml_text = """\
contract_version: "0.1"
capability:
  name: deploy-python-service
  entrypoint: skills\\SKILL.md
  description: "Deploy service"
  version: "1.0.0"
scenario:
  id: deploy_staging-01
  prompt: "Deploy to staging"
  fixture_dir: fixtures\\python-service
  mcp_fixture:
    command: python
    args: ["mock_mcp.py", "--mode", "staging"]
    env:
      LOG_LEVEL: info
  timeout_seconds: 90
expectations:
  activation:
    mode: required
    skill_name: deploy-python-service
  tools:
    required: [inspect_project, run_tests, deploy_service]
    optional: [list_files]
    prohibited: [delete_database]
    strict_allowlist: true
    call_counts:
      run_tests: { min: 1, max: 3, allow_failed: true }
    arguments:
      deploy_service:
        match_mode: exact
        applies_to: last_successful_call
        fields:
          env:
            type: string
            enum: [staging, prod-sim]
          dry_run:
            required: false
            type: boolean
            equals: null
          retries:
            type: integer
            min: 0
            max: 5
          tag:
            pattern: "^v[0-9]+$"
            contains: "v"
        json_schema:
          type: object
          required: [env]
    ordering:
      - type: before
        first: inspect_project
        second: run_tests
        strict: true
      - type: sequence
        steps: [inspect_project, run_tests, deploy_service]
        allow_interleaved: false
      - type: any_of
        paths:
          - [inspect_project, run_tests]
          - [run_tests, deploy_service]
  budgets:
    max_tool_calls: 8
    count_activation: false
    max_total_tokens: 10000
    max_duration_seconds: 45.5
  artifacts:
    - path: dist\\deploy-manifest.json
      must_exist: true
      format: json
      required_fields:
        service: { type: string, non_empty: true }
        version: { type: string, pattern: "^\\\\d+\\\\.\\\\d+\\\\.\\\\d+$" }
      optional_fields:
        notes: { type: string, enum: [ok, warn] }
      json_schema:
        type: object
        required: [service]
      contains: ["service"]
metadata:
  owner: platform
  tags: [smoke, staging]
"""
    contract, _ = load_contract_bytes(yaml_text.encode("utf-8"))
    assert contract.capability.entrypoint == "skills/SKILL.md"
    assert contract.scenario.fixture_dir == "fixtures/python-service"
    assert contract.expectations.artifacts[0].path == "dist/deploy-manifest.json"
    assert contract.expectations.tools is not None
    deploy_fields = contract.expectations.tools.arguments["deploy_service"].fields
    assert "equals" in deploy_fields["dry_run"].model_fields_set
    assert deploy_fields["dry_run"].equals is None


def test_strict_yaml_bool_and_sexagesimal_traps_without_mutating_safeloader() -> None:
    yaml_text = """\
yes_val: yes
no_val: no
on_val: on
off_val: off
y_val: y
n_val: n
Y_val: Y
N_val: N
ON_val: ON
OFF_val: OFF
true_lower: true
true_title: True
true_upper: TRUE
false_lower: false
false_title: False
false_upper: FALSE
time_val: 12:30
hms_val: 1:20:30
float_sexa: 12:30.5
int_val: 42
float_val: 3.14
hex_val: 0x10
oct_val: 0o10
"""
    parsed = yaml.load(yaml_text, Loader=StrictYamlLoader)
    for key in (
        "yes_val",
        "no_val",
        "on_val",
        "off_val",
        "y_val",
        "n_val",
        "Y_val",
        "N_val",
        "ON_val",
        "OFF_val",
        "time_val",
        "hms_val",
        "float_sexa",
    ):
        assert isinstance(parsed[key], str), f"{key} should remain str, got {type(parsed[key])}"

    assert parsed["yes_val"] == "yes"
    assert parsed["no_val"] == "no"
    assert parsed["time_val"] == "12:30"
    assert parsed["hms_val"] == "1:20:30"
    assert parsed["true_lower"] is True
    assert parsed["true_title"] is True
    assert parsed["true_upper"] is True
    assert parsed["false_lower"] is False
    assert parsed["false_title"] is False
    assert parsed["false_upper"] is False
    assert parsed["int_val"] == 42
    assert parsed["float_val"] == pytest.approx(3.14)
    assert parsed["hex_val"] == 16
    assert parsed["oct_val"] == 8

    # Ensure global PyYAML SafeLoader was NOT mutated
    global_loaded = yaml.safe_load("flag: yes\ntime: 12:30\n")
    assert global_loaded["flag"] is True
    assert global_loaded["time"] == 750


def test_duplicate_keys_rejected_top_level_and_nested() -> None:
    top_dup = MINIMAL_CONTRACT_YAML + "capability:\n  name: dup\n  entrypoint: SKILL.md\n"
    with pytest.raises(ContractError) as exc_info:
        load_contract_bytes(top_dup.encode("utf-8"))
    assert exc_info.value.exit_code == 2
    assert "duplicate key" in str(exc_info.value).lower()
    assert "line" in str(exc_info.value).lower()

    nested_dup = """\
contract_version: "0.1"
capability:
  name: hello
  entrypoint: SKILL.md
scenario:
  id: dup-nested
  prompt: "Run"
  prompt: "Run again"
expectations: {}
"""
    with pytest.raises(ContractError) as exc_info_nested:
        load_contract_bytes(nested_dup.encode("utf-8"))
    assert exc_info_nested.value.exit_code == 2
    assert "'prompt'" in str(exc_info_nested.value)


def test_invalid_utf8_malformed_empty_list_scalar_multidoc() -> None:
    with pytest.raises(ContractError) as utf_exc:
        load_contract_bytes(b"\xff\xfe\xfd")
    assert utf_exc.value.exit_code == 2

    for bad_bytes in (
        b"",
        b"   \n# comment only\n",
        b"- item1\n- item2\n",
        b'"just a string"\n',
        b"a: [1, 2\n",
        b"contract_version: '0.1'\n---\nother: 1\n",
    ):
        with pytest.raises(ContractError) as exc_info:
            load_contract_bytes(bad_bytes)
        assert exc_info.value.exit_code == 2


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("SKILL.md", "SKILL.md"),
        ("./dist//manifest.json", "dist/manifest.json"),
        ("fixtures\\python-service\\", "fixtures/python-service"),
    ],
)
def test_normalize_contract_relpath_valid(raw: str, expected: str) -> None:
    assert normalize_contract_relpath(raw, field_name="test.path") == expected


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        "a\x00b",
        "/etc/passwd",
        "\\Windows\\System32",
        "//server/share/file",
        "\\\\server\\share\\file",
        "C:foo.txt",
        "C:\\foo\\bar.txt",
        "c:/foo/bar.txt",
        "../outside/SKILL.md",
        "a/b/../c.txt",
        "a\\..\\b",
        ".",
        "./.",
        "./",
    ],
)
def test_normalize_contract_relpath_rejects_unsafe(bad_path: str) -> None:
    with pytest.raises(ContractError) as exc_info:
        normalize_contract_relpath(bad_path, field_name="capability.entrypoint")
    assert exc_info.value.exit_code == 2


def test_unknown_field_error_path_and_unsupported_version() -> None:
    bad_extra = MINIMAL_CONTRACT_YAML.replace(
        "artifacts:",
        "tools:\n    tool_order: []\n  artifacts:",
    )
    with pytest.raises(ContractError) as exc_info:
        load_contract_bytes(bad_extra.encode("utf-8"))
    assert exc_info.value.exit_code == 2
    locations = {item["location"] for item in exc_info.value.details}
    assert "expectations.tools.tool_order" in locations

    bad_ver = MINIMAL_CONTRACT_YAML.replace('"0.1"', '"0.2"')
    with pytest.raises(ContractError) as ver_exc:
        load_contract_bytes(bad_ver.encode("utf-8"))
    assert ver_exc.value.exit_code == 2

    float_ver = MINIMAL_CONTRACT_YAML.replace('"0.1"', "0.1")
    with pytest.raises(ContractError) as float_exc:
        load_contract_bytes(float_ver.encode("utf-8"))
    assert float_exc.value.exit_code == 2


def test_contradictions_and_invalid_rules_rejected() -> None:
    # 1. prohibited intersects optional / required / call_counts / arguments / ordering
    cases = [
        """\
tools:
  required: [deploy]
  prohibited: [deploy]
""",
        """\
tools:
  optional: [deploy]
  prohibited: [deploy]
""",
        """\
tools:
  prohibited: [deploy]
  call_counts:
    deploy: { max: 1 }
""",
        """\
tools:
  prohibited: [deploy]
  arguments:
    deploy:
      fields:
        env: { type: string }
""",
        """\
tools:
  prohibited: [deploy]
  ordering:
    - type: before
      first: deploy
      second: build
""",
        """\
tools:
  prohibited: [deploy]
  ordering:
    - type: any_of
      paths:
        - [inspect, deploy]
""",
        """\
tools:
  required: [deploy]
  call_counts:
    deploy: { min: 0, max: 2 }
""",
        """\
tools:
  call_counts:
    deploy: {}
""",
        """\
tools:
  call_counts:
    deploy: { min: 3, max: 1 }
""",
        """\
tools:
  ordering:
    - type: before
      first: build
      second: build
""",
        """\
tools:
  ordering:
    - type: sequence
      steps: [only_one]
""",
        """\
tools:
  arguments:
    deploy:
      fields:
        tag: { pattern: "[unclosed" }
""",
        """\
tools:
  arguments:
    deploy:
      json_schema:
        type: "not-a-valid-json-schema-type"
""",
        """\
tools:
  arguments:
    deploy:
      fields:
        count: { min: true }
""",
        """\
tools:
  arguments:
    deploy:
      fields:
        count: { min: 5, max: 2 }
""",
        """\
tools:
  arguments:
    deploy: {}
""",
        """\
artifacts:
  - path: out.txt
    format: text
    required_fields:
      key: { type: string }
""",
        """\
artifacts:
  - path: out.json
    format: json
    required_fields:
      key: { pattern: "(invalid" }
""",
    ]
    for snippet in cases:
        indented = "\n".join("  " + line for line in snippet.strip().splitlines())
        yaml_text = f"""\
contract_version: "0.1"
capability:
  name: test-cap
  entrypoint: SKILL.md
scenario:
  id: test-case
  prompt: "Run test"
expectations:
{indented}
"""
        with pytest.raises(ContractError, match=r".+"):
            load_contract_bytes(yaml_text.encode("utf-8"))


def test_arg_ruleset_exact_empty_fields_allowed() -> None:
    yaml_text = """\
contract_version: "0.1"
capability:
  name: test-cap
  entrypoint: SKILL.md
scenario:
  id: test-case
  prompt: "Run test"
expectations:
  tools:
    arguments:
      ping:
        match_mode: exact
        fields: {}
"""
    contract, _ = load_contract_bytes(yaml_text.encode("utf-8"))
    assert contract.expectations.tools is not None
    assert contract.expectations.tools.arguments["ping"].match_mode == "exact"


def test_mcp_fixture_command_and_args_validation() -> None:
    valid_yaml = """\
contract_version: "0.1"
capability:
  name: test-cap
  entrypoint: SKILL.md
scenario:
  id: mcp-test
  prompt: "Run"
  mcp_fixture:
    command: scripts\\server.py
    args: ["--port", "8080", "worker.py"]
expectations: {}
"""
    contract, _ = load_contract_bytes(valid_yaml.encode("utf-8"))
    assert contract.scenario.mcp_fixture is not None
    assert contract.scenario.mcp_fixture.command == "scripts/server.py"

    for bad_cmd in ("/usr/bin/python", "C:\\python.exe", "../server.py", ".."):
        bad_yaml = valid_yaml.replace("scripts\\server.py", bad_cmd)
        with pytest.raises(ContractError):
            load_contract_bytes(bad_yaml.encode("utf-8"))

    for bad_arg in ("/etc/passwd", "C:\\secret.txt", "\\\\unc\\share", "../escape.py"):
        bad_yaml = valid_yaml.replace("worker.py", bad_arg)
        with pytest.raises(ContractError):
            load_contract_bytes(bad_yaml.encode("utf-8"))


def test_load_contract_disk_validation(tmp_path: Path) -> None:
    contract_dir = tmp_path / "pkg"
    contract_dir.mkdir()
    (contract_dir / "SKILL.md").write_text("# Skill\n", encoding="utf-8")
    (contract_dir / "fixtures").mkdir()
    (contract_dir / "mock_mcp.py").write_text("print('ok')\n", encoding="utf-8")

    contract_file = contract_dir / "contract.yaml"
    contract_file.write_text(
        """\
contract_version: "0.1"
capability:
  name: pkg-skill
  entrypoint: SKILL.md
scenario:
  id: disk-check
  prompt: "Run"
  fixture_dir: fixtures
  mcp_fixture:
    command: python
    args: ["mock_mcp.py"]
expectations: {}
""",
        encoding="utf-8",
    )

    loaded = load_contract(contract_file)
    assert isinstance(loaded, LoadedContract)
    assert loaded.contract_path == contract_file.resolve()
    assert loaded.contract_dir == contract_dir.resolve()
    assert len(loaded.contract_digest) == 64

    # Missing file
    with pytest.raises(ContractError):
        load_contract(contract_dir / "missing.yaml")

    # Missing entrypoint
    (contract_dir / "SKILL.md").unlink()
    with pytest.raises(ContractError):
        load_contract(contract_file)
    (contract_dir / "SKILL.md").write_text("# Skill\n", encoding="utf-8")

    # fixture_dir is a file instead of directory
    (contract_dir / "fixtures").rmdir()
    (contract_dir / "fixtures").write_text("not a dir", encoding="utf-8")
    with pytest.raises(ContractError):
        load_contract(contract_file)


def test_load_contract_symlink_containment_mocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contract_dir = tmp_path / "pkg"
    contract_dir.mkdir()
    skill_file = contract_dir / "SKILL.md"
    skill_file.write_text("# Skill\n", encoding="utf-8")
    contract_file = contract_dir / "contract.yaml"
    contract_file.write_text(MINIMAL_CONTRACT_YAML.replace("hello-skill", "pkg-skill"), encoding="utf-8")

    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")

    import stat as stat_mod
    from types import SimpleNamespace

    real_lstat = os.lstat
    real_resolve = Path.resolve

    def fake_lstat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> object:
        if Path(path) == skill_file:
            return SimpleNamespace(st_mode=stat_mod.S_IFLNK | 0o777)
        return real_lstat(path)

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == skill_file:
            return outside.resolve()
        return real_resolve(self, strict=strict)

    monkeypatch.setattr(os, "lstat", fake_lstat)
    monkeypatch.setattr(Path, "resolve", fake_resolve)

    with pytest.raises(ContractError, match="escapes"):
        load_contract(contract_file)


def test_load_contract_symlink_containment_os(tmp_path: Path) -> None:
    if not _can_create_symlink(tmp_path):
        pytest.skip("OS does not permit unprivileged symlink creation")

    contract_dir = tmp_path / "pkg"
    contract_dir.mkdir()
    (contract_dir / "SKILL.md").write_text("# Skill\n", encoding="utf-8")
    (contract_dir / "fixtures").mkdir()
    (contract_dir / "mock_mcp.py").write_text("print('ok')\n", encoding="utf-8")
    contract_file = contract_dir / "contract.yaml"
    contract_file.write_text(
        """\
contract_version: "0.1"
capability:
  name: pkg-skill
  entrypoint: SKILL.md
scenario:
  id: disk-check
  prompt: "Run"
  fixture_dir: fixtures
  mcp_fixture:
    command: python
    args: ["mock_mcp.py"]
expectations: {}
""",
        encoding="utf-8",
    )

    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")

    (contract_dir / "SKILL.md").unlink()
    os.symlink(outside, contract_dir / "SKILL.md")
    with pytest.raises(ContractError, match="escapes"):
        load_contract(contract_file)
    (contract_dir / "SKILL.md").unlink()
    (contract_dir / "SKILL.md").write_text("# Skill\n", encoding="utf-8")

    (contract_dir / "mock_mcp.py").unlink()
    os.symlink(outside, contract_dir / "mock_mcp.py")
    with pytest.raises(ContractError, match="escapes"):
        load_contract(contract_file)


def test_json_value_equality_and_type_helpers() -> None:
    assert json_values_equal(True, True)
    assert not json_values_equal(True, 1)
    assert not json_values_equal(False, 0)
    assert json_values_equal({"a": [1, False]}, {"a": [1, False]})
    assert not json_values_equal({"a": [1, False]}, {"a": [1, 0]})

    assert matches_json_type(1, "integer")
    assert not matches_json_type(True, "integer")
    assert matches_json_type(1.5, "number")
    assert not matches_json_type(False, "number")
    assert not matches_json_type(float("nan"), "number")
    assert matches_json_type(True, "boolean")


@pytest.mark.parametrize(
    "valid_name",
    [
        "deploy-python-service",
        "demo_skill.v1",
        "A1",
        "cap-0.1_alpha",
    ],
)
def test_capability_name_accepts_safe_names(valid_name: str) -> None:
    yaml_text = MINIMAL_CONTRACT_YAML.replace("hello-skill", valid_name)
    contract, _ = load_contract_bytes(yaml_text.encode("utf-8"))
    assert contract.capability.name == valid_name


@pytest.mark.parametrize(
    "bad_name",
    [
        "../escape",
        "a/b",
        "a\\b",
        "foo..bar",
        "..",
        ".hidden",
        "C:skill",
        "C:\\skill",
        "skill\x00name",
        "",
        "   ",
        "has space",
    ],
)
def test_capability_name_rejects_traversal_and_unsafe_chars(bad_name: str) -> None:
    yaml_text = (
        'contract_version: "0.1"\n'
        "capability:\n"
        f"  name: {bad_name!r}\n"
        "  entrypoint: SKILL.md\n"
        "scenario:\n"
        "  id: basic-greeting\n"
        '  prompt: "Run"\n'
        "expectations: {}\n"
    )
    with pytest.raises(ContractError) as exc_info:
        load_contract_bytes(yaml_text.encode("utf-8"))
    assert exc_info.value.exit_code == 2


def test_load_contract_rejects_nul_path_empty_path_nul_yaml_and_oversized(
    tmp_path: Path,
) -> None:
    from arche.contracts.loader import MAX_CONTRACT_BYTES

    with pytest.raises(ContractError) as nul_path_exc:
        load_contract("contract\x00.yaml")
    assert nul_path_exc.value.exit_code == 2

    with pytest.raises(ContractError) as empty_path_exc:
        load_contract("   ")
    assert empty_path_exc.value.exit_code == 2

    nul_yaml = MINIMAL_CONTRACT_YAML.encode("utf-8") + b"\n# \x00"
    with pytest.raises(ContractError) as nul_yaml_exc:
        load_contract_bytes(nul_yaml)
    assert nul_yaml_exc.value.exit_code == 2

    oversized_bytes = b"a" * (MAX_CONTRACT_BYTES + 1)
    with pytest.raises(ContractError) as size_bytes_exc:
        load_contract_bytes(oversized_bytes)
    assert size_bytes_exc.value.exit_code == 2

    oversized_file = tmp_path / "huge.yaml"
    oversized_file.write_bytes(oversized_bytes)
    with pytest.raises(ContractError) as size_file_exc:
        load_contract(oversized_file)
    assert size_file_exc.value.exit_code == 2


def test_load_contract_symlinked_contract_file_mocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_dir = tmp_path / "real_pkg"
    real_dir.mkdir()
    (real_dir / "SKILL.md").write_text("# Real skill\n", encoding="utf-8")
    real_contract = real_dir / "contract.yaml"
    real_contract.write_text(MINIMAL_CONTRACT_YAML, encoding="utf-8")

    alias_dir = tmp_path / "alias_dir"
    alias_dir.mkdir()
    alias_contract = alias_dir / "contract.yaml"
    alias_contract.write_text("placeholder: true\n", encoding="utf-8")

    real_resolve = Path.resolve

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == alias_contract:
            return real_contract.resolve(strict=strict)
        return real_resolve(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", fake_resolve)

    loaded = load_contract(alias_contract)
    assert loaded.contract_path == real_contract.resolve()
    assert loaded.contract_dir == real_dir.resolve()
    assert loaded.contract.capability.name == "hello-skill"


def test_load_contract_symlinked_contract_file_os(tmp_path: Path) -> None:
    if not _can_create_symlink(tmp_path):
        pytest.skip("OS does not permit unprivileged symlink creation")

    real_dir = tmp_path / "real_pkg"
    real_dir.mkdir()
    (real_dir / "SKILL.md").write_text("# Real skill\n", encoding="utf-8")
    real_contract = real_dir / "contract.yaml"
    real_contract.write_text(MINIMAL_CONTRACT_YAML, encoding="utf-8")

    alias_dir = tmp_path / "alias_dir"
    alias_dir.mkdir()
    alias_contract = alias_dir / "contract.yaml"
    os.symlink(real_contract, alias_contract)

    loaded = load_contract(alias_contract)
    assert loaded.contract_path == real_contract.resolve()
    assert loaded.contract_dir == real_dir.resolve()

    (real_dir / "SKILL.md").unlink()
    with pytest.raises(ContractError):
        load_contract(alias_contract)


def test_budgets_timeout_scenario_id_and_remaining_schema_edge_cases() -> None:
    from pydantic import ValidationError

    contract, _ = load_contract_bytes(MINIMAL_CONTRACT_YAML.encode("utf-8"))
    with pytest.raises(ValidationError):
        contract.capability.name = "mutated"  # type: ignore[misc]

    bad_yaml_cases = [
        # BudgetsExpectation bounds
        MINIMAL_CONTRACT_YAML + "  budgets:\n    max_tool_calls: 0\n",
        MINIMAL_CONTRACT_YAML + "  budgets:\n    max_tool_calls: true\n",
        MINIMAL_CONTRACT_YAML + "  budgets:\n    max_total_tokens: 0\n",
        MINIMAL_CONTRACT_YAML + "  budgets:\n    max_total_tokens: true\n",
        MINIMAL_CONTRACT_YAML + "  budgets:\n    max_duration_seconds: 0\n",
        MINIMAL_CONTRACT_YAML + "  budgets:\n    max_duration_seconds: -1.5\n",
        MINIMAL_CONTRACT_YAML + "  budgets:\n    max_duration_seconds: .inf\n",
        MINIMAL_CONTRACT_YAML + "  budgets:\n    max_duration_seconds: true\n",
        # ScenarioConfig timeout_seconds, id, prompt
        MINIMAL_CONTRACT_YAML.replace("basic-greeting", "basic-greeting\n  timeout_seconds: 0"),
        MINIMAL_CONTRACT_YAML.replace("basic-greeting", "basic-greeting\n  timeout_seconds: true"),
        MINIMAL_CONTRACT_YAML.replace("basic-greeting", "InvalidCase"),
        MINIMAL_CONTRACT_YAML.replace("basic-greeting", "-leading-dash"),
        MINIMAL_CONTRACT_YAML.replace('"Use hello-skill to create greeting.txt"', '"   "'),
        # Ordering & Artifact schema edge cases
        (
            MINIMAL_CONTRACT_YAML
            + "  tools:\n    ordering:\n      - type: after\n        first: a\n        second: a\n"
        ),
        (
            MINIMAL_CONTRACT_YAML
            + "  tools:\n    prohibited: [bad_tool]\n    ordering:\n"
            + "      - type: sequence\n        steps: [ok_tool, bad_tool]\n"
        ),
        (
            MINIMAL_CONTRACT_YAML
            + "  tools:\n    ordering:\n      - type: any_of\n        paths: []\n"
        ),
        (
            MINIMAL_CONTRACT_YAML
            + "  tools:\n    ordering:\n      - type: any_of\n        paths:\n          - [only_one]\n"
        ),
        (
            'contract_version: "0.1"\n'
            "capability: { name: c, entrypoint: SKILL.md }\n"
            'scenario: { id: s1, prompt: "go" }\n'
            "expectations:\n"
            "  artifacts:\n"
            "    - path: out.json\n"
            "      format: json\n"
            "      json_schema:\n"
            '        type: "not-a-valid-type"\n'
        ),
        (
            'contract_version: "0.1"\n'
            "capability: { name: c, entrypoint: SKILL.md }\n"
            'scenario: { id: s1, prompt: "go" }\n'
            "expectations:\n"
            "  artifacts:\n"
            "    - path: out.json\n"
            "      format: json\n"
            "      required_fields:\n"
            "        x: { enum: [] }\n"
        ),
        (
            'contract_version: "0.1"\n'
            "capability: { name: c, entrypoint: SKILL.md }\n"
            'scenario: { id: s1, prompt: "go" }\n'
            "expectations:\n"
            "  artifacts:\n"
            "    - path: out.bin\n"
            "      format: any\n"
            "      json_schema:\n"
            "        type: object\n"
        ),
    ]
    for bad_yaml in bad_yaml_cases:
        with pytest.raises(ContractError) as exc_info:
            load_contract_bytes(bad_yaml.encode("utf-8"))
        assert exc_info.value.exit_code == 2


def test_load_contract_directory_and_mcp_arg_symlink_containment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contract_dir = tmp_path / "pkg"
    contract_dir.mkdir()
    (contract_dir / "SKILL.md").write_text("# Skill\n", encoding="utf-8")
    (contract_dir / "arg_link.py").write_text("print('arg')\n", encoding="utf-8")
    contract_file = contract_dir / "contract.yaml"
    contract_file.write_text(
        """\
contract_version: "0.1"
capability:
  name: pkg-skill
  entrypoint: SKILL.md
scenario:
  id: arg-sym-check
  prompt: "Run"
  mcp_fixture:
    command: python
    args: ["arg_link.py"]
expectations: {}
""",
        encoding="utf-8",
    )

    # 1. Passing a directory instead of a contract file raises ContractError
    with pytest.raises(ContractError, match="not a regular file"):
        load_contract(contract_dir)

    # 2. _verify_arg_containment rejects escaping symlink in scenario.mcp_fixture.args
    import stat as stat_mod
    from types import SimpleNamespace

    outside = tmp_path / "outside_arg.py"
    outside.write_text("print('outside')\n", encoding="utf-8")
    arg_path = contract_dir / "arg_link.py"
    real_lstat = os.lstat
    real_resolve = Path.resolve

    def fake_lstat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> object:
        if Path(path) == arg_path:
            return SimpleNamespace(st_mode=stat_mod.S_IFLNK | 0o777)
        return real_lstat(path)

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == arg_path:
            return outside.resolve()
        return real_resolve(self, strict=strict)

    monkeypatch.setattr(os, "lstat", fake_lstat)
    monkeypatch.setattr(Path, "resolve", fake_resolve)

    with pytest.raises(ContractError, match="escapes contract directory"):
        load_contract(contract_file)
