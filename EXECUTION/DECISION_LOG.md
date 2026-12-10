# Arche — Execution Decision Log

This log records only decisions already established in `DECISIONS/0001-product-direction.md`, Phase 1A/1B/1B.1 research reports, and the December 4–5, 2026 Release Execution Reset. Unmade decisions (such as specific CLI library choices or YAML schema details beyond v0.1 scope) are left for Milestone 2 (Dec 6–7) and Product Owner approval.

---

## D-001: Arche as Stone Circuit's First Product (Local-First Engineering Tool)
- **Source:** `DECISIONS/0001-product-direction.md`, Dec 4–5 Reset
- **Decision:** Build Arche as a local-first Agent Capability Engineering Platform focused on capability verification and release quality.
- **Reason:** Developers need repeatable runtime evidence that AI-agent capabilities activate properly, follow process/argument/artifact contracts, and stay within budgets.
- **Alternatives Considered:** Building a skill marketplace, a hosted multi-tenant SaaS dashboard, or a proprietary foundation model.
- **Consequences:** No marketplace, user accounts, billing, cloud execution, or hosted dashboard in v0.1.
- **Status:** **Final** (for v0.1 scope; longer-term direction subject to post-v0.1 validation).

## D-002: Narrowed Contract-First Wedge (Differentiation Against Competitors)
- **Source:** `RESEARCH/TECHNICAL_OPPORTUNITIES.md`, `RESEARCH/PHASE1B_DECISION.md`
- **Decision:** Narrow v0.1 to declarative process invariants (tool selection, argument schemas, execution ordering), deterministic artifact schema validation, and explicit epistemic trace normalization, rather than competing head-on with generic skill linters or LLM-judge frameworks.
- **Reason:** Phase 1A source inspection proved NVIDIA SkillEvaluator already dominates static `SKILL.md` linting/security scanning and paired Skill Lift benchmarking, while Alibaba `skill-up` already covers generic multi-engine YAML + LLM-judge + HTML/JUnit reports. Neither provides rich declarative intra-turn ordering/artifact-schema contracts or native Gemini CLI support.
- **Alternatives Considered:** Proceeding with the original broad MVP (including static security scanning and LLM-as-judge grading).
- **Consequences:** Static `SKILL.md` security scanning and LLM-as-judge grading are excluded from v0.1; Arche positions as complementary to static linters.
- **Status:** **Final** (for v0.1).

## D-003: Implementation Stack — Python 3.13 + YAML Contracts + Deterministic Evaluator
- **Source:** `PRODUCT_BRIEF.md`, `RESEARCH/ARCHETYPE_CONTRACT_EXPERIMENT.md`, Dec 4–5 Reset
- **Decision:** Implement Arche v0.1 in Python (`3.13.17` verified on workstation), use YAML for contract definitions, and prioritize deterministic checks over model-based grading.
- **Reason:** Python 3.13 + `uv` (`0.13.12`) are verified locally; Phase 1B proved a Python 3.13 deterministic evaluator handles all 9 contract checks at zero judge cost and 100% repeatability.
- **Alternatives Considered:** Go (used by `skill-up`), TypeScript/Node, or hybrid LLM-as-judge evaluation in v0.1.
- **Consequences:** Advanced model-based grading is excluded from v0.1; `pyproject.toml` and tests target Python 3.13.
- **Status:** **Final** (for v0.1).

## D-004: Explicit Epistemic Trace Model (`observed`, `absent`, `redacted`, `unknown`)
- **Source:** `PRODUCT_BRIEF.md`, `RESEARCH/PHASE1B_DECISION.md`, Dec 4–5 Reset
- **Decision:** Normalized events and evidence fields must explicitly distinguish `observed`, `absent`, `redacted`, and `unknown`. Missing telemetry must never be inferred as non-occurrence or `0`.
- **Reason:** Agent hosts emit heterogeneous and sometimes truncated/redacted telemetry (`trace.ts` truncates >10k chars; `file_operation` omits file contents). Treating missing telemetry as a pass or `0` causes silent false positives.
- **Alternatives Considered:** Treating missing fields as `null`/`0` or assuming an unlogged action did not occur.
- **Consequences:** Budget and assertion evaluators must handle `absent`/`unknown` states explicitly in results and reports.
- **Status:** **Final**.

