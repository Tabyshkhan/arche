# Arche — Development Roadmap

**Baseline date:** 1 December 2026  
**Status:** Phase 0 not yet verified; all implementation phases are planned.

This is a gated roadmap, not a promise that every phase will be executed unchanged. The competitor landscape is active enough that Phase 1 can narrow or redirect the wedge before we invest in the runner.

## Overall delivery strategy

Build one thin, fully evidenced vertical slice before expanding breadth:

`one capability -> one scenario -> one host -> raw trace -> normalized events -> deterministic checks -> local report -> CI gate`

Do not build multiple adapters, a dashboard, remote orchestration, or a hosted service until this vertical slice is reliable and users ask for it.

### Phase 0 — Environment and Antigravity preparation

**Objective:** Establish a verified, reproducible development environment and confirm which Antigravity features/models this account actually has.

**Tasks**
- Run the read-only audit in `PHASE0_AUDIT_PROMPT.md`.
- Verify Windows edition/build, CPU/RAM/GPU, free disk space, PowerShell, Git, Python, package manager, Node/npm, WSL/Docker only if present, Antigravity App and `agy` versions.
- Confirm Google AI Pro is paid vs trial; inspect available model selector and View Usage screen. Record only visible labels and quota percentages—never credentials.
- Review Antigravity permission and terminal sandbox settings.
- Find any existing Arche/Stone Circuit directories and repositories before proposing a workspace.
- Based on the report, install only missing required tools. Confirm changes and record versions.
- Create the workspace only after checking no prior repo exists; keep remote remotes and pushes out of scope.

**Deliverables:** environment audit report, tool/version matrix, Antigravity capability/entitlement record, setup checklist, workspace path decision.

**Exit criteria:** machine facts are verified; App and CLI versions are known; model/plan access is observed in the user's UI; Git and Python development loop works; no secrets were exposed; no untrusted capability code was run.

**Dependencies:** User runs audit locally; ChatGPT cannot inspect the workstation in this session.

### Phase 1 — Product, ecosystem, and market validation

**Objective:** Establish whether Arche has a meaningful wedge beyond existing agent-skill and agent-evaluation tools.

**Tasks**
- Study the Agent Skills specification and representative implementations.
- Study MCP tool schemas/lifecycle and OpenTelemetry GenAI conventions.
- Compare NVIDIA SkillEvaluator, Alibaba skill-up, agent-skill-eval, SkillConsole, Promptfoo, LangSmith, Langfuse, and relevant host-native evaluation systems.
- For each, record actual supported formats, host adapters, execution isolation, trace access, argument/process/artifact checks, regression comparison, CI reports, licensing, activity, and known limitations.
- Reproduce 2–3 public demos or run example suites where feasible. Do not infer completeness from a README alone.
- Compare candidate hosts: Gemini CLI, Claude Code, Codex, OpenCode, and possibly OpenAI Agents SDK. Test trace accessibility and CI invocation rather than choosing by popularity.
- Speak to developers through public communities, GitHub issues/discussions, open technical content, and opt-in feedback. No cold email or cold calling.
- Select a narrow user segment and a concrete repeated pain.

**Deliverables:** competitor matrix, standards note, host feasibility report, user/problem evidence, differentiation statement, go/no-go or pivot memo.

**Exit criteria:** one measurable and defensible problem remains underserved; at least one host has a plausible technical route to evidence capture; a target developer type and initial workflow are clear. If not, pivot or stop before building the engine.

**Dependencies:** Phase 0 provides a workable research environment. Can start desk research in parallel with audit, but the decision requires evidence.

### Phase 2 — Product and technical specification

**Objective:** Turn the validated wedge into observable requirements and acceptance tests.

**Tasks**
- Define target user, capability unit, and supported scope for v0.1.
- Write functional and non-functional requirements.
- Define suite/case format, schema versioning, fixture model, and expected outputs.
- Define semantics for outcome, process, style, and efficiency.
- Specify test lifecycle, statuses, timeouts, retries, cancellation, artifact capture, and failure reporting.
- Identify which trace fields are required, optional, host-specific, or unknown.
- Define security threat model, sandbox boundary, credential handling, network policy, and trusted/untrusted capability policy.
- Draft example suites for both positive and negative activation, wrong tool/arguments, incomplete artifacts, failure loops, and budget overruns.

**Deliverables:** `PRODUCT_SPEC.md`, `TEST_FORMAT.md`, `TRACE_SCHEMA.md`, `SECURITY.md`, acceptance-test examples, initial UX/report sketch.

**Exit criteria:** a second engineer can implement a small scenario from the specification without relying on verbal interpretation; critical behavior and failure states are defined.

**Dependencies:** Phase 1 go decision.

### Phase 3 — Architecture and technology selection

**Objective:** Choose the smallest architecture that satisfies the spec and can accept future adapters.

