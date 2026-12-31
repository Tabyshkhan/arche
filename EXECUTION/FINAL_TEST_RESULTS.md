# Arche v0.1 — Final Test Results
**Updated:** 2026-12-31 (Release-Readiness Audit of commit `8deb7cd`)
**Historical Baseline Preserved Below:** 2026-12-10 (`dab3a68`)
**Environment:** Windows 11 (`win32`), Python `3.13.17`
**Repository:** `Tabyshkhan/arche` (`master`)

---

## 0. Current Verified Suite (2026-12-31, Commit `8deb7cd`)
After the Dec 13–30 security hardening, packaging, and cross-platform test additions (`90aa4e1` through `8deb7cd`), the full verification suite was re-executed:
| Check | Command | Exit Code | Result |
|---|---|---|---|
| **Linter** | `.\.venv\Scripts\python.exe -m ruff check src tests examples` | `0` | **All checks passed!** |
| **Type Checker** | `.\.venv\Scripts\python.exe -m pyright` | `0` | **0 errors, 0 warnings, 0 informations** |
| **Full Test Suite** | `.\.venv\Scripts\python.exe -m pytest -q -rs` | `0` | **285 passed, 6 skipped** in `153.32s` |
| **Wheel, Sdist & Clean Venv Installs** | `python -m build` + fresh Python 3.13 venvs (`pip install <wheel>`, `pip install arche-0.1.0.tar.gz`, `pip install .`) + `pip check` + `validate` + `run --adapter fixture` | `0` | Wheel + sdist built; `pip check` clean across all 3 install modes; outside-repo imports resolve in `site-packages`; sdist-installed CLI passed `validate` & full fixture run (`a486a6f22a884bf28de71765cdc44ac9`, `18/18` assertions) using repo-checkout contract |

### Current Expected Skips (`6` Total on Unprivileged Windows Without `gemini` CLI)
1. `tests/integration/test_runner_and_cli.py:463` (`OS does not permit unprivileged symlink creation`; mocked equivalent passes).
2. `tests/unit/test_contract_loader.py:609` (`OS does not permit unprivileged symlink creation`; mocked equivalent passes).
3. `tests/unit/test_contract_loader.py:776` (`OS does not permit unprivileged symlink creation`; mocked equivalent passes).
4. `tests/unit/test_foundation_models.py:322` (`OS does not permit unprivileged symlink creation`; mocked equivalent passes).
5. `tests/unit/test_snapshot.py:102` (`OS does not permit unprivileged symlink creation`; mocked equivalent passes).
6. `tests/unit/test_gemini_cli_adapter.py:389` (`gemini CLI binary or live auth credentials are not available`; 12 offline unit/mocked-subprocess tests pass).

---

## 1. Historical Milestone Baseline (2026-12-10, Commit `dab3a68`)
**Date:** 2026-12-10
**Environment:** Windows 11 (`win32`), Python `3.13.17`, `uv 0.13.12`, `pip 26.2.2`
**Repository:** `<workspace>` (`arche`)
### Automated Verification Runs (Historical 2026-12-10)
| Check | Command | Exit Code | Result |
|---|---|---|---|
| **Full Test Suite** | `.\.venv\Scripts\python.exe -m pytest -v` | `0` | **133 passed, 5 skipped** in `76.04s` |
| **Linter** | `.\.venv\Scripts\ruff.exe check src tests examples` | `0` | **All checks passed!** |
| **Type Checker** | `.\.venv\Scripts\python.exe -m pyright` | `0` | **0 errors, 0 warnings, 0 informations** |
| **Clean-Env Install & Quickstart** | Fresh `python -m venv` + `pip install .` + `validate` + `run --adapter fixture` + `report --format junit` | `0` | `18/18` assertions passed (`run_rc=0`, `rep_rc=0`) |
| **Secret & Path Scan** | Regex scan across all 90 committable files (`git ls-files --cached --others --exclude-standard`) | `0` | **0 real secrets** (50 synthetic test fixtures in `tests/`, 1 historical path note in `EXECUTION/DAILY_LOG.md`) |
---

