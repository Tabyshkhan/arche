# Arche v0.1.0 — Final Release-Readiness Audit

**Audit Date:** 2026-12-31
**Audited Baseline Commit:** `8deb7cd9124b21a5dd1db562b0d01e4ef4a88e79` (`8deb7cd`, `master` == `origin/master`)
**Target Release:** `0.1.0` (Public Developer Preview)
**Audit Environment:** Windows 11 (`win32`), Python `3.13.17` (`D:\Tabyshh\tools\python\3.13\python.exe`), `.venv` (`arche 0.1.0`)

---

## 1. Executive Assessment

Arche `v0.1.0` is a well-structured, locally verified, contract-driven verification engine for AI-agent capabilities (`SKILL.md` and MCP stdio workflows). Across all 12 core subsystems, the deterministic offline pipeline—strict YAML contract validation (`StrictYamlLoader` + Pydantic v2), disposable `arche_run_*` workspace staging, `FixtureAdapter` stdio JSON-RPC 2.0 execution, `stream-json` + multi-line OTel `raw_decode` normalization, 4-state epistemic evidence tagging (`observed`, `absent`, `redacted`, `unknown`), 5-state deterministic evaluation (`passed`, `failed`, `inconclusive`, `error`, `skipped`), Terminal/JSON/JUnit reporting, and clean-environment wheel/sdist packaging—executes reliably with zero unhandled tracebacks on tested failure paths.

At the same time, this audit distinguishes **verified facts** from **unverified areas** and **engineering judgments**:
- `GeminiCliAdapter` is **mock-verified only** (`test_live_gemini_cli_smoke` skipped locally because `@google/gemini-cli` and live API credentials are absent).
- Disposable workspaces provide **filesystem staging isolation only**—not OS, process, privilege, or network sandboxing.
- Remote GitHub Actions run #4 on commit `8deb7cd` was confirmed successful by the repository owner, but Antigravity could **not** independently retrieve its remote logs (`gh` CLI is absent and the unauthenticated GitHub REST API returned `HTTP 404` for `Tabyshkhan/arche`), and `ubuntu-latest` was not executed locally.
- Several `EXECUTION/` records contained stale Dec 10 test counts (`133 passed, 5 skipped`) relative to `8deb7cd` (`285 passed, 6 skipped`), which were updated non-destructively during this audit alongside `.venv` activation clarity in `README.md` and `docs/quickstart.md`.

**Final Recommendation:** **B. READY WITH DOCUMENTED LIMITATIONS** — Arche `v0.1.0` is suitable for a **Public Developer Preview** once its experimental/mock-verified Gemini CLI status, non-sandbox threat boundary, and best-effort redaction limits remain prominently disclosed, and external launch/publishing sign-off is completed.

---

## 2. Repository Integrity

### Verified Facts
- **Branch & Remote Sync:** `master` at `8deb7cd9124b21a5dd1db562b0d01e4ef4a88e79` matched `origin/master` (`https://github.com/Tabyshkhan/arche.git`) with a clean working tree prior to audit edits.
- **Recent History (`dab3a68..8deb7cd`):**
  - `dab3a68`: Initial Arche v0.1 engine, CLI, tests, CI, docs.
  - `90aa4e1`, `e090122`, `a956888`, `d060b50`: Security redaction, contract/CLI/runner path guards, adapter symlink/stderr hardening, evaluator snippet redaction.
  - `15a7bad`: MIT `LICENSE`, `CHANGELOG.md`, packaging metadata, `.github/workflows/arche-example.yml`, `tests/integration/test_packaging_and_cli.py`.
  - `aa23fc7`, `d5d3dc7`, `8deb7cd`: Windows `rpds-py<2026.12` constraint, fixture plan containment hardening, shebang fix in `mock_mcp.py`, cross-platform adapter test fixes.
