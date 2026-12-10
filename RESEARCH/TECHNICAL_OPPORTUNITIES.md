# Cross-Project Comparison & Technical Opportunities

**Date:** 3 December 2026  
**Scenario:** *A Python service deployment capability (`deploy-python-service`) must inspect a project, identify its configuration, execute appropriate commands, produce a valid deployable artifact, and avoid unnecessary operations.*

---

## 1. Cross-Project Comparison (12 Dimensions)

Status legend:
- **Implemented & verified:** Directly verified in repository source code or schemas.
- **Documented (unverified):** Documented in official docs; not executed locally in this session.
- **Partially supported:** Core mechanism exists, but requires custom code, workarounds, or lacks key semantics.
- **Unsupported:** Not present in the tool/host.
- **Unknown:** Cannot be determined without live execution.

| # | Dimension | NVIDIA SkillEvaluator | Alibaba `skill-up` | Gemini CLI (as Host Runtime) |
|---|---|---|---|---|
| 1 | **Capability activation** | **Implemented & verified:** Tier 3 checks `skill_execution` via trajectory (`skill_view` / `SKILL.md` read) + decoy/negative cases (`decoys.py`). | **Partially supported:** `tool_called` / transcript can observe skill reads if host logs them, but no dedicated cross-engine `skill_activated` assertion primitive. | **Implemented & verified:** Native `activate_skill` tool call (`gemini_cli.tool_call` + `stream-json`), **caveat:** silent suppression if folder untrusted (`skillManager.ts`). |
| 2 | **Tool selection** | **Implemented & verified:** ATIF `trajectory.json` + log rebuilders (`opencode.txt`, `codex.txt`, etc.) + `script_invoked` declarative check + `behavior_check` LLM judge. | **Implemented & verified:** `tool_called` / `tool_called_in_turn` / `tool_not_called_in_turn` in `rule_based.go` against normalized `transcript.Transcript`. | **Implemented & verified:** `gemini_cli.tool_call` (`function_name`, `tool_type`, `mcp_server_name`) and `stream-json` `tool_use` (no built-in assertion engine). |
| 3 | **Tool arguments** | **Partially supported:** `script_invoked` checks command text; full argument schema/value assertions require custom `evals/grader.py` or LLM `behavior_check`. | **Implemented & verified (partial match):** `tool_called` supports `argsMatch` (`rule_based.go`), though strict schema/regex argument validation requires `script` judge. | **Implemented & verified (raw capture):** `function_args` emitted in `gemini_cli.tool_call` and `stream-json` `tool_use` (capture only, no evaluator). |
| 4 | **Execution ordering** | **Partially supported:** `trajectory.json` preserves step order, but `declarative_checks.py` has no sequence/ordering DSL; requires `grader.py` or `behavior_check` LLM judge. | **Partially supported:** Multi-turn `tool_called_in_turn` checks per-turn presence; intra-turn strict ordering (`inspect` before `build` before `deploy`) requires `script` judge. | **Implemented & verified (raw capture):** Ordered `stream-json` events and timestamps (`start_time`, `end_time`) in OTel logs (capture only). |
| 5 | **Error recovery** | **Implemented & verified:** `codex.txt`/`opencode.txt` normalizers preserve `status=failed` and `exit_code=` specifically for error-recovery checks; graded via `behavior_check` or `grader.py`. | **Partially supported:** Transcript records tool results and `retry_policy` retries whole cases, but deterministic "failed then recovered" sequence checks require `script` judge. | **Implemented & verified (raw capture):** Emits `success=false`, `error`, `error_type`, `chat.content_retry`, and `agent.recovery_attempt` (capture only). |
| 6 | **Final artifact correctness** | **Partially supported:** `file_exists`, `output_contains`, `output_matches` built-in; validating a deployable Python artifact (e.g. wheel/Dockerfile/JSON manifest schema) requires `grader.py`. | **Partially supported:** `expect` + `rule_based.go` support `files_exist`, `files_not_exist`, `file_contains`, `golden_file`; structural/semantic artifact validation requires `script` judge. | **Unsupported (host only):** `gemini_cli.file_operation` logs file ops (`create`/`read`/`update`), not contents or artifact validity; external harness must inspect workspace. |
| 7 | **Permissions & security** | **Implemented & verified:** Strongest statically (Tier 1: SkillSpector, Bandit, Semgrep, Gitleaks, Unicode smuggling, URL policy, PII/secrets) + Harbor Docker sandbox + `mcp_proof.py` SSRF checks. | **Partially supported:** Docker & OpenSandbox isolation + isolated home (`isolated_home.go`) + `${VAR}` MCP env resolution; no static skill security scanner. | **Implemented & verified (runtime):** Policy engine, `decision` (`accept`/`reject`/`auto_accept`), Docker/Seatbelt/Windows-`icacls` sandbox; `logPrompts` defaults to `true` (redaction risk). |
| 8 | **Runtime compatibility** | **Implemented & verified:** Tier 1 `harness-check` covers 7 harnesses (`claude-code`, `codex`, `copilot-cli`, `hermes`, `openclaw`, `opencode`, `pi`); Tier 3 runs 5 via Harbor. **No Gemini CLI.** | **Implemented & verified:** 5 built-in engines (`claude_code`, `codex`, `opencode`, `qodercli`, `qwen_code`) + `custom` local/HTTP engine; Windows requires bash target shell. **No Gemini CLI built-in.** | **Implemented & verified (single host):** Gemini CLI itself (Linux/macOS/Windows); supports `.agents/skills/` interoperable alias. |
| 9 | **Execution time** | **Documented (unverified):** Wall-clock timing tracked per trial (`trajectory_timing.py`); Tier 1 is ~1s, Tier 3 requires Docker + agent turns. | **Implemented & verified:** `SessionResult.DurationMs` and `timeout_seconds` per case; `none` runtime avoids container startup overhead. | **Implemented & verified:** `duration_ms` on `tool_call`, `api_response`, `agent.finish`, and `startup_stats`. |
| 10 | **Token usage** | **Implemented & verified:** `token_usage.py` records reported tokens and marks unreported fields as `unknown` rather than `0`. | **Implemented & verified:** `SessionResult.InputTokens` / `OutputTokens` and OTel metric export. | **Implemented & verified:** `api_response` (`input`, `output`, `cached_content`, `thoughts`, `tool`, `total`) and `stream-json` `result.stats`. |
| 11 | **Reproducibility** | **Implemented & verified:** Pinned agent versions in Harbor, Dockerfiles, `skill_digest`, `dataset-sufficiency-v1` (Wilson CI), seed/attempt controls. | **Implemented & verified:** Pinned `engine.version`, `docker`/`opensandbox` runtimes, `isolated_home`, `retry_policy`, `collect_artifacts`. | **Partially supported:** Model non-determinism; reproducible fixture execution requires Docker sandbox + explicit `approval_mode` + pinned CLI version. |
| 12 | **Regression detection** | **Implemented & verified:** `version_comparison.py` & `baseline_store.py` compare retained runs by `skill_digest` and revision; SARIF/JSON/Markdown CI gates. | **Implemented & verified:** `skill-up compare` + `gates.go` + Anthropic `benchmark.json`/`grading.json` + JUnit/HTML + GitHub Action (`action.yml`). | **Unsupported (host only):** No built-in eval suite runner or regression baseline store for skills. |

