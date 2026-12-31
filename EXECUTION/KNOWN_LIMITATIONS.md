# Arche v0.1 — Known Limitations, Bugs, and Unfinished Work
**Updated:** 2026-12-31 (Historical baseline: 2026-12-10)
**Release:** `v0.1.0` Public Developer Preview

---

## 1. Known Bugs
- **None open** in the verified v0.1 codebase at `8deb7cd` (`285 passed, 6 skipped`, `ruff` 0 errors, `pyright` 0 errors; historical Dec 10 baseline was `133 passed, 5 skipped`). Four round-1 defects identified by the adversarial challenger (Windows process-tree termination order, `FixtureAdapter` MCP cleanup on invalid fixture plan, JUnit XML illegal control-character stripping, and CLI stderr secret redaction) were fixed and locked with regression tests in `tests/unit/test_challenger_regressions.py`.

---

## 2. Known Limitations (By Design & Environment)

1. **Disposable Workspace Is NOT a Security Sandbox:**
   - `arche_run_*` provides filesystem staging isolation only. Subprocesses launched by `scenario.mcp_fixture` or `gemini` execute with the OS user's privileges, filesystem reach, network access, and environment variables.
   - Untrusted capabilities (`SKILL.md`), contracts, or `mcp_fixture` scripts must only be run inside an external container, VM, or ephemeral CI runner.

2. **Live Gemini CLI Smoke Verification Not Executed Locally:**
   - `@google/gemini-cli` and `GEMINI_API_KEY` / OAuth credentials are not installed on this development machine.
   - `GeminiCliAdapter` is verified via 12 offline unit and mocked-subprocess tests on Windows (11 on Linux); `test_live_gemini_cli_smoke` is skipped (`1` expected skip). Live behavior against future Gemini CLI versions remains subject to a bounded 3-trial smoke test when credentials are available.

3. **Unprivileged Windows Symlink Test Skips:**
   - 5 OS-level symlink creation tests skip on Windows when Developer Mode / `SeCreateSymbolicLinkPrivilege` is not granted to the current user (historical Dec 10 baseline had 4). The underlying symlink-rejection logic is still exercised via mocked equivalent unit/integration tests, which pass.

4. **Windows App Control `.exe` Wrapper Restriction:**
   - On managed Windows environments (including this machine), direct invocation of `.venv\Scripts\pyright.exe` (and `pip.exe` in some policies) is blocked by Windows Application Control. Running via `python -m pip`, `python -m arche.cli`, `python -m pytest`, and `python -m pyright` works cleanly and is documented in `README.md`.

5. **Best-Effort Secret Redaction & Unsanitized `raw/` Logs:**
   - Regex and sensitive-key redaction in `src/arche/redaction.py` covers common token patterns (`AIza...`, `sk-...`, `ghp_/gho_/ghu_/ghs_/ghr_...`, `AKIA...`, `Bearer ...`, private key headers) in normalized traces, reports, and CLI errors, but cannot guarantee redaction of arbitrary novel secret formats.
   - `<output-dir>/raw/` (`stream_json.jsonl`, `telemetry.log`, `stderr.txt`) stores unsanitized host output and must remain gitignored (`.arche-runs/`).

6. **OTel Ordinal Correlation Assumptions (ADR-004 Provisional):**
   - Because Gemini OTel telemetry lacks `stream-json` `tool_id`, enrichment uses strict ordinal matching per `(session_id, tool_name)`. Multi-turn retries with mismatched counts degrade gracefully to `unknown` rather than guessing identity.

7. **Single-Host & Single-Scenario Scope (v0.1):**
   - Only `fixture` and `gemini` adapters are included; each contract tests one capability and one scenario (`arche compare` and multi-case suites are deferred beyond v0.1).

---

## 3. Unfinished Work (Outside Software Scope / Pre-Launch)
- **GitHub Repository & CI (Owner-Confirmed Run #4; Remote Logs Unretrieved & Branch Protection Unverified):** `Tabyshkhan/arche` and `.github/workflows/arche-example.yml` are present on `master`; the repository owner confirmed GitHub Actions run #4 on `8deb7cd` completed successfully, while Antigravity could not independently retrieve remote logs and branch protection rules require owner verification in the GitHub UI.
- **Live Gemini CLI 3-Trial Smoke Test:** Optional/desirable check once `@google/gemini-cli` and API credentials are configured.
- **Website, Demo Video & Launch Copy (`EXECUTION/MVP_ACCEPTANCE.md` §6):** Excluded from this software-only build; required before public developer-preview announcement.
- **Distribution Publishing:** Wheel/sdist builds cleanly locally (`python -m build`), but GitHub Release / PyPI publication awaits Product Owner sign-off.