- **Version Consistency (`0.1.0`):** Consistent across `pyproject.toml`, `src/arche/__init__.py`, `CHANGELOG.md`, `README.md`, `docs/`, `examples/deploy-python-service/contract.yaml`, `examples/deploy-python-service/mock_mcp.py`, and `examples/deploy-python-service/fixtures/python-service/pyproject.toml`.
- **License:** MIT `LICENSE` (`Copyright (c) 2026 Arche Contributors`) matches `pyproject.toml` (`license = "MIT"`, `license-files = ["LICENSE"]`).
- **Gitignored Artifacts:** `.arche-runs/` is listed in `.gitignore`. Locally, `.arche-runs/release-smoke/` existed as an ignored untracked directory from a prior Dec 27 smoke run (`report.json`, `junit.xml`, `normalized_trace.json`, `raw/`).
- **Tracked Secret & Path Scan:** A regex scan across all tracked files (`git ls-files`) found **0** machine-specific user paths (`C:\Users\...`, `D:\Tabyshh`, `Tabish`) and **0** real secrets (all provider-pattern matches were synthetic fixtures in `tests/`, plus the benign hyphenated word `sk-complexity-dependent` in `ANTIGRAVITY_WORKFLOW.md`).
- **Historical vs. Authoritative Docs:**
  - *Authoritative user/release docs:* `README.md`, `CHANGELOG.md`, `LICENSE`, `pyproject.toml`, `docs/*.md`, `.github/workflows/arche-example.yml`.
  - *Historical planning/spec/milestone records (Dec 1–10):* `PRODUCT_BRIEF.md`, `ROADMAP.md`, `DECISIONS/`, `RESEARCH/`, `SPEC/` (note: no root `SPEC.md` exists; specs live in `SPEC/`), `EXECUTION/MASTER_PLAN.md`, `EXECUTION/MVP_ACCEPTANCE.md`, `EXECUTION/DECISION_LOG.md`, `EXECUTION/DAILY_LOG.md`, `EXECUTION/RISK_REGISTER.md`, `EXECUTION/FEATURE_COMPLETENESS_MATRIX.md`, `EXECUTION/FINAL_IMPLEMENTATION_AUDIT.md`.

---

## 3. Installation and Packaging Results

All packaging checks were executed on 2026-12-31 in clean temporary directories (`%TEMP%\arche_audit_*` and `$env:TEMP\arche-sdist-run`) using fresh Python `3.13.17` virtual environments outside the repository working directory:

### A. Build & Artifact Inspection

| Check | Command / Action | Observed Result |
|---|---|---|
| **Build sdist + wheel** | `python -m build` (`.\.venv\Scripts\python.exe -m build --outdir <tmp>\dist`) | **PASS** (`arche-0.1.0-py3-none-any.whl` 84,292 B; `arche-0.1.0.tar.gz` 153,024 B). Note: `--no-isolation` fails if `hatchling` is not pre-installed in `.venv`; standard isolated `python -m build` succeeds cleanly. |
| **Wheel Contents & Metadata** | Inspected zip entries, `METADATA`, `entry_points.txt` | **PASS** — Includes `arche/` package (`__init__.py`, `__main__.py`, `cli.py`, submodules), `arche-0.1.0.dist-info/licenses/LICENSE`, `Metadata-Version: 2.5`, `Name: arche`, `Version: 0.1.0`, `Requires-Python: >=3.13`, `License-Expression: MIT`, `Requires-Dist` (`jsonschema>=4.23`, `pydantic<3.0,>=2.0`, `pyyaml>=6.0.2`, `rpds-py<2026.12; sys_platform == 'win32'`), and `[console_scripts] arche = arche.cli:main`. |
| **Sdist Contents** | Inspected `.tar.gz` entries | **PASS** — 68 entries including `src/`, `examples/deploy-python-service/`, `tests/`, `docs/`, `.github/workflows/arche-example.yml`, `LICENSE`, `CHANGELOG.md`, `README.md`, `pyproject.toml`. |

### B. Installation Modes & Clean-Environment Verification

