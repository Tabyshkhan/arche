# Competitor & Technical Investigation: NVIDIA SkillEvaluator & Alibaba skill-up

**Date:** 3 December 2026  
**Scope:** Phase 1A technical investigation of direct open-source competitors in agent-skill evaluation.  
**Evidence standard:** All claims below distinguish between:
- **Implemented and verified** (directly observed in repository source code, schemas, or `pyproject.toml`/`go.mod` in this session)
- **Documented but not independently verified** (observed in official documentation/specs; not executed locally in this session)
- **Partially supported**
- **Unsupported**
- **Unknown**

---

## 1. Investigation A — NVIDIA SkillEvaluator

- **Repository:** [NVIDIA/SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator) (Apache-2.0, ~4,778 stars, active as of 3 Dec 2026)
- **Official Documentation:** [docs.nvidia.com/skills/skillevaluator](https://docs.nvidia.com/skills/skillevaluator)
- **Package / Stack:** Python `>=3.12,<3.15` (`pyproject.toml`, `version = "1.4.0"`), Click + Rich + Pydantic + PyYAML + Jinja2 + Bandit + `uv` (to run pinned SkillSpector in isolation). Optional `[llm]` and Harbor/NeMo Gym extras.

### 1.1 Source Code & Architecture

The codebase under `src/skillevaluator/` is organized into:
- **CLI & Reporting:** `cli.py`, `cli_core.py`, `cli_plugin_evaluation.py`, `cli_plugin_reporting.py`
- **Tier 1 (Static Validation & Security):** `tier1/commands.py`, `tier1/plugin_checks.py`, `validators/*` (`schema.py`, `hygiene.py`, `harness.py`, `security.py`, `secrets.py`, `code_risk.py`, `unicode_smuggle.py`, `pii_ownership.py`, `url_policy.py`, `mcp_static.py`, `rubric_eval.py`, `quality_score.py`, `plugin_schema.py`, `policy.py`)
- **Tier 2 (Semantic Overlap & Deduplication):** `tier2/commands.py`, `tier2/plugin_commands.py`, `tier2/results.py`, `validators/similarity.py`
- **Tier 3 (Live Agent Evaluation):** `tier3/commands.py`, `tier3/workflow.py`, `tier3/harbor/runner.py`, `tier3/harbor/secure_docker_environment.py`, `tier3/nemo_gym/runner.py`, `tier3/eval_core/` (`checks.py`, `declarative_checks.py`, `llm_judge.py`, `log_converters.py`, `codex_tool_call_normalizer.py`, `hermes_tool_call_normalizer.py`, `atif_helpers.py`, `plugin_signals.py`), `tier3/mcp_proof.py`, `tier3/version_comparison.py`, `tier3/baseline_store.py`, `tier3/decoys.py`

### 1.2 Supported Validation Tiers

1. **Tier 1 — Static Validation, Security & Harness Compatibility** (*Implemented and verified*):
   - Keyless/offline by default (`--tiers 1`).
   - Validates `SKILL.md` frontmatter/schema, hygiene, license, script linting (`bandit`), URL policy, Unicode smuggling (`unicode_smuggle.py`), secrets/PII, static MCP config (`mcp_static.py`), and `harness-check` compatibility.
   - Optional LLM rubric evaluation (`rubric_eval.py`) using providers such as NVIDIA Build or OpenAI.
2. **Tier 2 — Semantic Overlap & Deduplication** (*Implemented and verified*):
   - Requires embeddings/LLM; detects redundant content within a skill and overlapping guidance across a skill collection (`similarity.py`).
3. **Tier 3 — Live Agent Evaluation** (*Implemented and verified in code; execution not run locally*):
   - Paired baseline (no-skill) vs. treatment (with-skill) runs to compute **Skill Lift**.
   - Supports `evals/evals.json` (Agent Skills shape), native Harbor tasks (`evals/harbor/`), and custom graders (`evals/grader.py` / `evals/grader.sh`).
   - Enforces a `dataset-sufficiency-v1` reporting policy (requires >=10 distinct cases, >=1 negative case, Wilson 95% CI half-width <=0.20, >=10 paired cases; otherwise marks runs as *provisional*).

### 1.3 Harness Integrations

- **Static `harness-check`** (`src/skillevaluator/validators/harness.py`, `docs/harness-check.mdx`): Versioned static loader profiles for **7 harnesses**: `claude-code`, `codex`, `copilot-cli`, `hermes`, `openclaw`, `opencode`, and `pi`. Predicts whether a harness loads, degrades, or drops a skill (e.g., duplicate YAML keys, `$ARGUMENTS` substitution, size/folder limits). **Gemini CLI is not among the 7 static harness profiles.**
- **Live Tier 3 Execution** (`docs/agents-and-sandboxes.mdx`): Executed via **Harbor** (default) or **NeMo Gym** (experimental, Linux/macOS Docker with NVIDIA Build). Supported live agents: `claude-code` (2.1.292), `codex` (0.161.0), `opencode` (1.19.5), plus experimental `hermes` (v2026.9.24) and `pi` (1.6.0). **Gemini CLI is not a supported Tier 3 live agent.**

### 1.4 Evaluation Execution, Trace & Evidence Collection

- **Execution:** Harbor runs trials in Docker (default), local, or cloud backends (`tier3/harbor/runner.py`, `secure_docker_environment.py`). Custom environments can use `evals/environment/Dockerfile`, `docker-compose.yaml`, `mcp_servers.toml`, and `evals/files/` staged to `/workspace/input/`.
- **Trace Collection & Normalization:** Grades Harbor's ATIF `trajectory.json` (`atif_helpers.py`). If `trajectory.json` is missing or empty, reconstructs trajectories from agent logs (`claude-code.txt`, `cursor-cli.txt`, `cline.txt`, `opencode.txt`, `codex.txt`) via `log_converters.py` and normalizers (`codex_tool_call_normalizer.py`, `hermes_tool_call_normalizer.py`). Records `trajectory_source` and handles missing/unreported token fields as unknown rather than zero.
- **Deterministic Checks** (`tier3/eval_core/declarative_checks.py`): Supports 5 declarative check types: `script_invoked`, `command_succeeded`, `file_exists`, `output_matches` (with subprocess regex timeout protection), and `output_contains`. Beyond those 5, custom assertions require `evals/grader.py` or `evals/grader.sh` (`custom_grader_runner.py`).
- **LLM Judges** (`docs/tier3-grading.mdx`): `accuracy` (5 binary criteria: `ACTION_CORRECT`, `FACTUALLY_ACCURATE`, `TASK_ADDRESSED`, `ACTIONABLE`, `FORMAT_FOLLOWED`), `goal_accuracy`, `behavior_check`, and `skill_execution`.
- **MCP Proof** (`tier3/mcp_proof.py`): Performs bounded pre-run host probes (`initialize` + `tools/list`) on declared URL MCP servers with SSRF/DNS-rebinding protection and explicit `env_grants`, then correlates with in-agent `mcp_calls.by_server` (`used-successfully`, `called-no-success`, `not-loaded-in-agent`). Advisory only.
- **Version Comparison** (`tier3/version_comparison.py`, `baseline_store.py`): Compares retained with-skill runs by `evaluated_source` revision and `skill_digest`.

### 1.5 Security Checks & CI Integration

- **Security Checks:** Integrates **SkillSpector** (via `uv tool run`), **Bandit**, **Semgrep** rules (`config/semgrep_rules.yaml`), **Gitleaks**, PII/secrets detection, Unicode smuggling (`unicode_smuggle.py`), and URL policy (`url_policy.py`).
- **CI Integration** (`docs/ci-integration.mdx`, `ci/bundles/`): Ready-to-use GitHub Actions and GitLab CI templates, PR comment scripts (`ci/comment_report.py`), exit codes (`0` pass, `1` fail/error, `2` usage), and outputs in **JSON, Markdown, HTML, and SARIF** (for GitHub Code Scanning).

### 1.6 Extensibility & Limitations

- **Extensibility:** Custom graders (`evals/grader.py`/`.sh`), native Harbor task bundles (`evals/harbor/`), custom `Dockerfile`/MCP sidecars, and `tier3 import-traces` / `accept-traces`.
- **Limitations:**
  - **Heavyweight live setup:** Tier 3 requires Docker + Harbor + external agent CLI installation inside containers.
  - **No Gemini CLI support:** Neither Tier 1 `harness-check` nor Tier 3 Harbor execution supports Gemini CLI.
  - **Limited declarative process/argument assertions:** Built-in `declarative_checks.py` only has 5 check types (`script_invoked`, `command_succeeded`, `file_exists`, `output_matches`, `output_contains`). Complex tool-ordering, prohibited-tool, argument-schema, or artifact-content assertions require writing custom Python/shell graders (`grader.py`).
  - **Skill-centric vs. capability-contract-centric:** Assumes a `SKILL.md` folder; treats MCP servers as advisory probes (`mcp_proof.py`) rather than unified versioned I/O + permission contracts.
  - **Support posture:** Community-supported / best-effort with no SLA per official docs.

---

## 2. Investigation B — Alibaba `skill-up`

- **Repository:** [alibaba/skill-up](https://github.com/alibaba/skill-up) (Apache-2.0, ~1,541 stars, active as of 30 Nov 2026)
- **Official Documentation:** [alibaba.github.io/skill-up](https://alibaba.github.io/skill-up/)
- **Package / Stack:** Go `1.26.0` (`go.mod`), Cobra CLI, `yaml.v3`, `OpenSandbox` Go SDK (`v1.2.0`), OpenTelemetry Go SDK (`v1.47.0`), Anthropic & OpenAI Go SDKs, `action.yml` Docker-based GitHub Action.

### 2.1 Source Code & Architecture

The Go codebase is cleanly modularized under `cmd/` and `internal/` + `pkg/`:
- **CLI:** `cmd/skill-up/main.go`, `internal/cli/` (`init`, `validate`, `listcases`, `run`, `report`, `compare`, `debug`, `judge_debug`, `import`)
- **Config & Schema:** `internal/config/` (`schema.go`, `loader.go`, `judge_plan.go`, `mcp_merge.go`, `customengine.go`)
- **Agent Engines:** `internal/agent/` (`agent.go`, `factory.go`, `capabilities.go`, `claude_code.go`, `codex.go`, `opencode.go`, `qodercli.go`, `qwen_code.go`, `custom.go`, `custom_http.go`, `custom_local.go`, `isolated_home.go`)
- **Execution Runtimes:** `internal/runtime/` (`runtime.go`, `none.go`, `docker.go`, `opensandbox.go`, `isolated_home.go`)
- **MCP:** `internal/mcp/` (`provisioner.go`, `mock_server.go`)
- **Evaluation & Judging:** `internal/evaluator/` (`multiturn.go`, `multi_judge.go`, `plan.go`), `internal/judge/` (`expect.go`, `rule_based.go`, `script.go`, `agent_judge.go`, `aggregation.go`, `argument_matching_test.go`)
- **Transcript & Observability:** `pkg/transcript/transcript.go`, `internal/observability/observability.go`, `schemas/evalevent/v1/*.schema.json`, `schemas/skill-observation/v1alpha1/observation.schema.json`
- **Reporting & Comparison:** `internal/report/` (`json.go`, `junit.go`, `html.go`, `markdown.go`, `grading.go`, `benchmark.go`, `benchmark_anthropic.go`), `internal/compare/` (`compare.go`, `gates.go`, `set.go`)

### 2.2 YAML Evaluation Schema (`eval.yaml` & `cases/*.yaml`)

- Verified in `docs/guide/writing-evals.md` and `internal/config/schema.go`:
  - `schema_version: v1alpha1`
  - `environment`: `type: none | opensandbox | docker`
  - `mcp.servers`: list of servers with `mode: real | mocked`, `transport: http | stdio`, `config_ref`
  - `skills`: `source: local_path`, `path`, `include`/`exclude` doublestar globs
  - `engine`: `name` (`claude_code`, `codex`, `opencode`, `qodercli`, `qwen_code`, or custom), optional `version`, `model` (`provider`, `name`, `base_url`), `kwargs`
  - `cases`: `files`, `defaults` (`timeout_seconds`, `max_turns`, `collect_artifacts`, `expect`, `parallelism`, `retry_policy`)
- Supports **multi-turn** evaluation via `SessionResumer` (`RunTurn`) and `internal/usersimulator/simulator.go`.

### 2.3 Agent Engine Interface & Execution Environments

- **Agent Engine Interface** (`internal/agent/agent.go`, `capabilities.go`):
  - Built-in adapters: `claude_code`, `codex`, `opencode`, `qodercli`, `qwen_code`. **Gemini CLI is not a built-in engine** (though `custom` local/HTTP engine adapters exist in `custom_local.go` / `custom_http.go`).
  - Windows note (`requireBashTargetShell`): Agent CLI execution on Windows requires a bash-compatible target shell (`ErrAgentRequiresBash`).
  - `SessionResult` captures `Engine`, `AppliedProtocol`, `RequestedModel`/`AppliedModel`, `Version`, `SessionID`, `ExitCode`, `DurationMs`, `Turns`, `InputTokens`, `OutputTokens`, `FinalMessage`, `Transcript`, `Artifacts`.
- **Execution Environments** (`internal/runtime/`):
  - `none`: Host local execution (with `AgentHomeTemporary` / `isolated_home.go` option).
  - `docker`: Containerized execution (`docker.go`).
  - `opensandbox`: Alibaba OpenSandbox SDK (`opensandbox.go`).

### 2.4 MCP Integration

- **Provisioner & Mock Server** (`internal/mcp/provisioner.go`, `mock_server.go`):
  - Supports both `real` (requiring non-interactive env-var auth via `${VAR}`) and `mocked` MCP servers.
  - `ValidateMockedFixtures` validates mocked MCP fixtures without starting real servers.

### 2.5 Grading Architecture

Three-layer grading pipeline verified in `internal/judge/`:
1. **`expect` Pre-check** (`internal/judge/expect.go`): Zero-cost deterministic gate before any judge runs. Supports: `must_contain`, `must_not_contain`, `exit_code`, `files_exist`, `files_not_exist`, `golden_file`, `file_contains`. Distinguishes access errors (`Error *string`) from assertion failures.
2. **Rule-Based Judge** (`internal/judge/rule_based.go`): Evaluates `failure` rules first (short-circuit on match), then `success` rules. Supported rule types:
   - `output_contains` (`all`/`any`/`not`)
   - `output_matches` (regex)
   - `exit_code`
   - `tool_called` (name + optional partial `args` match via `argsMatch`)
   - `files_exist` / `files_not_exist`
   - Multi-turn rules: `turn_response_contains`, `turn_response_not_contains`, `tool_called_in_turn`, `tool_not_called_in_turn`
   - **Notable gap:** No built-in declarative rule for **tool ordering/sequence** (beyond per-turn), **prohibited tool** (outside `failure` + `tool_called` workaround), **retry/loop bounds**, or **structured artifact schema validation** (e.g., JSON/YAML schema check).
3. **Script Judge** (`internal/judge/script.go`): Runs arbitrary user script in the case workspace with `EVAL_TRANSCRIPT_PATH`, `EVAL_FINAL_MESSAGE`, `EVAL_EXIT_CODE` (exit 0 = PASS; supports structured metrics envelope).
4. **Agent Judge & Multi-Judge** (`internal/judge/agent_judge.go`, `internal/evaluator/multi_judge.go`, `aggregation.go`): LLM/agent-based grading with multi-judge aggregation.

### 2.6 Reports, Benchmarking & CI Integration

- **Reports** (`internal/report/`): Emits JSON, JUnit XML, Markdown, HTML (`report.html`, `review.html`), and Anthropic-compatible `grading.json` and `benchmark.json` (`benchmark_anthropic.go`).
- **Comparison & Regression Gates** (`internal/compare/compare.go`, `gates.go`): `skill-up compare` compares runs and applies regression gates; `evalevent/v1` JSON schemas define structured run/case/iteration events.
- **CI Integration** (`action.yml`, `docs/guide/ci-maintenance.md`): Official composite/Docker GitHub Action (`action.yml`) with pinned GHCR image digest, exit codes, and JUnit/HTML/JSON artifacts.
- **Evolution Loop (`skill-upper`)**: Companion workflow (`schemas/skill-observation/v1alpha1/observation.schema.json`) for diagnosing failures and repairing/expanding cases.

### 2.7 Limitations

- **No native Gemini CLI engine:** Requires building/maintaining a `custom` engine adapter.
- **No static security/harness validation tier:** Unlike NVIDIA SkillEvaluator, `skill-up` does not perform static `SKILL.md` security scanning (secrets, PII, Unicode smuggling, Bandit/Semgrep) or multi-harness loader compatibility checks.
- **Process/ordering assertions are coarse:** `tool_called` checks existence + partial args; strict step ordering, prohibited-tool policies, and permission-violation checks are not first-class declarative rules (must be hand-coded in `script` judges).
- **Windows friction:** Built-in agent CLI execution on Windows requires a bash target shell (`ErrAgentRequiresBash`).
- **Telemetry/unknowns:** Captures `Transcript` and `InputTokens`/`OutputTokens` per adapter, but does not model OpenTelemetry GenAI spans or explicitly distinguish truncated/redacted vs. absent host telemetry across heterogeneous hosts.
