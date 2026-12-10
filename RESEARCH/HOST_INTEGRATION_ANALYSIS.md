# Host Integration Analysis: Gemini CLI

**Date:** 3 December 2026  
**Target Host:** [google-gemini/gemini-cli](https://github.com/google-gemini/gemini-cli) (Apache-2.0, ~109.5k stars, active as of 3 Dec 2026)  
**Official Documentation:** [geminicli.com/docs](https://geminicli.com/docs/)  
**Purpose:** Determine whether Gemini CLI is a viable first host adapter for Arche, exactly what runtime evidence can be collected, how it is collected, and what requires additional instrumentation.

---

## 1. Headless Execution

- **Source:** `docs/cli/headless.md`, `packages/cli/src/nonInteractiveCli.ts` (*Implemented and verified in source/docs*).
- **Invocation:** Triggered automatically in non-TTY environments or via `-p` / `--prompt`.
- **Output Formats (`--output-format`):**
  - `text`: Plain text response.
  - `json`: Single JSON object with `response` (string), `stats` (token usage & API latency metrics), and optional `error`.
  - `stream-json`: Newline-delimited JSON (JSONL) stream emitting typed events:
    - `init` (session ID, model)
    - `message` (user/assistant chunks)
    - `tool_use` (tool call requests with arguments)
    - `tool_result` (output from executed tools)
    - `error` (non-fatal warnings/system errors)
    - `result` (final outcome with aggregated statistics and per-model token usage breakdowns)
- **Exit Codes:**
  - `0`: Success
  - `1`: General error or API failure
  - `42`: Input error (invalid prompt or arguments)
  - `53`: Turn limit exceeded

---

## 2. Agent Skills Support & Discovery Caveats

- **Source:** `docs/cli/skills.md`, `packages/core/src/skills/skillManager.ts`, `packages/core/src/tools/activate-skill.ts` (*Implemented and verified in source*).
- **Discovery Precedence (lowest to highest):**
  1. Built-in skills
  2. Extension skills
  3. User skills (`~/.gemini/skills/` or `~/.agents/skills/` alias)
  4. Workspace skills (`.gemini/skills/` or `.agents/skills/` alias)
- **Activation Lifecycle:**
  1. Skill `name` and `description` are injected into the system prompt at session start.
  2. Model invokes the `activate_skill` tool (`ACTIVATE_SKILL_TOOL_NAME = 'activate_skill'`) with `{ "name": "<skill-name>" }`.
  3. Upon approval, `SKILL.md` body and folder structure are injected into conversation history, and the skill directory is added to allowed file paths.
- **Critical Integration Caveats for Arche:**
  1. **Silent Workspace Skill Suppression (`skillManager.ts:86-91`):**
     If `isTrusted` is `false`, `SkillManager.discoverSkills()` logs a debug message (`"Workspace skills disabled because folder is not trusted."`) and **returns early without loading `.gemini/skills/` or `.agents/skills/`**. In disposable test fixtures or CI workspaces, Arche **must** either configure trusted-folder state or explicitly handle workspace trust, otherwise workspace skills will silently fail to appear.
  2. **Skill Activation Requires Confirmation (`activate-skill.ts:69-105`):**
     For non-built-in skills, `ActivateSkillToolInvocation.getConfirmationDetails()` returns a `ToolCallConfirmationDetails` (`type: 'info'`) prompt. In headless/CI runs, Arche must configure an appropriate approval mode or policy rule so `activate_skill` is not rejected or blocked awaiting interactive input.

---

## 3. Tool Execution, Approval, and Policy

- **Source:** `docs/cli/telemetry.md`, `packages/cli/src/config/policy.ts`, `packages/core/src/tools/activate-skill.ts` (*Implemented and verified*).
- Every tool call passes through a confirmation/policy layer (`MessageBus` / policy engine).
- Each tool execution records `decision` (`"accept"`, `"reject"`, `"auto_accept"`, or `"modify"`), `tool_type` (`"native"` or `"mcp"`), `success`, `duration_ms`, and optional `error` / `error_type`.
- **CI Implication:** Non-interactive runs require explicit approval configuration (e.g., `--approval-mode` / policy rules) scoped to a disposable sandbox so that legitimate skill/tool calls succeed without enabling unrestricted host access.

---

## 4. OpenTelemetry Traces, Logs, Metrics & Token Accounting

- **Source:** `docs/cli/telemetry.md` (*Documented; configuration & event schemas verified in docs*).
- **Configuration (`settings.json` / Env / Flags):**
  - Disabled by default (`GEMINI_TELEMETRY_ENABLED=false`).
  - Detailed attribute tracing disabled by default (`GEMINI_TELEMETRY_TRACES_ENABLED=false`).
  - Local file export supported without an external collector via `GEMINI_TELEMETRY_OUTFILE` / `--telemetry-outfile <path>` (writes OTel logs/metrics to a local file, e.g., `.gemini/telemetry.log`).
  - OTLP export supported over `grpc` or `http` (`GEMINI_TELEMETRY_OTLP_ENDPOINT`, default `http://localhost:4317`).
  - **Privacy / Security Warning:** `GEMINI_TELEMETRY_LOG_PROMPTS` defaults to `true`. Raw telemetry may contain full prompts, model responses, and tool arguments (potentially secrets). Arche must treat raw telemetry files as sensitive and redact/bound retention.
- **Key Emitted Events:**
  - `gemini_cli.config`: model, `sandbox_enabled`, `approval_mode`, `mcp_servers`, `mcp_tools`, `output_format`, `auth_type`, `worktree_active`, optional GitHub CI env metadata (`github_workflow_name`, `github_pr_number`, etc.).
  - `gemini_cli.user_prompt`: `prompt_id`, `prompt_length`, `prompt` (if `logPrompts` enabled).
  - `gemini_cli.tool_call`: `function_name`, `function_args`, `duration_ms`, `success`, `decision`, `error`, `error_type`, `prompt_id`, `tool_type` (`native`/`mcp`), `mcp_server_name`, `content_length`, `start_time`, `end_time`, `metadata`.
  - `gemini_cli.file_operation`: `tool_name`, `operation` (`create`/`read`/`update`), `lines`, `mimetype`, `extension`.
  - `gemini_cli.api_request` & `gemini_cli.api_response`: `model`, `status_code`, `duration_ms`, `input_token_count`, `output_token_count`, `cached_content_token_count`, `thoughts_token_count`, `tool_token_count`, `total_token_count`, `finish_reasons`.
  - `gen_ai.client.inference.operation.details`: OTel GenAI semantic convention attributes (`gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, etc.).
  - `gemini_cli.agent.start` / `gemini_cli.agent.finish`: `agent_id`, `agent_name`, `duration_ms`, `turn_count`, `terminate_reason`.
  - `gemini_cli.chat.content_retry` / `gemini_cli.agent.recovery_attempt`: retry and recovery telemetry.
- **Common Attributes on All Telemetry:** `session.id`, `installation.id`, `active_approval_mode`, `user.email` (when authenticated).
- **Token Accounting:** Available both in `--output-format json|stream-json` (`stats` / `result` event) and in `gemini_cli.api_response` telemetry events (including cached, thoughts, and tool token counts).

---

## 5. Session Handling & MCP Integration

- **Session Handling:** Each invocation generates a `session.id` and per-prompt `prompt_id`, enabling correlation of `api_request`, `api_response`, `tool_call`, and `file_operation` events.
- **MCP Integration:** `packages/core/src/mcp/` supports OAuth, service account impersonation, stored tokens, and keychain/hybrid token storage. Startup `gemini_cli.config` logs `mcp_servers`, `mcp_servers_count`, `mcp_tools`, and `mcp_tools_count`, and `gemini_cli.tool_call` tags `tool_type: "mcp"` and `mcp_server_name`.

---

## 6. Sandbox Functionality & Windows Considerations

- **Source:** `docs/cli/sandbox.md` (*Documented*).
- **Modes (`-s` / `GEMINI_SANDBOX`):**
  - **Container-based (`docker` / `podman`):** Mounts current working directory at the exact same absolute path inside `ghcr.io/google/gemini-cli:latest` (or custom `.gemini/sandbox.Dockerfile` / `GEMINI_SANDBOX_IMAGE`). Best option for CI and cross-platform isolation.
  - **macOS Seatbelt (`sandbox-exec`):** Built-in profiles (`permissive-open`, `restrictive-proxied`, etc.).
  - **Windows Native Sandbox:** Uses `icacls` to set **Low Mandatory Level** on files/directories. **Important side effect:** these integrity level changes persist on the filesystem after the session ends unless manually reset (`icacls <path> /setintegritylevel Medium`), making disposable fixture directories or Docker strongly preferred on Windows.

---

## 7. CI Suitability & Evidence Collectability Matrix

### 7.1 CI Suitability Assessment
- **Strengths:** Native `--output-format stream-json`, deterministic exit codes (`0`, `1`, `42`, `53`), `--telemetry-outfile` needing no external collector, explicit `activate_skill` tool calls, rich per-tool and per-API-turn token/latency telemetry, and Docker sandbox support.
- **Risks / Friction:**
  1. Workspace skill loading depends on folder trust (`isTrusted`).
  2. `activate_skill` and shell/file tools require non-interactive approval configuration.
  3. Authentication in CI requires non-interactive API key / Vertex AI / service account credentials (OAuth interactive login is unsuitable for CI).
  4. `GEMINI_TELEMETRY_OUTFILE` writes raw OTel JSON objects; Arche must parse and correlate them by `session.id` / `prompt_id` and isolate per-case output files.

### 7.2 Evidence Collectability Summary

| Evidence Need | Native Availability in Gemini CLI | Collection Mechanism | Additional Instrumentation Needed by Arche |
| :--- | :--- | :--- | :--- |
| **Skill Discovery** | Partially native | `skillManager.ts` loads skills, but does not emit a dedicated "discovered skills list" OTel event | Pre-flight check / fixture verification + verify `isTrusted` & `activate_skill` availability |
| **Skill Activation** | **Native** | `gemini_cli.tool_call` (`function_name == "activate_skill"`, `function_args.name`, `success`, `decision`) & `stream-json` `tool_use`/`tool_result` | Normalize `activate_skill` events into Arche's `SkillActivated` event; detect missed/false activation |
| **Tool Selection & Args** | **Native** | `gemini_cli.tool_call` (`function_name`, `function_args`, `tool_type`, `mcp_server_name`) & `stream-json` `tool_use` | Schema/argument assertion engine & sequence/ordering evaluator |
| **Execution Ordering & Retries** | **Native** | Ordered `tool_use` stream + `start_time`/`end_time` + `gemini_cli.chat.content_retry` / `agent.recovery_attempt` | Normalize sequence & compute retry/loop counts |
| **Tool Exit/Error & Recovery** | **Native** | `gemini_cli.tool_call` (`success`, `error`, `error_type`) & `stream-json` `tool_result` | Correlate failed tool call -> subsequent recovery call |
| **Token Usage & Latency** | **Native** | `gemini_cli.api_response` (input/output/cached/thoughts/tool tokens, `duration_ms`) & `stream-json` `result.stats` | Aggregate per case and enforce budget thresholds |
| **Workspace Artifacts & Diffs** | **External to telemetry** | `gemini_cli.file_operation` logs *that* a file was created/read/updated, not its contents or schema validity | Arche runner must snapshot/inspect the disposable workspace filesystem before & after run |
| **Skill/Host/Spec Provenance** | **Partial** | `gemini_cli.config` logs `model`, `sandbox_enabled`, `approval_mode` | Arche must compute & record capability digest (SHA-256 of `SKILL.md` + assets), CLI version, test spec version, and artifact digests |