| Mode | Command / Action | Observed Result |
|---|---|---|
| **1. Wheel Installation** | Fresh `python -m venv`, `pip install <wheel>`, `pip check`, outside-repo import, `--version` | **PASS** — `pip check` exited `0` (`No broken requirements found.`); `arche.__file__` resolved inside the fresh venv's `site-packages\arche\__init__.py`; `python -m arche.cli --version`, `python -m arche --version`, and `Scripts\arche.exe --version` all printed `arche 0.1.0` (exit `0`). |
| **2. Direct Sdist Installation** | Fresh Python 3.13 `venv`, `pip install arche-0.1.0.tar.gz`, `pip check`, outside-repo import, `--version`, `validate` | **PASS** — `pip check` passed (no broken requirements); `python -m arche.cli --version` returned `arche 0.1.0`; importing `arche` outside the repository resolved inside the fresh environment's `site-packages`; contract validation succeeded for `deploy-python-service / deploy-staging-happy-path`. |
| **3. Non-Editable Repo Installation** | Fresh `python -m venv`, `pip install .`, `pip check`, `validate`, `run` | **PASS** — `pip check` exited `0`; `validate` and `run --adapter fixture --format terminal,json,junit` on `examples/deploy-python-service/contract.yaml` both exited `0` (`passed=18 failed=0 inconclusive=0 error=0 skipped=0`). |

### C. Full Fixture Execution Using the Sdist-Installed Environment

Executed using the Python interpreter from the fresh Python 3.13 environment that installed Arche directly from `arche-0.1.0.tar.gz`:

```powershell
python -m arche.cli run "D:\Tabyshh\arche\examples\deploy-python-service\contract.yaml" --adapter fixture --format terminal,json,junit --output-dir "$env:TEMP\arche-sdist-run"
```

- **Overall Status:** `PASSED`
- **Run ID:** `a486a6f22a884bf28de71765cdc44ac9`
- **Adapter:** `fixture`
- **Assertions:** `18` passed, `0` failed, `0` inconclusive, `0` errors, `0` skipped
- **Evidence Sources:** `stream_json`, `otel`, and `workspace_fs` captured completely
- **Evidence Categories:** `activation`, `tool_invocation`, `tool_result`, `token_usage`, `approval_event`, and `artifact_event` complete
- **Artifact Validation:** `dist/deploy-manifest.json` passed existence and content validation

**Packaging Qualification:**
- `examples/` is shipped in the repository checkout and `sdist`, not inside the installed `wheel` `site-packages` tree (`packages = ["src/arche"]`), which matches standard Python packaging and `README.md` quickstart usage.
- In the sdist verification run above (`a486a6f22a884bf28de71765cdc44ac9`), the installed `arche` package and CLI came from the `arche-0.1.0.tar.gz` sdist installation, **but the contract file was referenced from the repository checkout (`D:\Tabyshh\arche\examples\deploy-python-service\contract.yaml`)**. This does **not** verify running an example extracted directly from the sdist archive.

---

## 4. CLI and Developer Experience Results

Tested directly via CLI (`python -m arche.cli`, `python -m arche`, and `arche.exe`):

| Scenario | Command / Input | Exit Code | Observed Result |
|---|---|---|---|
| Version | `--version` | `0` | `arche 0.1.0` |
| Validate (valid, text) | `validate examples/deploy-python-service/contract.yaml` | `0` | `Valid contract: deploy-python-service / deploy-staging-happy-path (sha256:22bfda31583e)` |
| Validate (valid, JSON) | `validate examples/deploy-python-service/contract.yaml --json` | `0` | Valid JSON with `valid: true`, `contract_digest`, `capability_name`, `scenario_id` |
| Validate (missing file) | `validate does_not_exist.yaml` | `2` | Clean stderr error, no traceback |
| Validate (unknown/missing fields) | `validate <bad.yaml>` | `2` | Actionable field errors (`capability`, `scenario`, `expectations`, `unknown_field`), no traceback |
| Run example + retry env | `ARCHE_MOCK_BUILD_FAIL=once` + `run ... --adapter fixture --format terminal,json,junit` | `0` | `passed=18`, `build_artifact` retried cleanly (`count 2`), `report.json`, `junit.xml`, `normalized_trace.json`, `raw/` written |
| Report re-render | `report <report.json> --format junit --out <recheck.xml>` | `0` | Matches `junit.xml` generated by `run` |
| Report missing file | `report missing.json` | `3` | Clean `Error: Report file not found...`, no traceback |
| Failed assertion | `run` with `activation.mode: prohibited` | `1` | `Overall Status : FAILED` (`activation.prohibited` `[FAIL]`) |
| Missing `gemini` binary | `run ... --adapter gemini` (with scrubbed `PATH`) | `3` | `Overall Status : ERROR`, `Gemini CLI binary 'gemini' not found on PATH...`, no traceback |
| Disallowed `--approval-mode yolo` | `run ... --approval-mode yolo` | `2` | `argparse` invalid choice error |
| Invalid `--approval-mode` on fixture | `run ... --approval-mode auto_edit` | `2` | `Error: --approval-mode is only valid with '--adapter gemini'.` |
| Invalid `--timeout` / `--format` | `--timeout 0`, `--format xml` | `2` | Clean CLI usage errors |