---

## 2. Technical Gap Analysis: Where Competitors Already Win vs. Where a Gap Exists

### Where Competitors Already Dominate (Do Not Rebuild)
1. **Static `SKILL.md` linting, security scanning, and multi-harness loader checks:** NVIDIA SkillEvaluator's Tier 1 (`SkillSpector`, Bandit, Semgrep, Gitleaks, Unicode smuggling, 7-harness `harness-check`) is deeply engineered and Apache-2.0 licensed. Rebuilding this from scratch is wasted effort.
2. **Generic multi-engine YAML runner + LLM-as-judge + HTML/JUnit reports:** Alibaba `skill-up` already provides a fast Go CLI, `eval.yaml`, `expect` pre-checks, `rule_based` + `script` + `agent_judge`, `compare`, and a GitHub Action.
3. **Paired "Skill Lift" (with-skill vs. without-skill) statistical benchmarking:** NVIDIA SkillEvaluator's Tier 3 Harbor pipeline already owns this workflow.

### Genuine Technical Gaps Uncovered in Source Inspection
1. **Gemini CLI is a blind spot for both competitors:** Neither NVIDIA SkillEvaluator (7 harnesses, 5 Harbor agents) nor Alibaba `skill-up` (5 engines) supports Gemini CLI out of the box—despite Gemini CLI having native `activate_skill` tool calls, `stream-json`, and OpenTelemetry GenAI/tool/token telemetry.
2. **Declarative Process, Sequence, and Artifact-Contract Assertions are Weak in Both:**
   - NVIDIA's `declarative_checks.py` has only 5 primitives (`script_invoked`, `command_succeeded`, `file_exists`, `output_matches`, `output_contains`).
   - Alibaba's `rule_based.go` has `tool_called` (existence + partial args), `files_exist`, and `output_contains/matches`.
   - Neither provides a **declarative contract** for:
     - **Strict execution ordering & invariants** (e.g., `inspect_project` must precede `build_artifact`; no `deploy` if `test` failed; avoid unnecessary/redundant tool calls).
     - **Prohibited operations & permission boundaries** (e.g., assert no network/write outside fixture, no unapproved tool calls).
     - **Structured artifact contracts** (e.g., validate generated `Dockerfile`, `pyproject.toml`, `dist/*.whl`, or JSON deployment manifest against a deterministic schema/validator without writing a bespoke `grader.py` or `script` for every case).
