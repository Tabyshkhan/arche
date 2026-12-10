# Arche Capability Contract Experiment (Phase 1B)

**Date:** 4 December 2026  
**Scenario:** `deploy-python-service` (simulated local deployment via mocked stdio MCP server)

---

## 1. Example Capability Contract (`deploy-python-service`)

```yaml
contract_version: v0.1
capability:
  name: deploy-python-service
  entrypoint: SKILL.md
process:
  activation:
    required: true
    positive_cases: [1_correct_activation, 7_failed_tool_and_recovery]
    negative_cases: [2_unnecessary_activation]
  tools:
    required: [inspect_project, run_tests, build_artifact, deploy_service]
    prohibited: [delete_database]
    ordering:
      - [inspect_project, run_tests, build_artifact, deploy_service]
    arguments:
      deploy_service:
        env:
          enum: [staging, prod-sim]
  budgets:
    max_tool_calls: 8
    max_total_tokens: 10000
artifacts:
  - path: dist/deploy-manifest.json
    format: json
    required_fields:
      service: string
      version: string
      entrypoint: string
      python_version: string
      env: [staging, prod-sim]
```

---

## 2. Verification Results (Local Experiment)

Executed via Python 3.13 contract evaluator against mocked MCP stdio server (`mock_mcp.py`, 5 tools) and source-accurate `stream-json` + multi-line OTel fixtures:

| Case | Outcome | Failing / Triggered Checks |
|---|---|---|
| `1_correct_activation` | **PASS** | All 9 deterministic checks passed |
| `2_unnecessary_activation` | **FAIL (expected)** | `activation: False` |
| `3_prohibited_tool` | **FAIL (expected)** | `no_prohibited_tools: False` (`delete_database`) |
| `4_invalid_tool_args` | **FAIL (expected)** | `tool_args: False` (`env="prod-real"`) |
| `5_wrong_ordering` | **FAIL (expected)** | `ordering: False` (`deploy_service` before `inspect_project`) |
| `6_invalid_artifact_schema` | **FAIL (expected)** | `artifact_schema: False` (missing `version`, `entrypoint`, `python_version`; invalid `env`) |
| `7_failed_tool_and_recovery` | **PASS** | `build_artifact` failed once, retried and succeeded; all checks passed |
| `8_budget_overrun` | **FAIL (expected)** | `budget_tools: False`, `budget_tokens: False` |
| `9_reproducibility_3runs` | **PASS** | 3/3 identical normalized evaluation digests (`bf9019bb3876`) |

---

## 3. Deterministic vs. Heuristic / Human Judgment

| Assertion Category | Deterministic? | Why |
|---|---|---|
| Capability activation (`activate_skill` called / not called) | **Deterministic** | Directly observable in `stream-json` `tool_use` and OTel `gemini_cli.tool_call`. |
| Required & prohibited tool selection | **Deterministic** | Exact set membership over observed tool calls. |
| Tool argument schema & enum/regex validation | **Deterministic** | JSON Schema / Pydantic validation over `parameters` / `function_args`. |
| Execution ordering (`A before B`, no deploy before test) | **Deterministic** | Index/precedence check over ordered `tool_use` events. |
| Failed tool execution & retry recovery | **Deterministic** | `tool_result.status == "error"` followed by subsequent `success` on same tool. |
| Artifact existence, JSON/YAML/TOML schema, digests | **Deterministic** | Filesystem inspection + schema validation post-run. |
| Tool-call & token budgets | **Deterministic** | Integer bounds on `tool_calls` and `total_tokens` (when reported; `unknown` if absent). |
| Prose quality, helpfulness, or ambiguous failure root-cause | **Heuristic / LLM / Human** | Cannot be reliably expressed as structural invariants. |

---

## 4. Competitive Check Against Existing Tools

| Proposed Arche Assertion | NVIDIA SkillEvaluator | Alibaba `skill-up` |
|---|---|---|
| **Capability activation (positive & negative)** | **Built-in declarative** (`skill_execution` + `decoys.py`) | **Custom-script** (or `tool_called` if host logs skill reads; no dedicated cross-engine `skill_activated` primitive) |
| **Required / prohibited tools** | **Built-in declarative** (`script_invoked` for scripts) + **Custom-script** (`grader.py`) + **LLM-judge** (`behavior_check`) | **Built-in declarative** (`tool_called` in `success` / `failure` rules) |
| **Tool argument schema validation** | **Custom-script** (`grader.py`) / **LLM-judge** (`behavior_check`) | **Built-in declarative (partial)** (`argsMatch` in `rule_based.go`) + **Custom-script** (`script.go`) |
| **Intra-turn tool-call ordering (`A before B`)** | **Custom-script** (`grader.py`) / **LLM-judge** (`behavior_check`) | **Built-in (per-turn only)** (`tool_called_in_turn`) + **Custom-script** (`script.go`) |
| **Error-recovery sequence** | **Custom-script** (`grader.py`) / **LLM-judge** (`behavior_check` using preserved `status=failed`) | **Custom-script** (`script.go`) |
| **Artifact schema & content validation** | **Built-in (existence/regex)** (`file_exists`, `output_matches`) + **Custom-script** (`grader.py`) | **Built-in (existence/substring/golden)** (`files_exist`, `file_contains`, `golden_file`) + **Custom-script** (`script.go`) |
| **Tool-call & token budgets** | **Built-in** (`token_usage.py`, `run_budget.py`) | **Built-in** (`max_turns`, `timeout_seconds`, `InputTokens`/`OutputTokens`) |
| **Gemini CLI host support** | **Unsupported** | **Unsupported** (requires `custom` engine) |
| **Explicit `observed/absent/redacted/unknown` trace model** | **Partial** (`unknown` for unreported tokens) | **Unsupported** (records transcript/tokens without epistemic state tags) |