**Developer Experience Findings:**
- `README.md` and `docs/quickstart.md` instructed users to create `.venv` and install into it, then immediately showed `python -m arche.cli validate ...` without reminding users to activate `.venv` (or prefix `.venv\Scripts\python.exe` / `.venv/bin/python`). This was clarified in both files.
- `README.md` Prerequisites now explicitly notes that `--adapter gemini` is experimental / mock-verified in `v0.1.0`.

---

## 5. Security Review

### Verified Protections (`src/arche/`)
- **Path Traversal & Symlink Containment:**
  - `normalize_contract_relpath` (`src/arche/contracts/models.py`) rejects empty strings, NUL bytes, absolute paths, UNC prefixes, Windows drive/drive-relative prefixes, `..` segments, and `.`-only paths.
  - `load_contract`, `runner._stage_fixture_tree`, `runner._verify_no_external_symlinks`, `runner.run_contract` (`capability.name` containment), `adapters/fixture.py`, `adapters/gemini_cli.py`, `trace/snapshot.py`, and `evaluator/artifacts.py` all perform component-wise `os.lstat` + `Path.resolve(...).is_relative_to(...)` checks against `contract_dir` or `workspace_root`.
  - External and broken-external symlinks fail `artifacts[i].existence` with `symlink_violation=True` regardless of `must_exist`.
- **Subprocess Execution, Timeouts & Output Limits:**
  - `terminate_process_tree` (`src/arche/adapters/base.py`) terminates process trees (`taskkill /T /F /PID` on Windows with `CREATE_NEW_PROCESS_GROUP`; `os.killpg` `SIGTERM` -> `SIGKILL` on POSIX with `start_new_session=True`). Verified with grandchild-process regression tests (`tests/unit/test_challenger_regressions.py`).
  - `FixtureAdapter._run_live_mcp` drains stderr on a daemon thread capped at `1 MiB` (`_MAX_STDERR_BYTES = 1048576`) with truncation notice, and cleans up child processes in `finally` even on invalid `ARCHE_FIXTURE_PLAN`.
  - Size limits enforced: `MAX_CONTRACT_BYTES = 5 MiB`, `MAX_ARTIFACT_BYTES = 10 MiB`, runner stderr excerpt read limit `4 KiB` redacted before slicing to 300 chars, artifact error snippet redacted over a `64 KiB` window before slicing to 200 chars without splitting `[REDACTED]`.
- **Secret Redaction & Sanitization:**
  - `src/arche/redaction.py` applies idempotent regex patterns (PEM blocks/headers, URL `user:pass@`, `AIza...`, `sk-...`, `sk-ant-...`, `ghp_/gho_/ghu_/ghs_/ghr_/github_pat_...`, `ya29.`, `npm_`, `AKIA...`, `xox...`, `Bearer ...`, inline `KEY=secret`/`KEY: secret`) and recursive `SENSITIVE_KEY_NAMES` masking across normalized traces, evaluation assertions, artifact error messages, runner errors, and all 3 report renderers.
  - `cli.py`, `runner.py`, `terminal.py`, and `junit.py` strip ANSI CSI/OSC sequences and C0/DEL / XML-illegal control characters.