**Recommended starting options to validate:**
- Python 3.12+ engine; choose a supported version after checking current package compatibility.
- `uv` for environment/dependency and lockfile management.
- Typer + Rich for CLI UX.
- Pydantic + PyYAML for validated specs.
- pytest, Ruff, and Pyright for tests and quality.
- Versioned internal trace event model; ingest OTLP or host-specific files where available; retain raw source data.
- JSON and terminal reports first; JUnit XML/Markdown may be added if CI integration requires them.
- GitHub Actions as initial CI target.

Do not install/use all of these until the phase-2 spec proves they are needed.

**Tasks**
- Define core domain types and boundaries.
- Define `HostAdapter` lifecycle and capabilities.
- Define trace ingestion and normalization strategy.
- Define evaluator plugin/interface boundary without premature plugin framework.
- Define execution isolation strategy appropriate for Windows and CI.
- Record trade-offs and alternatives in ADRs.

**Deliverables:** `ARCHITECTURE.md`, sequence diagram, component map, ADRs, interface prototypes.

**Exit criteria:** one scenario can be traced end-to-end from spec to report; adapter and trace boundaries are concrete; security assumptions are explicit.

**Dependencies:** Phase 2.

### Phase 4 — Repository and engineering infrastructure

**Objective:** Build a small, reproducible development environment—not the product itself.

**Tasks**
- Create or reuse the approved local repository/workspace.
- Add `pyproject.toml`, lockfile, `src/` layout, test layout, `.gitignore`, README, docs, and contribution instructions.
- Configure unit tests, lint, type checking, formatting, and basic CI.
- Add issue/PR templates only if useful for the team.
- Add minimal project-level Antigravity rules after architecture is approved.
- Verify fresh setup from a clean clone or a second local workspace.

**Deliverables:** working repository skeleton, `CONTRIBUTING.md`, development commands, baseline CI workflow.

**Exit criteria:** fresh environment install succeeds; test/lint/type checks pass; no generated secrets, machine-specific paths, or unnecessary dependencies; local Git history is clean.

**Dependencies:** Phase 3; remote creation/push requires explicit approval.

### Phase 5 — Core execution engine

**Objective:** Run a test suite reliably without depending on a real agent host yet.

**Tasks**
- Parse and validate test suites.
- Build run/case lifecycle state machine.
- Prepare disposable fixture directories.
- Implement subprocess/adapter boundary with timeouts, cancellation, and captured stdout/stderr.
- Store run metadata and artifacts locally.
- Implement a fake host adapter for deterministic engine tests.
- Define stable exit codes and structured results.

**Deliverables:** `arche validate`, `arche run` against a fake adapter, local result files, unit/integration tests.

**Exit criteria:** deterministic integration test runs from a clean checkout; failures are attributable; timeouts and cancellations clean up; repeated runs do not corrupt prior results.

**Dependencies:** Phase 4.

### Phase 6 — First agent-host integration

**Objective:** Prove that Arche can invoke one host and observe enough evidence to evaluate it.

**Current candidate:** Gemini CLI for a proof-of-feasibility only. It supports Agent Skills and local OpenTelemetry output, but CI invocation and activation observability must be proven first.

**Tasks**
- Build a minimal harness experiment outside the main codebase.
- Verify non-interactive invocation, authentication modes, skill discovery/activation, permission prompts, raw telemetry, tool call arguments/results, token/time metrics, and CI behavior.
- Confirm telemetry defaults, privacy implications, and how to prevent prompt/credential data leakage.
- Run in a disposable, restricted workspace; do not execute untrusted capabilities on the host.
- Pin/test supported host versions or define an explicit compatibility policy.
- Implement only the adapter contract supported by evidence.

**Deliverables:** host feasibility report, adapter, raw trace fixtures, contract tests, compatibility notes.

**Exit criteria:** a real agent run is invoked reproducibly; raw evidence is captured and tied to a test case; limitations are documented; a planted host-level error can be reported without confusing it with a capability failure.

**Dependencies:** Phases 3–5; can prototype separately during Phase 1.

### Phase 7 — Trace normalization and evaluation

**Objective:** Turn raw host outputs into useful, honest quality evidence.

**Tasks**
- Preserve raw host trace/artifact evidence.
- Normalize to a versioned internal event model; record source and schema versions.
- Model unknown, absent, truncated, redacted, and unavailable fields distinctly.
- Implement outcome checks: exit state, file existence, schema, content, artifact validators.
- Implement process checks: required/prohibited tool names, argument schema/values, order/sequence constraints, retries/loops, permission violations.
- Implement style checks: required format, sections, schema, conventions.
- Implement efficiency checks only where measurable: wall time, tool calls, retries, tokens, size/limits.
- Add repeated runs and baseline comparisons only after single-run semantics are stable.
- Add model-based grading as an opt-in later, pin judge model/prompt/version and preserve rationale/evidence.

**Deliverables:** trace schema/normalizer, deterministic evaluator, optional grader interface, local JSON/terminal quality report, regression fixture suite.

**Exit criteria:** report identifies the tested behavior, checks, evidence, unavailable metrics, and failure causes; planted regressions are caught; unknown telemetry is never silently treated as a pass.

**Dependencies:** Phases 5–6.

### Phase 8 — GitHub Actions / CI release gate

