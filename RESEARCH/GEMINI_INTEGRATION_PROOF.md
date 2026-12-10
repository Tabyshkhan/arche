# Gemini CLI Integration Proof (Phase 1B)

**Date:** 4 December 2026  
**Environment:** Windows (Python `3.13.17`, Node `v26.14.0`, `uv 0.13.12`, Git `2.56.1`)  
**Execution Status:** **Partially Blocked (Live Gemini CLI Not Installed & No Credentials)**

> [!IMPORTANT]
> **Honest Scope Disclosure:** `gemini` CLI is **not installed** on this workstation (`gemini: NOT FOUND`), and all Gemini/GCP credential variables (`GEMINI_API_KEY`, `GOOGLE_API_KEY`, `GOOGLE_APPLICATION_CREDENTIALS`, `GOOGLE_CLOUD_PROJECT`) are **unset**. Per Phase 1B constraints (*do not install permanent dependencies; do not use real credentials*), live LLM invocations of `gemini` were **not** executed. Instead, this proof combines:
> 1. **Direct source verification** of `google-gemini/gemini-cli` (`packages/core/src/output/types.ts`, `stream-json-formatter.ts`, `telemetry/file-exporters.ts`, `telemetry/trace.ts`, `skills/skillManager.ts`, `tools/activate-skill.ts`, `cli/src/config/trustedFolders.ts`).
> 2. **Live local execution** of a disposable `deploy-python-service` fixture, a real JSON-RPC 2.0 stdio mocked MCP server, a concatenated multi-line OTel JSON parser, an artifact schema validator, and a contract evaluator in Python 3.13.

---

## 1. Experiment Setup

- **Disposable Fixture:** Temporary directory created via `tempfile.mkdtemp(prefix="arche_p1b_")` and deleted in `finally` (`shutil.rmtree`).
- **Mocked MCP Server (`mock_mcp.py`):** JSON-RPC 2.0 over stdio exposing 5 tools:
  - `inspect_project` (returns `service`, `python`, `entrypoint`)
  - `run_tests` (returns `passed: 3, failed: 0`)
  - `build_artifact` (supports `simulate_fail: true` for recovery testing)
  - `deploy_service` (accepts `env`, simulates deployment)
  - `delete_database` (prohibited destructive tool)
- **Expected Artifact (`dist/deploy-manifest.json`):** JSON with required non-empty string fields `service`, `version`, `entrypoint`, `python_version`, and `env` in `{"staging", "prod-sim"}`.

### Target Gemini CLI Invocation & Config (Verified Against Source/Docs)
```powershell
$env:GEMINI_TELEMETRY_ENABLED = "true"
$env:GEMINI_TELEMETRY_TRACES_ENABLED = "true"
$env:GEMINI_TELEMETRY_OUTFILE = "<case_tmp>/telemetry.jsonl"
$env:GEMINI_TELEMETRY_LOG_PROMPTS = "false"   # privacy-preserving default for Arche
gemini -p "<scenario_prompt>" --output-format stream-json --sandbox docker
```

---

## 2. Results by Experiment (1–10)

| # | Experiment | Local Harness + Mocked MCP Result | Live Gemini CLI Status | Notes |
|---|---|---|---|---|
| 1 | **Correct capability activation** | **PASS** (`activate_skill` observed with `name="deploy-python-service"`) | **Unknown (blocked)** | Source confirms `activate_skill` emits `tool_use` + `gemini_cli.tool_call`. |
| 2 | **Unnecessary capability activation** | **FAIL (caught)** (`activation: False` when `expect_activation=False`) | **Unknown (blocked)** | Deterministic check catches false-positive `activate_skill` calls. |
| 3 | **Required & prohibited tool selection** | **FAIL (caught)** (`no_prohibited_tools: False` when `delete_database` called) | **Unknown (blocked)** | Deterministic check over `tool_use` stream. |
| 4 | **Tool argument validation** | **FAIL (caught)** (`tool_args: False` when `env="prod-real"`) | **Unknown (blocked)** | `ToolUseEvent.parameters` and `gemini_cli.tool_call.function_args` carry args. |
| 5 | **Required tool-call ordering** | **FAIL (caught)** (`ordering: False` when `deploy_service` precedes `inspect_project`) | **Unknown (blocked)** | `stream-json` emits `tool_use` in execution order. |
| 6 | **Artifact schema & content validation** | **FAIL (caught)** (`artifact_schema: False` on invalid `bad-manifest.json`) | **Verified locally** | Telemetry only logs `gemini_cli.file_operation`, not contents; runner must inspect disk. |
| 7 | **Failed tool execution & recovery** | **PASS** (`build_artifact` error followed by retry success) | **Unknown (blocked)** | `ToolResultEvent.status == "error"` + subsequent `success` verified in harness. |
| 8 | **Tool-call budgets & token usage** | **FAIL (caught)** (`budget_tools: False`, `budget_tokens: False` at limits 3 / 500) | **Unknown (blocked)** | `ResultEvent.stats.total_tokens` & `gemini_cli.api_response` carry token totals. |
| 9 | **Repeated-run reproducibility** | **PASS (deterministic evaluator)** across 3 runs (`digest=bf9019bb3876`) | **Unknown (blocked)** | Evaluator is 100% deterministic; live LLM variance requires live runs. |
| 10 | **Headless CI with safe permissions** | **Verified in source** (`trustedFolders.ts`, `activate-skill.ts`) | **Unknown (blocked)** | Requires explicit trusted-folder config + scoped approval policy + Docker sandbox. |