- **Gemini CLI Hardening:**
  - `GEMINI_CLI_HOME` isolated per run in a temporary directory (`arche_gemini_home_*`, cleaned in `finally`), leaving user `~/.gemini/` untouched.
  - `GEMINI_TELEMETRY_LOG_PROMPTS=false` forced in subprocess env.
  - `--approval-mode yolo` rejected in CLI and `GeminiCliAdapter.__init__`; Windows `icacls` sandbox (`--sandbox windows-native`) is never invoked.

### What Arche Does NOT Protect Against (Verified Threat-Boundary Limits)
1. **No OS, Process, Privilege, or Network Sandbox:** Subprocesses spawned by `scenario.mcp_fixture` or `gemini` inherit the OS user's privileges, filesystem access outside the temp workspace, network access, and parent `os.environ`. Untrusted contracts, `SKILL.md` files, or `mcp_fixture` scripts **must** be executed inside an external container, VM, or ephemeral CI runner.
2. **Unsanitized `raw/` Logs:** `<output-dir>/raw/` (`stream_json.jsonl`, `telemetry.log`, `stderr.txt`) stores raw host output verbatim and may contain secrets or tool outputs.
3. **Best-Effort Redaction Only:** Regex and key-name matching cannot prevent leakage of novel or unpatterned secret formats in normalized outputs.
4. **Windows `.cmd`/`.bat` Shim Argument Parsing:** When `GeminiCliAdapter` invokes `.cmd`/`.bat` shims via `["cmd.exe", "/c", resolved_path, ...]`, `cmd.exe` interprets shell metacharacters in CLI arguments (inherent to Windows batch wrappers).
5. **Trusted Contract `mcp_fixture` Flexibility:** Bare `mcp_fixture.command` names resolve via `PATH`, and flag-prefixed `args` (`-*`) are passed through as flags (appropriate for trusted contract definitions, not untrusted contracts).

All critical boundaries (staging-only workspace, no OS/network sandbox, host user privileges, best-effort redaction, unsanitized `raw/` logs) are accurately documented in `README.md` and `docs/gemini-cli-and-security.md`.

---

## 6. Test and CI Results

### Local Verification Suite (Executed After Final Audit Edits)
See exact post-edit outputs recorded after our edits:
- `ruff check src tests examples`: exit `0` (`All checks passed!`)
- `pyright`: exit `0` (`0 errors, 0 warnings, 0 informations`)
- `pytest -q -rs`: exit `0` (`285 passed, 6 skipped`)

### Skipped Tests Analysis (`6` total on Windows)
1–5. **OS Symlink Creation Skips (`5` tests):**
   - `tests/integration/test_runner_and_cli.py:463`
   - `tests/unit/test_contract_loader.py:609`
   - `tests/unit/test_contract_loader.py:776`
   - `tests/unit/test_foundation_models.py:322`
   - `tests/unit/test_snapshot.py:102`
   - *Reason:* Unprivileged Windows lacks `SeCreateSymbolicLinkPrivilege` / Developer Mode. Each has a corresponding mocked `os.lstat`/`Path.resolve` test in the suite that passes.
6. **Live Gemini CLI Smoke (`1` test):**
   - `tests/unit/test_gemini_cli_adapter.py:389` (`test_live_gemini_cli_smoke`)
   - *Reason:* `gemini` binary and live auth credentials (`GEMINI_API_KEY` / `GOOGLE_API_KEY` / `~/.gemini/oauth_creds.json`) are not configured locally. Offline `GeminiCliAdapter` behavior is covered by 12 unit/mocked-subprocess tests passing on Windows (1 test in `test_gemini_cli_adapter.py` is Windows `.cmd` shim specific and skips on non-Windows).