## 2. Test Suite Breakdown (`133 passed, 5 skipped`)

### Integration Suites
- `tests/integration/test_deploy_example.py`: Contract validation & rejection (`exit 2`), end-to-end `deploy-python-service` execution, Terminal/JSON/JUnit parity, `arche report` re-render, activation/tool/argument/ordering/budget/artifact/telemetry/timeout failure regressions, secret non-leakage, and 3/3 CLI reproducibility.
- `tests/integration/test_runner_and_cli.py`: CLI `validate`/`run`/`report` exit codes (`0`, `1`, `2`, `3`), missing `gemini` binary (`exit 3`), workspace cleanup & `--keep-workspace`, external symlink rejection (`1` OS symlink test skipped, mocked equivalent passed), and `python -m arche` execution.

### Unit Suites
- `tests/unit/test_contract_loader.py`: `StrictYamlLoader` (YAML 1.2 booleans, no sexagesimal, duplicate keys, UTF-8), schema validation, contradictory rules, path traversal (`1` OS symlink test skipped, mocked equivalent passed).
- `tests/unit/test_foundation_models.py`: Package exports, error exit codes, secret redaction, process-tree termination, workspace target resolution (`1` OS symlink test skipped, mocked equivalent passed), trace & report models.
- `tests/unit/test_trace_ingest.py` & `tests/unit/test_trace_normalizer.py`: Multiline OTel `raw_decode`, corrupt/truncated recovery, ADR-004 ordinal correlation, fallback ordering, 4-state epistemic evidence classification.
- `tests/unit/test_snapshot.py`: Pre/post SHA-256 snapshots, missing pre-snapshot `unknown` semantics (`1` OS symlink test skipped, mocked equivalent passed).
- `tests/unit/test_fixture_adapter.py`: Canned, recorded-stream, live stdio JSON-RPC 2.0 MCP execution, path escape, and timeout tree termination.
- `tests/unit/test_gemini_cli_adapter.py`: 7 unit/mocked-subprocess tests passed (approval modes, missing binary, Windows `.cmd`/`.exe` shim resolution, MCP symlink rejection, isolated `GEMINI_CLI_HOME`, timeout tree kill, secret redaction); `test_live_gemini_cli_smoke` skipped (`1` expected skip).
- `tests/unit/test_evaluator_assertions.py` & `tests/unit/test_evaluator_artifacts.py`: All 6 deterministic assertion categories, 5-state precedence, disk artifact formats & JSON Schema, traversal/symlink guards.
- `tests/unit/test_reports.py`: Terminal, JSON, and JUnit XML rendering, `inconclusive` -> `<failure type="Inconclusive">`, redaction.
- `tests/unit/test_challenger_regressions.py`: 4 adversarial regression tests passed (grandchild process-tree kill, MCP cleanup on invalid plan, JUnit XML control-char stripping, CLI stderr secret redaction).

---

## 3. Expected Skips (`5` Total)

1. `tests/unit/test_contract_loader.py` (OS symlink creation requires Developer Mode / elevated privilege on Windows; mocked equivalent passes).
2. `tests/unit/test_foundation_models.py::test_resolve_workspace_target_symlinks_os` (same Windows symlink privilege constraint; mocked equivalent passes).
3. `tests/unit/test_snapshot.py::test_snapshot_symlinks_os` (same Windows symlink privilege constraint; mocked equivalent passes).
4. `tests/integration/test_runner_and_cli.py::test_runner_rejects_external_symlink_in_fixture_dir` (same Windows symlink privilege constraint; mocked equivalent passes).
5. `tests/unit/test_gemini_cli_adapter.py::test_live_gemini_cli_smoke` (`@google/gemini-cli` and `GEMINI_API_KEY` not installed on this machine).
