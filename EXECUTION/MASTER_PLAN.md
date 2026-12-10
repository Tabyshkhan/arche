# Arche v0.1 — Master Execution Plan (27-Day Release Reset)

**Product:** Arche (Stone Circuit's first product)  
**Release Target:** Public Developer Preview (`v0.1.0`)  
**Planning Date:** December 4–5, 2026  
**Fixed Deadline:** January 1, 2027 (27 calendar days remaining from Dec 5)  
**Baseline Branch:** `master` (local commit `d03ce94`; 7 Phase 1A/1B/1B.1 research files untracked)

---

## 1. Release Objective

Deliver a working, verified, local-first **Arche v0.1 Public Developer Preview** on **January 1, 2027**:
- A Python CLI (`arche`) that runs controlled AI-agent capability scenarios against a declarative YAML contract, captures raw execution evidence (`stream-json`, OTel telemetry, workspace filesystem snapshots), normalizes events with explicit epistemic states (`observed`, `absent`, `redacted`, `unknown`), evaluates deterministic process/argument/ordering/budget/artifact assertions, and outputs terminal, JSON, and JUnit XML reports with CI-ready exit codes.
- Supported by automated tests, a deterministic mocked-MCP fixture, an initial Gemini CLI adapter (verified via fixture and bounded live trials if unblocked), developer documentation, a GitHub Actions example, and the Stone Circuit website + launch materials.

**Explicit Positioning:** This release is a **public developer preview** of a narrow, contract-first verification wedge—not a mature production platform, hosted SaaS, or multi-agent suite.

---

## 2. Frozen v0.1 Scope

### Included in v0.1 (21 Features)
1. Python CLI (`arche`)
2. YAML contract parser and validator
3. Controlled test runner (disposable workspace preparation, timeouts, capture)
4. Mocked MCP fixture (deterministic JSON-RPC 2.0 stdio server)
5. Initial Gemini CLI adapter (headless `-p`, `--output-format stream-json`, `--telemetry-outfile`)
6. `stream-json` ingestion
7. Telemetry ingestion where available (multi-line OTel `JSONDecoder.raw_decode` parser)
8. Normalized event model (`observed`, `absent`, `redacted`, `unknown` epistemic states)
9. Skill activation assertions (positive and negative `activate_skill` checks)
10. Tool selection assertions (required and prohibited tools)
11. Tool argument validation (schema/enum/pattern matching)
12. Execution ordering assertions (`A before B` sequence constraints)
13. Tool-call or token budget assertions where evidence is available
14. Artifact existence and structured-schema validation (JSON/YAML/TOML/file existence)
15. Terminal report
16. JSON report
17. JUnit XML report
18. Meaningful process exit codes
19. GitHub Actions example (`.github/workflows/` using deterministic fixture by default)
20. Example capability and test scenario (`deploy-python-service`)
21. Installation and developer documentation

### Explicitly Excluded from v0.1
- Marketplace
- Hosted dashboard / SaaS
- User accounts / authentication system
- Billing / subscriptions
- Enterprise administration
- Cloud execution service
- Multiple agent integrations (only Gemini CLI + deterministic fixture)
- Complex visual analytics
- Proprietary model
- Advanced model-based / LLM-as-judge grading
- Static `SKILL.md` security/linting suite (complementary to NVIDIA SkillEvaluator Tier 1)
- Windows native `icacls` sandbox execution

*Scope Rule:* No scope expansion without documented reason, cost, and deadline impact approved by the Product Owner.

---

## 3. Team Execution Model & Owner Placeholders

> **Note:** Do not assume 4 full-time engineers or pre-assigned skills. Assign actual names only after confirming availability and capability.

| Workstream | Scope | Owner Placeholder | Backup / Reviewer |
|---|---|---|---|
| **A. Product & Core Engineering** | Specs, schemas, Python CLI, YAML parser, runner, event model, assertion engine, reports, exit codes | `[OWNER_WS_A]` | `[REVIEWER_WS_A]` |
| **B. Testing & Integration** | Mocked MCP fixture, Gemini CLI adapter, bounded live trials, unit/integration/failure-path tests, CI workflow, security review | `[OWNER_WS_B]` | `[REVIEWER_WS_B]` |
| **C. Website & Design** | Stone Circuit website, Arche product page, visual diagrams, screenshots, demo video editing | `[OWNER_WS_C]` | `[REVIEWER_WS_C]` |
| **D. Documentation & Launch** | Quickstart, install docs, contract reference, announcement, technical article, social content, FAQ, release checklist | `[OWNER_WS_D]` | `[REVIEWER_WS_D]` |

### Product Owner Final Authority (Requires Explicit Approval)
The Product Owner (`[PRODUCT_OWNER]`) retains final authority over:
1. Product scope changes
2. Architecture decisions
3. Public claims and positioning
4. Security decisions (sandboxing, policy modes, telemetry defaults)
5. Paid services, domains, hosting, or subscriptions
6. GitHub repository creation, pushes, and tagging
7. Public release and website publishing

---

## 4. Calendar Schedule (December 5, 2026 – January 1, 2027)

### Critical Path
`Scope Freeze & Live Blocker Assessment (Dec 5)` → `Tech Spec & Schemas (Dec 6–7)` → `CLI, Parser & Runner (Dec 8–10)` → `Mocked MCP, Gemini Adapter & Normalizer (Dec 11–13)` → `Assertion Engine (Dec 14–16)` → `Reports, Exit Codes & CI Example (Dec 17–18)` → `Automated & Failure-Path Test Suite (Dec 19–21)` → `Stabilization, Security Review & Feature Freeze (Dec 22–23)` → `RC Review (Dec 29)` → `Release Freeze & Rehearsal (Dec 30–31)` → `Launch (Jan 1)`

*Website/Docs (Dec 24–26) and Marketing/Demo (Dec 27–28) run after Feature Freeze, with early drafts possible in parallel once schemas stabilize on Dec 7.*

---

### Milestone 1: Project Reset & Bounded Live Blocker Assessment (Dec 5)
- **Workstreams:** A, B
- **Tasks:**
  - Freeze v0.1 scope and establish `EXECUTION/` control documents.
  - Review Phase 1B.1 findings (`RESEARCH/GEMINI_LIVE_SMOKE_TEST.md`).
  - Run bounded live integration unblock assessment (max 1 working day): present exact approval/auth options to Product Owner (install `@google/gemini-cli` + free-tier `GEMINI_API_KEY` or interactive Google auth); do not install or authenticate without explicit approval.
  - Allocate workstream owners (`[OWNER_WS_A..D]`).
- **Acceptance Criteria:** `EXECUTION/` documents exist and agree; Product Owner approves v0.1 scope and either approves live smoke test path or records live blocker to proceed on deterministic fixture.

### Milestone 2: Technical Specification & Architecture (Dec 6–7)
- **Workstreams:** A (lead), B (review)
- **Tasks:**
  - Write `SPEC/CONTRACT_SCHEMA.md` (YAML contract format, versioning, assertion types, argument schemas).
  - Write `SPEC/EVENT_MODEL.md` (normalized event schema, `observed|absent|redacted|unknown` semantics, provenance digests).
  - Write `SPEC/EVALUATOR_AND_CLI.md` (CLI commands `arche validate`, `arche run`, `arche report`; exit codes; evaluator rules).
  - Write `SPEC/ARCHITECTURE.md` (module layout, `HostAdapter` interface, disposable workspace lifecycle, security boundaries).
- **Acceptance Criteria:** A developer can implement the YAML parser, normalizer, and evaluator from the specs without guessing field names, types, or error states. Product Owner approves architecture.

### Milestone 3: Python Project Foundation, CLI, Parser & Runner (Dec 8–10)
- **Workstreams:** A
- **Tasks:**
  - Initialize `pyproject.toml`, `uv` lockfile, `src/arche/`, `tests/`, Ruff/Pyright/pytest config. (Note: `pip.exe` is blocked by Windows App Control; verify `python -m pip` and `uv` workflows).
  - Implement YAML contract parser and validator (reject missing required fields, malformed YAML, unknown assertion types, invalid argument schemas).
  - Implement CLI (`arche validate`, `arche run`) with Typer/Rich or stdlib+Click.
  - Implement controlled test runner (disposable temp workspace creation/cleanup, subprocess timeouts, stdout/stderr capture, provenance SHA-256 digests).
- **Acceptance Criteria:** `arche validate` passes on valid contract and exits non-zero on invalid contracts; `arche run` executes a stub/fake adapter in a disposable workspace with timeout enforcement; unit tests pass.

### Milestone 4: Gemini Adapter, Mocked MCP & Event Normalization (Dec 11–13)
- **Workstreams:** B (adapter/fixture), A (normalizer)
- **Tasks:**
  - Package deterministic mocked JSON-RPC 2.0 stdio MCP server (`deploy-python-service` scenario with 5 tools + failure simulation) and recorded `stream-json` + multi-line OTel fixtures.
  - Implement `stream-json` parser (`init`, `message`, `tool_use`, `tool_result`, `error`, `result`).
  - Implement multi-line OTel `--telemetry-outfile` parser (`JSONDecoder.raw_decode`), correlating `(function_name, timestamp/order)` with `stream-json` `tool_id`.
  - Implement event normalizer producing versioned normalized trace with `observed | absent | redacted | unknown` states.
  - Implement `GeminiCliAdapter` (headless `-p`, `--output-format stream-json`, `--telemetry-outfile`, `GEMINI_TELEMETRY_LOG_PROMPTS=false`, trusted-folder & scoped approval config; safe fallback/clear error if `gemini` binary is absent).
- **Acceptance Criteria:** Normalizer accurately parses `stream-json` + multi-line OTel fixtures, tags missing fields as `absent`/`unknown` (never inferred), and `GeminiCliAdapter` passes contract tests against mocked/recorded streams (and live binary if approved).

### Milestone 5: Deterministic Assertion Engine (Dec 14–16)
- **Workstreams:** A
- **Tasks:**
  - Implement skill activation assertions (positive required, negative prohibited).
  - Implement tool selection assertions (required tools present, prohibited tools absent).
  - Implement tool argument validation (enum, regex, type/schema checks over tool parameters).
  - Implement execution ordering assertions (`A before B` strict precedence over ordered `tool_use` events) and error-recovery detection.
  - Implement budget assertions (max tool calls, max tokens — explicitly failing/marking `unknown` when telemetry is absent rather than treating as 0).
  - Implement artifact existence and structured-schema validation (JSON/YAML/TOML checks on workspace files).
- **Acceptance Criteria:** All 9+ cases from `RESEARCH/ARCHETYPE_CONTRACT_EXPERIMENT.md` (positive, false activation, prohibited tool, invalid args, wrong order, bad artifact, tool recovery, budget overrun, 3x reproducibility) pass/fail as expected in automated tests.

### Milestone 6: Reports, Exit Codes & GitHub Actions Example (Dec 17–18)
- **Workstreams:** A (reports/exit codes), B (CI example)
- **Tasks:**
  - Implement Terminal report (clear pass/fail per assertion, epistemic state visibility, failure cause).
  - Implement JSON report (machine-readable, includes provenance digests and normalized evidence).
  - Implement JUnit XML report (compatible with GitHub Actions test reporters).
  - Implement stable process exit codes (e.g., `0` pass, `1` assertion failure, `2` contract/CLI usage error, `3` host/runner execution error).
  - Create `.github/workflows/arche-example.yml` running the deterministic fixture suite and uploading JSON/JUnit artifacts.
- **Acceptance Criteria:** Terminal, JSON, and JUnit XML reports generate cleanly; failing assertions return non-zero exit code; GitHub Actions YAML passes syntax/actionlint check and runs locally via fixture.

### Milestone 7: Automated Test Suite & Controlled Live Trials (Dec 19–21)
- **Workstreams:** B (lead), A (fixes)
- **Tasks:**
  - Expand unit and integration tests for all failure paths: malformed YAML, host crash, timeout, missing/truncated OTel telemetry, redacted fields, symlink/path traversal in artifact paths, missing `gemini` binary.
  - Package the `deploy-python-service` example capability (`SKILL.md`) and test suite.
  - Run controlled live Gemini CLI trials (3+ trials) *only if* Product Owner approved install + free-tier auth on Dec 5; document variance and any adapter fixes. If blocked, document live status honestly and verify full suite on deterministic fixture.
- **Acceptance Criteria:** Test suite passes with high coverage of failure paths; zero skipped/relaxed assertions; example capability runs end-to-end; live trial results or documented blocker recorded.

### Milestone 8: Stabilization, Security Review & Feature Freeze (Dec 22–23)
- **Workstreams:** A, B
- **Tasks:**
  - Security review: verify no secret leakage in logs/reports, `GEMINI_TELEMETRY_LOG_PROMPTS=false` default, path traversal guards on artifact/fixture paths, no `--yolo` or `icacls` defaults, clear untrusted-code warning.
  - Fresh-environment installation verification on clean Python 3.13 venv (`uv` and `python -m pip`).
  - Bug fixes only; **Feature Freeze at end of Dec 23**.
- **Acceptance Criteria:** Security checklist passes; clean install + `arche run` succeeds in a fresh virtual environment; no open P0/P1 bugs.

### Milestone 9: Stone Circuit Website & Developer Documentation (Dec 24–26)
- **Workstreams:** C (website), D (docs)
- **Tasks:**
  - Build Stone Circuit website + Arche product page (local/staging build; do not purchase domains/hosting or publish without Product Owner approval).
  - Write developer documentation: `README.md` update, Installation Guide, Quickstart (`deploy-python-service`), Contract YAML Reference, Epistemic Trace Model explanation, Gemini CLI Setup & Limitations, CI Integration Guide, Security & Threat Model.
- **Acceptance Criteria:** Docs are accurate against actual CLI flags and outputs; website builds cleanly locally and passes Product Owner claim review.

### Milestone 10: Demo, Marketing & Launch Content (Dec 27–28)
- **Workstreams:** C (demo/visuals), D (copy/article)
- **Tasks:**
  - Record short product demo video showing Arche catching a planted regression (e.g., wrong tool order or prohibited tool) and emitting reports.
  - Capture clean terminal/report screenshots.
  - Draft public announcement post, technical article (the "why deterministic process & artifact contracts matter" angle), social posts, and FAQ.
- **Acceptance Criteria:** All claims match verified v0.1 behavior; no unverified performance or cross-host claims; Product Owner approves all public copy.

### Milestone 11: Release Candidate Review (Dec 29)
- **Workstreams:** All (A, B, C, D) + Product Owner
- **Tasks:**
  - Full RC review against `EXECUTION/MVP_ACCEPTANCE.md`.
  - Verify code, tests, docs, CI example, website, and launch assets are aligned.
- **Acceptance Criteria:** Go/No-Go sign-off list produced; only critical release-blocker fixes permitted on Dec 30–31.

### Milestone 12: Final Fixes, Rehearsal & Release Freeze (Dec 30–31)
- **Workstreams:** All
- **Tasks:**
  - Apply any critical RC fixes (Dec 30).
  - Execute end-to-end installation walkthrough on a clean environment.
  - Execute release rehearsal (packaging build, checksums, tag plan, website deploy checklist, docs links check).
  - **Release Freeze on Dec 31.**
- **Acceptance Criteria:** Clean walkthrough passes; `MVP_ACCEPTANCE.md` mandatory blockers are 100% green; Product Owner gives explicit approval for Jan 1 publication.

### Milestone 13: Public Developer-Preview Launch (Jan 1, 2027)
- **Workstreams:** All + Product Owner
- **Tasks:**
  - Execute approved release steps: publish GitHub repo/tag, publish package (if approved), deploy website, publish announcement/demo/article.
- **Acceptance Criteria:** Public developer preview is live, installable, and matches documented behavior.

---

## 5. Scheduling Conflicts & Compression Risks

1. **Holiday Period (Dec 24–26 & Dec 31):** Website/docs fall on Dec 24–26 and release freeze on Dec 31. If contributors have reduced holiday availability, **mitigate** by starting doc outlines on Dec 18 and website scaffolding on Dec 20.
2. **Solo/Small Team Bandwidth:** Running 4 workstreams sequentially is tight in 27 days. **Mitigate** by keeping v0.1 strictly to the 21 listed features and parallelizing independent tasks (see Section 6).
3. **Live Gemini CLI Blocker:** If owner approval/auth is delayed past Dec 6, live Gemini trials move to Dec 19–21 or post-v0.1 preview, while deterministic fixture execution keeps the critical path unblocked.

---

## 6. De-Scope / Cut List (If Falling Behind)

If the critical path slips by >2 days, cut or defer in this exact order (preserving core contract verification):
1. **Cut first:** Live Gemini CLI trials in CI (keep adapter + mocked/recorded `stream-json`/OTel fixture; label live Gemini CLI as "experimental / bring-your-own-key").
2. **Cut second:** JUnit XML report (keep Terminal + JSON reports; add JUnit in v0.1.1).
3. **Cut third:** Technical deep-dive article & multi-platform social thread (keep README, Quickstart, short demo video, and concise launch post).
4. **Cut fourth:** Stone Circuit multi-page site (ship a single clean Arche landing page with install + quickstart + demo).
5. **Never cut:** YAML contract parser, deterministic process/argument/ordering/artifact assertions, epistemic states (`observed`/`absent`/`redacted`/`unknown`), automated test suite, and security/secret-handling checks.