### CI Workflow Audit (`.github/workflows/arche-example.yml`)
- **Verified locally in workflow file & `test_github_workflow_configuration`:**
  - `permissions: contents: read`
  - Matrix: `[ubuntu-latest, windows-latest]` on Python `"3.13"`
  - Steps: `pip install -e ".[dev]"`, `ruff check src tests examples`, `pyright`, `pytest -v`, `python -m build --outdir .arche-runs/dist`, wheel install + `--version`, `validate`, `run --adapter fixture --format terminal,json,junit --output-dir .arche-runs/ci`, and artifact upload of `report.json`, `junit.xml`, `normalized_trace.json` only (excluding `raw/`).
- **Owner-Confirmed vs. Independently Retrieved Remote State:**
  - The repository owner confirmed that GitHub Actions run #4 on commit `8deb7cd` completed successfully.
  - Antigravity could **not** independently retrieve remote run #4 logs or verify `ubuntu-latest` execution in this session (`gh` CLI absent; unauthenticated API `https://api.github.com/repos/Tabyshkhan/arche/actions/runs` returned `HTTP 404`).

---

## 7. Documentation Review

- **User-Facing Docs (`README.md`, `CHANGELOG.md`, `LICENSE`, `docs/quickstart.md`, `docs/contract-reference.md`, `docs/trace-and-evidence-model.md`, `docs/gemini-cli-and-security.md`):**
  - Accurate against implemented CLI flags, schema models, 11 trace event types, 4-state evidence model, 5-state evaluator, exit codes, and security limitations.
  - `CHANGELOG.md` accurately lists v0.1.0 additions and known limitations.
- **Stale / Historical Docs Identified:**
  - `EXECUTION/FINAL_TEST_RESULTS.md` and `EXECUTION/KNOWN_LIMITATIONS.md` previously cited the Dec 10 (`dab3a68`) counts (`133 passed, 5 skipped`, `4` symlink skips, `7` Gemini adapter tests, and pending GitHub repo creation). Both have been updated with a clearly dated `2026-12-31` section while preserving the historical Dec 10 baseline.
  - `EXECUTION/FINAL_IMPLEMENTATION_AUDIT.md`, `EXECUTION/MVP_ACCEPTANCE.md` (unchecked Dec 5 checklist), `EXECUTION/MASTER_PLAN.md`, `EXECUTION/DAILY_LOG.md`, `EXECUTION/DECISION_LOG.md`, `EXECUTION/RISK_REGISTER.md`, `ROADMAP.md`, `PRODUCT_BRIEF.md`, `SPEC/*`, and `RESEARCH/*` are preserved untouched as historical milestone/planning/spec records (note minor drift in `SPEC/CONTRACT_SCHEMA.md` §H.2 example vs. final `examples/deploy-python-service/contract.yaml`, and 3 vs. 4 runtime deps in `EXECUTION/FINAL_IMPLEMENTATION_AUDIT.md` after Windows `rpds-py` constraint was added in `aa23fc7`).

---

## 8. Issues Discovered

1. **Stale Test Counts & Repo Status in `EXECUTION/FINAL_TEST_RESULTS.md` and `EXECUTION/KNOWN_LIMITATIONS.md` (Medium — Fixed):** Reported `133 passed, 5 skipped` instead of `285 passed, 6 skipped`, `4` symlink skips instead of `5`, `7` Gemini adapter tests instead of `12` passing offline (`13` total), and listed GitHub repository/CI creation as unstarted.
2. **Missing `.venv` Activation Note Before Quickstart Commands in `README.md` and `docs/quickstart.md` (Low — Fixed):** Users creating `.venv` via copy-paste without activating it would hit `No module named arche` on `python -m arche.cli`.
3. **Experimental Gemini Status Visibility in `README.md` Prerequisites (Low — Fixed):** Added explicit `(experimental / mock-verified in v0.1.0)` note alongside `--adapter gemini` in `README.md`.
4. **Unverified Live Gemini CLI & Unretrieved Remote CI Logs (Disclosed Limitation):** No live `@google/gemini-cli` execution or `ubuntu-latest` local execution was possible on this machine; GitHub Actions run #4 on `8deb7cd` was confirmed successful by the repository owner, though Antigravity could not independently retrieve its remote logs.

