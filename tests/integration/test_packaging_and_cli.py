"""Integration tests for Arche v0.1 release metadata, CI config, packaging, and CLI."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tarfile
import tomllib
import venv
import zipfile
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_CONTRACT = REPO_ROOT / "examples" / "deploy-python-service" / "contract.yaml"


def _venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def test_release_files_and_pyproject_metadata() -> None:
    license_path = REPO_ROOT / "LICENSE"
    changelog_path = REPO_ROOT / "CHANGELOG.md"
    pyproject_path = REPO_ROOT / "pyproject.toml"

    assert license_path.is_file()
    license_text = license_path.read_text(encoding="utf-8")
    assert "MIT License" in license_text
    assert "Copyright (c) 2026 Arche Contributors" in license_text

    assert changelog_path.is_file()
    changelog_text = changelog_path.read_text(encoding="utf-8")
    assert "[0.1.0]" in changelog_text
    assert "Public Developer Preview" in changelog_text

    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    project = data["project"]
    assert project["name"] == "arche"
    assert project["version"] == "0.1.0"
    assert project["license"] == "MIT"
    assert project["license-files"] == ["LICENSE"]
    assert project["requires-python"] == ">=3.13"
    assert project["scripts"]["arche"] == "arche.cli:main"

    deps = set(project["dependencies"])
    assert {"pyyaml>=6.0.2", "pydantic>=2.0,<3.0", "jsonschema>=4.23"}.issubset(deps)

    assert len(project["keywords"]) >= 3
    classifiers = set(project["classifiers"])
    expected_classifiers = {
        "Development Status :: 3 - Alpha",
        "Intended Audience :: Developers",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.13",
        "Topic :: Software Development :: Testing",
    }
    assert expected_classifiers.issubset(classifiers)

    sdist_include = set(data["tool"]["hatch"]["build"]["targets"]["sdist"]["include"])
    assert {"LICENSE", "CHANGELOG.md", "README.md", "pyproject.toml", "src/"}.issubset(
        sdist_include
    )


def test_github_workflow_configuration() -> None:
    workflow_path = REPO_ROOT / ".github" / "workflows" / "arche-example.yml"
    assert workflow_path.is_file()

    workflow = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    assert isinstance(workflow, dict)
    assert workflow["permissions"] == {"contents": "read"}

    verify_job = workflow["jobs"]["verify"]
    assert verify_job["strategy"]["matrix"]["os"] == ["ubuntu-latest", "windows-latest"]

    steps = verify_job["steps"]
    setup_python_steps = [
        s for s in steps if str(s.get("uses", "")).startswith("actions/setup-python@")
    ]
    assert len(setup_python_steps) == 1
    assert setup_python_steps[0]["with"]["python-version"] == "3.13"

    run_commands = "\n".join(str(s.get("run", "")) for s in steps)
    assert "ruff check src tests examples" in run_commands
    assert "pyright" in run_commands
    assert "pytest -v" in run_commands
    assert "python -m build --outdir .arche-runs/dist" in run_commands
    assert "arche.cli validate examples/deploy-python-service/contract.yaml" in run_commands
    assert "arche.cli run examples/deploy-python-service/contract.yaml" in run_commands
    assert "--adapter fixture" in run_commands

    upload_steps = [
        s for s in steps if str(s.get("uses", "")).startswith("actions/upload-artifact@")
    ]
    assert len(upload_steps) == 1
    upload_paths = str(upload_steps[0]["with"]["path"])
    assert "report.json" in upload_paths
    assert "junit.xml" in upload_paths
    assert "normalized_trace.json" in upload_paths
    assert "raw/" not in upload_paths


def test_docs_and_cli_help_consistency() -> None:
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "pip install ." in readme_text
    assert "LICENSE" in readme_text
    assert "CHANGELOG.md" in readme_text

    for args, expected_tokens in [
        (["--help"], ["validate", "run", "report", "--version"]),
        (["validate", "--help"], ["contract_path", "--json"]),
        (
            ["run", "--help"],
            [
                "--adapter",
                "--approval-mode",
                "--output-dir",
                "--format",
                "--timeout",
                "--keep-workspace",
            ],
        ),
        (["report", "--help"], ["input_path", "--format", "--out"]),
    ]:
        proc = subprocess.run(
            [sys.executable, "-m", "arche.cli", *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        assert proc.returncode == 0
        for token in expected_tokens:
            assert token in proc.stdout


def test_build_sdist_wheel_and_clean_venv_non_editable_cli(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)

    build_cmd = [sys.executable, "-m", "build", "--outdir", str(dist_dir)]
    if importlib.util.find_spec("hatchling") is not None:
        build_cmd.insert(3, "--no-isolation")

    build_proc = subprocess.run(
        build_cmd,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert build_proc.returncode == 0, build_proc.stdout + "\n" + build_proc.stderr

    wheels = list(dist_dir.glob("arche-0.1.0-*.whl"))
    sdists = list(dist_dir.glob("arche-0.1.0.tar.gz"))
    assert len(wheels) == 1
    assert len(sdists) == 1
    wheel_path = wheels[0]
    sdist_path = sdists[0]

    with zipfile.ZipFile(wheel_path) as zf:
        wheel_names = zf.namelist()
        assert any(name.endswith("LICENSE") for name in wheel_names)
        assert "arche/cli.py" in wheel_names
        metadata_names = [n for n in wheel_names if n.endswith(".dist-info/METADATA")]
        assert len(metadata_names) == 1
        metadata_text = zf.read(metadata_names[0]).decode("utf-8")
        assert "Name: arche" in metadata_text
        assert "Version: 0.1.0" in metadata_text
        assert "Requires-Python: >=3.13" in metadata_text

    with tarfile.open(sdist_path, "r:gz") as tf:
        sdist_names = tf.getnames()
        assert "arche-0.1.0/LICENSE" in sdist_names
        assert "arche-0.1.0/CHANGELOG.md" in sdist_names
        assert "arche-0.1.0/README.md" in sdist_names
        assert "arche-0.1.0/pyproject.toml" in sdist_names
        assert "arche-0.1.0/examples/deploy-python-service/contract.yaml" in sdist_names

    # Install built wheel (non-editable) into a fresh venv and run CLI from outside REPO_ROOT
    venv_dir = tmp_path / "clean-venv"
    venv.create(venv_dir, with_pip=True)
    vpy = _venv_python(venv_dir)
    assert vpy.is_file()

    install_proc = subprocess.run(
        [str(vpy), "-m", "pip", "install", "--quiet", str(wheel_path)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert install_proc.returncode == 0, install_proc.stdout + "\n" + install_proc.stderr

    outside_cwd = tmp_path / "outside"
    outside_cwd.mkdir(parents=True, exist_ok=True)

    # Confirm arche resolves from clean-venv site-packages, not REPO_ROOT/src
    loc_proc = subprocess.run(
        [str(vpy), "-c", "import arche; print(arche.__file__)"],
        cwd=outside_cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert loc_proc.returncode == 0
    installed_arche = Path(loc_proc.stdout.strip()).resolve()
    assert installed_arche.is_relative_to(venv_dir.resolve())
    assert not installed_arche.is_relative_to(REPO_ROOT.resolve())

    ver_proc = subprocess.run(
        [str(vpy), "-m", "arche.cli", "--version"],
        cwd=outside_cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert ver_proc.returncode == 0
    assert "0.1.0" in ver_proc.stdout

    val_proc = subprocess.run(
        [str(vpy), "-m", "arche.cli", "validate", str(EXAMPLE_CONTRACT)],
        cwd=outside_cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert val_proc.returncode == 0, val_proc.stderr
    assert "deploy-python-service" in val_proc.stdout

    run_out = tmp_path / "outside-run"
    run_proc = subprocess.run(
        [
            str(vpy),
            "-m",
            "arche.cli",
            "run",
            str(EXAMPLE_CONTRACT),
            "--adapter",
            "fixture",
            "--format",
            "terminal,json,junit",
            "--output-dir",
            str(run_out),
        ],
        cwd=outside_cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert run_proc.returncode == 0, run_proc.stdout + "\n" + run_proc.stderr
    assert "Overall Status : PASSED" in run_proc.stdout
    assert (run_out / "report.json").is_file()
    assert (run_out / "junit.xml").is_file()
    assert (run_out / "normalized_trace.json").is_file()

    recheck_xml = tmp_path / "recheck.xml"
    rep_proc = subprocess.run(
        [
            str(vpy),
            "-m",
            "arche.cli",
            "report",
            str(run_out / "report.json"),
            "--format",
            "junit",
            "--out",
            str(recheck_xml),
        ],
        cwd=outside_cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert rep_proc.returncode == 0, rep_proc.stderr
    assert recheck_xml.read_text(encoding="utf-8") == (run_out / "junit.xml").read_text(
        encoding="utf-8"
    )
