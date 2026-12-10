# Arche v0.1 — MVP Acceptance Criteria

**Release:** `v0.1.0` Public Developer Preview  
**Target Date:** January 1, 2027  
**Rule:** Mandatory **Release Blockers** must all pass before January 1 publication. **Desirable Improvements** may ship if time permits or defer to `v0.1.1+`.

---

## 1. Functional Criteria

### Mandatory Release Blockers
- [ ] **CLI Entrypoint:** `arche validate <contract>` and `arche run <contract>` execute cleanly from a fresh Python 3.13 environment.
- [ ] **YAML Contract Parsing & Validation:** Valid contracts parse into typed models; malformed YAML, missing required fields, unknown assertion types, and invalid argument schemas are rejected with actionable error messages and non-zero exit code.
- [ ] **Controlled Test Runner:** Creates an isolated disposable workspace per run, enforces configurable timeouts, captures stdout/stderr, and computes SHA-256 provenance digests (capability, contract, artifacts).
- [ ] **Mocked MCP Fixture:** Deterministic JSON-RPC 2.0 stdio MCP fixture (`deploy-python-service`) runs end-to-end without network access or API keys.
- [ ] **Gemini CLI Adapter & Parsers:**
  - `stream-json` parser ingests `init`, `message`, `tool_use`, `tool_result`, `error`, and `result` events.
  - Multi-line OTel `--telemetry-outfile` parser (`JSONDecoder.raw_decode`) ingests concatenated JSON objects and correlates them with `stream-json` by `(function_name, order/timestamp)`.
  - Adapter invokes `gemini -p ... --output-format stream-json --telemetry-outfile ...` when `gemini` is available, and fails clearly (without crashing Python with an unhandled traceback) when `gemini` is missing.
- [ ] **Epistemic Event Model:** Normalized trace explicitly tags every evidence field/event as `observed`, `absent`, `redacted`, or `unknown`. Missing telemetry never silently evaluates as a pass or `0`.
- [ ] **Deterministic Assertions:**
  - Skill activation (`activate_skill` positive required & negative prohibited).
  - Tool selection (required tools present, prohibited tools absent).
  - Tool argument validation (enum, regex, type/schema checks).
  - Execution ordering (`A before B` strict sequence check).
  - Tool-call and token budgets (evaluated when `observed`; reported as `unknown`/fail-safe when telemetry is `absent`).
  - Artifact existence and structured-schema validation (JSON/YAML/TOML on workspace disk).
- [ ] **Reports & Exit Codes:**
  - Terminal report displays per-case, per-assertion status, epistemic state, and failure cause.
  - JSON report emits machine-readable results, normalized events, and provenance digests.
  - JUnit XML report generates valid XML for CI consumption (note: listed in cut-only-if-behind tier 2, mandatory unless explicitly de-scoped by Product Owner).
  - Process exit codes distinguish pass (`0`), assertion failure (`1`), invalid contract/CLI usage (`2`), and runner/adapter error (`3`).
- [ ] **Example Capability & CI:** Included `deploy-python-service` example capability + contract suite and `.github/workflows/` example.

### Desirable Improvements (Non-Blocking)
- [ ] Live 3-trial Gemini CLI smoke run passing end-to-end (depends on Dec 5 owner approval + free-tier auth; if blocked, deterministic fixture satisfies v0.1).
- [ ] Baseline comparison command (`arche compare`) against a saved JSON report.
- [ ] Rich colorized diff view for failed JSON artifact schemas.

---

## 2. Testing & Verification Criteria