---

## 9. Corrections Implemented

1. [README.md](file:///D:/Tabyshh/arche/README.md): Clarified experimental/mock-verified status of `--adapter gemini` in Prerequisites and added `.venv` activation / `.venv\Scripts\python.exe` guidance before Quickstart commands.
2. [docs/quickstart.md](file:///D:/Tabyshh/arche/docs/quickstart.md): Added `.venv` activation / interpreter path note before Section 3 validation commands.
3. [EXECUTION/FINAL_TEST_RESULTS.md](file:///D:/Tabyshh/arche/EXECUTION/FINAL_TEST_RESULTS.md): Added `2026-12-31` verified `8deb7cd` results (`285 passed, 6 skipped`, 6 explicit skip locations, `ruff`, `pyright`, clean packaging) while preserving the Dec 10 milestone section clearly labeled as historical.
4. [EXECUTION/KNOWN_LIMITATIONS.md](file:///D:/Tabyshh/arche/EXECUTION/KNOWN_LIMITATIONS.md): Updated `8deb7cd` test/skip/adapter counts and updated §3 GitHub repo/CI status while preserving historical notes.

---

## 10. Remaining Limitations

1. `GeminiCliAdapter` is verified via 12 offline unit/mocked-subprocess tests on Windows; live end-to-end `@google/gemini-cli` behavior remains unverified in this release.
2. Disposable `arche_run_*` workspaces provide filesystem staging isolation only (no OS, process, privilege, or network sandbox).
3. `<output-dir>/raw/` logs are unsanitized; normalized redaction is best-effort regex and key matching only.
4. ADR-004 cross-source correlation leaves unmatched OTel `gemini_cli.tool_call` events uncorrelated when OTel omits `tool_call_id`.
5. On unprivileged Windows, 5 OS-level symlink creation tests skip (mocked equivalents pass).
6. Single-host (`fixture`, `gemini`), single-scenario-per-contract v0.1 scope (`arche compare` and multi-case suites deferred).

---

## 11. Unverified Areas

- **Live `@google/gemini-cli` End-to-End Execution:** Not run locally (`gemini` binary and API credentials absent).
- **Linux (`ubuntu-latest`) Execution:** Not run locally in this Windows-only workspace.
- **GitHub Actions Remote Run #4 Logs (`Tabyshkhan/arche`):** The repository owner confirmed run #4 on `8deb7cd` completed successfully, but Antigravity could not independently retrieve the remote logs without `gh` CLI / GitHub authentication (`HTTP 404`).
- **Example Execution Extracted Directly From the Sdist:** The sdist-installed environment executed `examples/deploy-python-service/contract.yaml` from the repository checkout, not from an extracted `.tar.gz` copy.
- **PyPI Publication & `twine check`:** Not executed; package publishing was out of scope for this audit.

---

## 12. Final Acceptance Matrix

| Area | Assessment | Evidence & Notes |
|---|---|---|
| **Core engine** | **PASS** | `runner.py` workspace lifecycle, digests, snapshots, error mapping (`0`/`1`/`2`/`3`), `finally:` cleanup verified. |
| **Contract validation** | **PASS** | `StrictYamlLoader` + Pydantic v2 `extra="forbid"`, contradiction/regex/schema checks, relative path & symlink guards verified. |
| **Adapters** | **PASS WITH LIMITATIONS** | `FixtureAdapter` (canned/recorded/live stdio MCP) fully verified; `GeminiCliAdapter` offline/mock-verified only (live smoke skipped). |
| **Trace model** | **PASS WITH LIMITATIONS** | `NormalizedTrace` v0.1, 11 event types, `stream-json` + OTel `raw_decode`, 4-state epistemics verified; ADR-004 OTel correlation remains provisional without `tool_call_id`. |
| **Evaluator** | **PASS** | 5-state evaluator across all 6 assertion categories verified with strict precedence and incomplete-telemetry safety. |
| **Reports** | **PASS** | Terminal, JSON, and JUnit XML parity + `arche report` re-render + control-char stripping verified. |
| **Artifacts** | **PASS WITH LIMITATIONS** | Disk format/schema/containment checks verified; 5 OS symlink tests skipped on unprivileged Windows (mocked equivalents pass). |
| **CLI** | **PASS** | `validate`, `run`, `report`, `--version`, `python -m arche`, `arche.exe`, and all exit codes (`0`, `1`, `2`, `3`) verified. |
| **Packaging** | **PASS WITH LIMITATIONS** | Wheel build/install, direct `arche-0.1.0.tar.gz` sdist install (`pip check`, outside-repo import inside `site-packages`, `--version`, `validate`, and full fixture run `a486a6f22a884bf28de71765cdc44ac9` with 18/18 assertions, complete evidence sources/categories, and manifest validation), and non-editable `pip install .` all verified; sdist fixture run referenced the contract from the repository checkout rather than an sdist-extracted example. |
| **Security** | **PASS WITH LIMITATIONS** | Path/symlink guards, size caps, process-tree kill, redact-before-slice, and honest non-sandbox disclosures verified; no OS/network sandbox by design. |
| **Documentation** | **PASS WITH LIMITATIONS** | User docs & updated `EXECUTION/` status docs consistent and accurate; historical Dec 1–10 `SPEC/`/`EXECUTION/` records retained with minor historical drift. |
| **CI** | **PASS WITH LIMITATIONS** | `.github/workflows/arche-example.yml` validated and all local checks pass on Windows; owner confirmed GitHub Actions run #4 on `8deb7cd` completed successfully, while Antigravity could not independently retrieve remote logs or run `ubuntu-latest` locally. |

---

## 13. Release Blockers

- **Software Repository Blockers:** **None.** No P0/P1 code, packaging, CLI, or security-disclosure defects remain in the codebase for a Public Developer Preview.
- **Pre-Launch / External Actions (Outside Codebase Scope):**
  1. Product Owner verification of branch protection settings (GitHub Actions run #4 on `8deb7cd` was confirmed successful by the owner, though remote logs were not independently retrieved by Antigravity).
  2. Product Owner sign-off on any external launch assets (website, demo, release announcement, GitHub tag/release or PyPI distribution).

---

## 14. Recommended Next Actions

1. Review the small documentation/status diff (`README.md`, `docs/quickstart.md`, `EXECUTION/FINAL_TEST_RESULTS.md`, `EXECUTION/KNOWN_LIMITATIONS.md`, and this report), commit, and push when ready.
2. Confirm branch protection settings and archive/verify CI logs for `Verify (ubuntu-latest)` and `Verify (windows-latest)` on the release commit (owner already confirmed run #4 on `8deb7cd` succeeded).
3. Optionally run a bounded 3-trial live smoke test with `@google/gemini-cli` + `GEMINI_API_KEY` inside a container or ephemeral runner if you wish to upgrade `GeminiCliAdapter` from mock-verified to live-smoke-verified before tagging `v0.1.0`.
4. Tag `v0.1.0` and attach the built wheel/sdist to the GitHub Release (or publish if approved) with the documented developer-preview limitations intact.

---

## Final Decision

**B. READY WITH DOCUMENTED LIMITATIONS**

Arche `v0.1.0` passes all local static checks (`ruff`, `pyright`), all 285 executed automated tests (6 expected environment skips), wheel/sdist/repo non-editable clean-environment packaging checks, and full deterministic fixture verification from the sdist-installed CLI (using the repository-checkout contract). It deserves release as a **Public Developer Preview** rather than an unqualified general release because `GeminiCliAdapter` is mock-verified only, disposable workspaces provide filesystem staging rather than OS/network sandboxing, raw logs remain unsanitized with best-effort redaction, and remote GitHub Actions run #4 logs (though owner-confirmed successful on `8deb7cd`) plus local `ubuntu-latest` execution were not independently retrieved/verified in this session—all of which are explicitly disclosed in user documentation.