**Objective:** Make the local test behavior usable as a reliable automated release gate.

**Tasks**
- Publish a reusable workflow example.
- Run suite on pull request with bounded permissions and no secrets for untrusted forks.
- Upload JSON/JUnit/HTML (if justified) reports as workflow artifacts.
- Define warning vs blocking failures and configure critical checks.
- Cache only safe, versioned dependencies/artifacts.
- Verify deterministic fake-adapter CI first, then host adapter under an explicit trusted-runner policy.

**Deliverables:** `.github/workflows` example, CI docs, reproducible PR demo.

**Exit criteria:** intentionally failing critical assertion causes nonzero exit and failed workflow; passing suite succeeds; secrets are not exposed to fork PRs; report is retained.

**Dependencies:** Phases 4–7. Remote repository creation and pushes require explicit approval.

### Phase 9 — MVP hardening and validation

**Objective:** Establish reliability, security, and real utility.

**Tasks**
- Build scenarios: correct activation, missed activation, false activation, wrong tool, wrong args, unexpected tool, incomplete/invalid artifact, multi-step failure, looping, timeout, token/time overrun, trace loss, host crash, and permission rejection.
- Run on clean environments and repeat test runs to characterize variance.
- Test unsupported host/model/version behavior.
- Threat-model file access, command execution, network access, prompt injection through capability content, symlink/path traversal, credential leakage, and report/log leakage.
- Verify process isolation; temporary directory alone is not a security sandbox.
- Compare Arche’s user workflow and results with relevant existing tools.
- Get opt-in evaluation from external developers.

**Deliverables:** test plan, threat model update, reliability results, limitations list, MVP acceptance report.

**Exit criteria:** declared acceptance thresholds pass on reproducible runs; high-risk security gaps are closed or the product is clearly labelled unsafe for untrusted capabilities; external users can complete the core workflow without founder intervention.

**Dependencies:** Phases 5–8.

### Phase 10 — Initial release

**Objective:** Package a useful, limited open-source release.

**Tasks**
- Verify package name, license, provenance, supported Python/host versions, and install instructions.
- Provide quickstart, architecture overview, sample capability, sample suite, troubleshooting and security docs.
- Build a short demonstration showing one detected regression.
- Add versioning and changelog discipline.
- Create public GitHub repository/release only after explicit approval.
- Keep dashboard/cloud features out unless validated.

**Deliverables:** distributable CLI, docs, sample tests, demo, release checklist, tagged release.

**Exit criteria:** clean installation on a fresh supported machine, sample test completes, CI example passes, limitations are clear, no secrets or private files in release.

**Dependencies:** Phase 9.

### Phase 11 — Early adoption and business validation

**Objective:** Determine whether developers repeatedly use Arche and what they would pay for.

**Channels:** open-source GitHub, example suites, technical writeups/demos, useful discussions in agent developer communities, contributions to related projects, opt-in user testing. No cold email or cold calls.

**Measure:** time to first passing run, setup completion, suite reuse, runs per user/week, CI gates installed, repeat usage, issue quality, contribution rate, willingness to pay, and which missing features block adoption. Do not treat stars or demo views as product-market fit.

**Commercial hypotheses:** hosted history, team dashboards, policy governance, cross-host test matrices, private benchmark storage, or managed evaluation. Validate demand before building these.

**Deliverables:** user interview notes, activation/retention evidence, prioritized problem backlog, pricing hypotheses, next-product decision.

**Exit criteria:** a clear repeated use case and evidence of sustained usage or willingness to pay; otherwise revise the wedge.

**Dependencies:** Phase 10, with early feedback beginning in Phases 1 and 9.

## Team operating model

Known context: the project was previously discussed as the user plus four friends. Their current skill levels and available hours have not been verified. Do not permanently assign roles based on assumptions.

Run a short calibration sprint:
- Task A: small Python module + tests.
- Task B: Git branch/PR, resolve a simple conflict, explain commit history.
- Task C: inspect a bug and produce a minimal reproducer.
- Task D: write a concise technical note from official docs.

Use the results to assign one clear owner per workstream, plus a reviewer. Candidate workstreams after calibration: core runner, host/trace adapter, evaluator/reporting, docs/CI/QA. The product lead owns user/problem definition, architecture decisions, and release approval while still contributing code.

No one pushes directly to `main`. All work uses branches and review. The final approver must be a human who understands the diff.

## Indicative cadence — assumptions, not a commitment

A first vertical slice could be a multi-week part-time effort, but a reliable MVP depends on team hours, skill calibration, host integration friction, security requirements, and market evidence. Do not lock a delivery date before Phase 0 and Phase 1. Plan in one-week iterations with a visible goal, demo, test evidence, and decision log at the end of each iteration.

## Definition of done for every task

- Scope and acceptance criteria are written.
- Files changed are listed and reviewed.
- Tests and relevant checks have been executed.
- Exact commands and results are recorded.
- Known limitations and security implications are documented.
- Status is one of: **planned**, **in progress**, **implemented**, **tested**, or **verified**.
- “Verified” requires reproducible evidence—not an agent's statement that it finished.