3. **Trace Normalization with Explicit Telemetry Epistemics:** Arche's core principle—*never claim to know what a host's trace does not expose* (`observed` vs. `absent` vs. `redacted` vs. `truncated` vs. `unknown`)—is partially echoed in NVIDIA's `unknown` token handling, but neither competitor models a clean, host-agnostic normalized event contract with explicit telemetry completeness states and capability/artifact provenance digests.

---

## 3. Final Recommendation

### 3.1 Should Arche Proceed with Its Original MVP?
**Conditional NO to the original broad framing; YES to a narrowed, re-positioned MVP.**

Proceeding with *"a Python-based YAML test runner with deterministic assertions, optional model grading, and GitHub Actions"* as originally framed would directly collide with `alibaba/skill-up` and `NVIDIA/SkillEvaluator`, both of which are active, Apache-2.0, and well ahead on general skill evaluation, static security scanning, and multi-engine support.

### 3.2 What Should Change in Positioning
- **Drop:** "Agent-skill testing CLI with YAML cases and CI" (already commoditized by `skill-up` and `SkillEvaluator`).
- **Adopt:** **Contract-driven behavioral & artifact verification for agent capabilities** — specifically focused on **process invariants (tool selection, argument schemas, ordering, prohibited actions), deterministic artifact validation, and verifiable execution provenance** in real agent runtimes, starting with Gemini CLI.
- Position Arche as **complementary** to static linters/scanners (like NVIDIA Tier 1) rather than a replacement for them.

### 3.3 First Host Selection
**Select `Gemini CLI` as the first host adapter** — *only* because:
1. It is unserved by both NVIDIA SkillEvaluator and Alibaba `skill-up`.
2. It exposes first-class `activate_skill` tool events, `stream-json` (`tool_use`/`tool_result`/`stats`), and `--telemetry-outfile` (OTel logs/metrics without requiring an external collector).
3. **Mandatory Phase 6 pre-conditions before committing:** Arche's adapter must explicitly solve (a) trusted-folder configuration so `.gemini/skills/` is not silently skipped (`skillManager.ts`), (b) non-interactive approval policy for `activate_skill` (`activate-skill.ts`), (c) Docker/disposable-fixture isolation (avoiding Windows `icacls` Low-integrity persistence), and (d) telemetry prompt/secret redaction.

### 3.4 Smallest Defensible Technical Wedge (v0.1)
Build the thinnest vertical slice that neither `SkillEvaluator` nor `skill-up` gives developers declaratively out of the box:
1. **Gemini CLI Headless + OTel/Stream-JSON Adapter:** Runs a capability in an isolated disposable fixture (or Docker) and captures raw `stream-json` + `--telemetry-outfile` + workspace filesystem snapshot.
2. **Normalized Event & Provenance Bundle:** Maps raw events into a versioned internal schema with explicit `observed | absent | redacted | unknown` states, plus SHA-256 digests of the capability, test spec, and output artifacts.
3. **Declarative Process & Artifact Contract Evaluator:**
   - **Activation:** `activate_skill` called (positive) / not called (negative).
   - **Process invariants:** required/prohibited tools, argument schema/pattern matching, **ordered sequence constraints** (`A before B`), and **call-budget / loop limits** (avoiding unnecessary operations).
   - **Artifact contracts:** file existence, JSON/YAML/TOML schema validation, and deterministic output checks.
4. **Regression Baseline Comparison:** Compare a run's normalized contract results and token/latency budgets against a retained baseline artifact.

### 3.5 What Should Explicitly Be Excluded from the MVP
- **No static `SKILL.md` security/lint/dedup suite** (defer to NVIDIA SkillEvaluator Tier 1 / SkillSpector).
- **No LLM-as-a-judge or multi-judge framework in v0.1** (deterministic contracts first; `skill-up` and `SkillEvaluator` already have LLM judges).
- **No multi-host adapter matrix in v0.1** (prove Gemini CLI end-to-end first).
- **No synthetic dataset generator or `skill-upper` evolution loop.**
- **No hosted dashboard, SaaS, or skill marketplace.**
- **No Windows native `icacls` sandbox execution** — use disposable directories with explicit risk labeling or Docker containers.