### Mandatory Release Blockers
- [ ] **Unit & Integration Suite:** Automated `pytest` suite covers contract parsing, normalizer, all 6 assertion categories, report writers, and exit codes.
- [ ] **Failure-Path Coverage:** Tests explicitly verify: malformed YAML, unknown assertion type, host timeout, host non-zero exit, missing/truncated OTel telemetry, redacted fields, prohibited tool call, wrong tool order, invalid artifact schema, and missing `gemini` binary.
- [ ] **Planted Regression Proof:** All 9 baseline cases from `RESEARCH/ARCHETYPE_CONTRACT_EXPERIMENT.md` pass/fail deterministically as expected, with 3/3 identical normalized digests on repeated fixture runs.
- [ ] **Zero Unverified Claims:** Every test run cited in release docs is executed after the final edit with all cases passing (no skipped/relaxed assertions).
- [ ] **Lint & Type Check:** `ruff` and `pyright` (or configured static checks) pass with zero errors on `src/` and `tests/`.

### Desirable Improvements (Non-Blocking)
- [ ] Cross-OS CI matrix testing on both `ubuntu-latest` and `windows-latest` GitHub runners.

---

## 3. Installation & Packaging Criteria

### Mandatory Release Blockers
- [ ] **Clean Environment Install:** Package installs cleanly into a fresh virtual environment via `uv` and `python -m pip install .` (note: Windows App Control blocks `pip.exe`, so docs must show `python -m pip` / `uv`).
- [ ] **Example Run from Clean Install:** Running `arche validate` and `arche run` on the included example succeeds in under 30 seconds using the deterministic fixture.
- [ ] **Python Compatibility:** Verified on Python `3.13` (and declared `requires-python` in `pyproject.toml` matches tested versions).

### Desirable Improvements (Non-Blocking)
- [ ] Pre-built wheel + sdist verified with `twine check` or equivalent before PyPI upload (if PyPI distribution is approved).

---

## 4. Security Criteria

### Mandatory Release Blockers
- [ ] **No Secret Exposure:** Zero API keys, tokens, `.env` files, or user-specific paths in git history, test fixtures, or generated reports.
- [ ] **Privacy-Safe Telemetry Default:** Gemini CLI adapter sets `GEMINI_TELEMETRY_LOG_PROMPTS=false` by default.
- [ ] **No Unsafe Execution Defaults:** Never invokes `--yolo` or Windows `icacls` native sandbox by default; disposable workspace paths validate against symlink/path-traversal escapes.
- [ ] **Honest Security Posture:** Documentation explicitly states that temporary directories are not a security sandbox and warns against running untrusted capabilities without container/OS isolation.

### Desirable Improvements (Non-Blocking)
- [ ] Automated secret-pattern redaction filter on captured `tool_result.output` before writing JSON reports.

---

## 5. Documentation Criteria

### Mandatory Release Blockers
- [ ] **Accurate README & Quickstart:** Updated `README.md` (replacing Dec 1 pre-implementation text) and Quickstart matching actual CLI commands, flags, and outputs.
- [ ] **Contract & Epistemic Reference:** Clear documentation of YAML contract fields, all deterministic assertions, and `observed | absent | redacted | unknown` semantics.
- [ ] **Gemini CLI Setup & Limitations:** Explicit instructions for `trustedFolders` / approval mode / `GEMINI_API_KEY` and honest disclosure of known limitations (Windows `icacls`, single-host v0.1 scope).
- [ ] **CI Guide:** Instructions for using `.github/workflows/arche-example.yml`.

### Desirable Improvements (Non-Blocking)
- [ ] Architecture overview diagram and contributor guide (`CONTRIBUTING.md`).

---

## 6. Website, Marketing & Release Criteria

### Mandatory Release Blockers
- [ ] **Stone Circuit Website & Arche Page:** Built and verified locally; all public claims match verified v0.1 capabilities and explicitly label v0.1 as a **Public Developer Preview**.
- [ ] **Demo & Visuals:** At least 1 working terminal/product demo video and screenshots showing a caught regression.
- [ ] **Launch Copy Approved:** Announcement post and FAQ reviewed and approved by Product Owner.
- [ ] **Release Rehearsal Passed:** Dec 30–31 clean walkthrough + release checklist completed.
- [ ] **Explicit Owner Sign-Off:** Product Owner approves GitHub repo/tag publication, website deploy, and public launch.

### Desirable Improvements (Non-Blocking)
- [ ] Long-form technical blog post and multi-channel social thread.