---

## 3. Evidence Collectability Matrix (`stream-json` vs. `--telemetry-outfile` vs. Workspace)

| Field / Evidence | `stream-json` | `--telemetry-outfile` (OTel) | Workspace Inspection | Classification |
|---|---|---|---|---|
| `session_id` | `init.session_id` | `session.id` common attr | N/A | `observed` (source-verified) |
| `prompt_id` | Absent | `gemini_cli.user_prompt` / `tool_call` | N/A | `observed` in OTel only |
| `activate_skill` call & name | `tool_use` (`tool_name`, `parameters`) | `gemini_cli.tool_call` (`function_name`, `function_args`) | N/A | `observed` |
| `tool_id` (pair call to result) | `tool_use.tool_id` -> `tool_result.tool_id` | Absent | N/A | `observed` in `stream-json` only |
| `decision` (`accept`/`reject`/`auto_accept`) | Absent | `gemini_cli.tool_call.decision` | N/A | `observed` in OTel only |
| `tool_type` (`native`/`mcp`) & `mcp_server_name` | Absent | `gemini_cli.tool_call` | N/A | `observed` in OTel only |
| `tool_result.output` / `error` | `tool_result.output` / `error` | `success`, `error`, `error_type` (truncated >10k chars in `trace.ts`) | N/A | `observed` (may be `redacted`/truncated) |
| Token breakdown (`cached`, `thoughts`, `tool`) | `result.stats` (`cached`, `input`, `output`, `total`) | `gemini_cli.api_response` (includes `thoughts_token_count`, `tool_token_count`) | N/A | `observed` |
| `approval_mode` & `sandbox_enabled` | Absent | `gemini_cli.config` | N/A | `observed` in OTel only |
| Artifact file contents & schema validity | Absent | Absent (`file_operation` logs path/op only) | **Required** | `observed` via runner disk check |
| Discovered skills list | Absent | Absent | Pre-flight check | `unknown` in telemetry |

### Source Differences & Correlation Limitations
1. **Multi-line JSON in `--telemetry-outfile` (`file-exporters.ts`):** `FileSpanExporter`, `FileLogExporter`, and `FileMetricExporter` append 2-space-indented JSON objects (`safeJsonStringify(data, 2) + '\n'`) to the same file. Line-by-line `jsonl` parsing fails; a streaming `JSONDecoder.raw_decode` parser is required (verified in our experiment: `OTEL_MULTILINE_PARSER_VERIFIED: 2 objects`).
2. **Split identifiers:** `stream-json` has `tool_id` to pair `tool_use` and `tool_result`, while OTel `gemini_cli.tool_call` has `decision`, `tool_type`, `mcp_server_name`, and `prompt_id` but not `tool_id`. Correlating them requires matching `(function_name, timestamp/order)` within a `session_id`.
3. **Truncation:** `truncateForTelemetry()` (`trace.ts`) truncates values >10,000 characters with `...[TRUNCATED: original length N]`.

---

## 4. Security & CI Findings

1. **Workspace Trust Gate (`skillManager.ts:86-91`):** If `isTrusted` is `false`, `SkillManager.discoverSkills()` silently returns early and skips `.gemini/skills/` and `.agents/skills/`. CI and disposable fixtures must explicitly configure folder trust (`trustedFolders.ts` / `isHeadlessMode`), or workspace skills will silently not load.
2. **Skill Activation Consent (`activate-skill.ts:69-105`):** Non-built-in skills trigger `ToolCallConfirmationDetails` (`type: 'info'`). Headless CI must configure a scoped approval policy (never global `--yolo` on untrusted code without a container sandbox).
3. **Telemetry Privacy:** `GEMINI_TELEMETRY_LOG_PROMPTS` defaults to `true`. Arche must set `GEMINI_TELEMETRY_LOG_PROMPTS=false` by default and treat raw `telemetry-outfile` and `stream-json` logs as sensitive (they still contain `function_args` and `tool_result.output`).
4. **Windows Sandbox Side Effect (`docs/cli/sandbox.md`):** Windows native sandbox uses `icacls` to persist Low Mandatory Level integrity on workspace files. On Windows, Arche should use isolated disposable temp directories or Docker containers, not the Windows native `icacls` sandbox.