## D-005: Gemini CLI as First Supported Agent Host (With Mocked Fixture Baseline)
- **Source:** `RESEARCH/HOST_INTEGRATION_ANALYSIS.md`, `RESEARCH/GEMINI_INTEGRATION_PROOF.md`, `RESEARCH/PHASE1B_DECISION.md`, Dec 4–5 Reset
- **Decision:** Target Gemini CLI as the first supported agent host via headless `-p --output-format stream-json` + `--telemetry-outfile`, while keeping a deterministic mocked MCP fixture as the unblocked development/CI baseline.
- **Reason:** Gemini CLI is unserved by both NVIDIA SkillEvaluator and Alibaba `skill-up`, natively emits `activate_skill` events, and exports `stream-json` + local OTel files without an external collector. However, `gemini` is not installed locally and requires owner approval + auth.
- **Alternatives Considered:** Supporting Claude Code, Codex, or OpenCode first (already served by competitors), or blocking all Arche development until live Gemini CLI is installed.
- **Consequences:** Arche builds a `JSONDecoder.raw_decode` multi-line OTel parser + `stream-json` correlator; live Gemini CLI verification is bounded to a 1-day unblock check and cannot stall v0.1 delivery.
- **Status:** **Provisional** on live execution verification (final as the v0.1 adapter target; live support label depends on Dec 5 / Dec 19–21 trials).

## D-006: Privacy-Safe Telemetry & No Windows Native `icacls` Sandbox Default
- **Source:** `RESEARCH/HOST_INTEGRATION_ANALYSIS.md`, `RESEARCH/GEMINI_LIVE_SMOKE_TEST.md`
- **Decision:** Default `GEMINI_TELEMETRY_LOG_PROMPTS=false`, never use `--yolo` mode, and do not use Windows native `icacls` sandboxing by default; use disposable temp directories (or Docker where available) with explicit security warnings.
- **Reason:** `GEMINI_TELEMETRY_LOG_PROMPTS` defaults to `true` (prompt/secret leakage risk), and Windows native sandbox persists `icacls` Low Mandatory Level integrity on workspace files after exit. Docker/Podman are unavailable on the 7.42 GB RAM workstation.
- **Alternatives Considered:** Enabling Windows native `icacls` sandbox or requiring Docker Desktop on all developer machines.
- **Consequences:** Disposable workspace cleanup + path traversal checks are mandatory in the runner; docs must warn that temp directories are not a security boundary for untrusted capabilities.
- **Status:** **Final** (for v0.1; pending Product Owner security sign-off).

## D-007: Fixed January 1, 2027 Public Developer Preview Release Date
- **Source:** Dec 4–5 Release Execution Reset
- **Decision:** Reset the project from open-ended Phase 0–11 exploration to a 27-day execution schedule targeting a **Public Developer Preview** release on **January 1, 2027**.
- **Reason:** Convert research momentum into a concrete, shippable v0.1 release with clear milestones and acceptance criteria.
- **Alternatives Considered:** Leaving the delivery date unscheduled until after Phase 1C live smoke tests and external developer interviews.
- **Consequences:** Schedule is tight across holidays (Dec 24–26, Dec 31); any slip >2 days triggers the predefined cut list in `MASTER_PLAN.md`; public positioning must clearly state "Developer Preview" rather than "production platform."
- **Status:** **Final** (fixed unless explicitly changed by Product Owner).

## D-008: Keep Existing Kickoff Docs Intact Until Milestone 9 Docs Update
- **Source:** Dec 4–5 Reset Part 1 & Part 7
- **Decision:** Preserve existing `README.md`, `ROADMAP.md`, `PRODUCT_BRIEF.md`, and all `RESEARCH/` files untouched during the planning reset; track the new execution baseline in `EXECUTION/` and update `README.md` / developer docs in Milestone 9 (Dec 24–26).
- **Reason:** Existing `README.md` and `ROADMAP.md` reflect the Dec 1 pre-Phase 1B state; modifying code/docs prematurely violates Part 7 planning reset rules, while preserving research maintains full decision traceability.
- **Alternatives Considered:** Rewriting `README.md` and `ROADMAP.md` immediately during the planning reset.
- **Consequences:** `README.md` and `ROADMAP.md` temporarily lag behind `EXECUTION/MASTER_PLAN.md` until Milestone 9.
- **Status:** **Final** (for planning reset).
