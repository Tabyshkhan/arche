# Arche v0.1 — Normalized Event Model Specification

**Status:** Revised (Phase 2.2 Specification — Final Product Owner review corrections applied)  
**Event Schema Version:** `"0.1"`

---

## 1. Purpose & Design Goals

Arche normalizes host-specific raw outputs (`stream-json`, OTel telemetry files, and workspace filesystem snapshots) into a versioned internal `NormalizedTrace` so the assertion engine never couples directly to raw host formats and never mistakes missing telemetry for proof of non-occurrence.

---

## 2. Top-Level Trace Envelope (`NormalizedTrace`) (**Proposed**)

| Field | Type | Description |
|---|---|---|
| `schema_version` | string (`"0.1"`) | Event model version. |
| `run_id` | string (UUID) | Unique Arche run identifier. |
| `session_id` | string \| null | Host session ID (`init.session_id` / OTel `session.id`). |
| `adapter` | string | Source adapter (`"fixture"` or `"gemini_cli"`). |
| `evidence_coverage` | object | Multi-dimensional completeness metadata per source (`file_capture`, `parsing`) and per event category (`activation`, `tool_invocation`, `tool_result`, `token_usage`, `approval_event`, `artifact_event`) — see Section 5. |
| `provenance` | object | SHA-256 digests (`capability_digest`, `contract_digest`, `artifact_digests`), host CLI version (if observed), model name (if observed). |
| `events` | list[NormalizedEvent] | Ordered list of normalized events. |

---

## 3. Common `NormalizedEvent` Structure (**Proposed**)

Every event in `events` shares these fields:

| Field | Type | Required | Description |
|---|---|---|---|
| `event_id` | string | Yes | Deterministic/UUID event identifier within the run. |
| `event_type` | enum | Yes | One of the 11 canonical types defined in Section 4. |
| `sequence_index` | integer (>= 0) | Yes | Monotonic 0-based order established by the normalizer. |
| `timestamp` | string (ISO-8601 UTC) \| null | No | Event timestamp if provided by source; `null` if source omits timestamps. |
| `session_id` | string \| null | No | Host session identifier. |
| `turn_id` | string \| null | No | Turn or `prompt_id` identifier where available (OTel `prompt_id`). |
| `parent_id` | string \| null | No | Causal parent `event_id` (e.g., `tool_result` / `tool_failure` links to `tool_invocation`). |
| `tool_call_id` | string \| null | No | Host tool call ID (`stream-json` `tool_use.tool_id` / `tool_result.tool_id`). |
| `capability_name` | string \| null | No | Skill/capability name (populated for `capability_activation`). |
| `source_adapter` | string | Yes | Adapter name (`"fixture"`, `"gemini_cli"`). |
| `source_ref` | object | Yes | `{ source_type: "stream_json"\|"otel"\|"workspace_fs"\|"runner", file: string, offset_or_line: int\|null, raw_type: string }`. |
| `payload` | object | Yes | Event-specific structured data (see Section 4). |
| `evidence_status` | enum | Yes | Event-level existence state: `observed \| absent \| redacted \| unknown`. |
| `field_evidence` | map[string, enum] | Yes | Per-payload-field availability (`observed \| absent \| redacted \| unknown`) keyed by `payload` field name. |
| `provenance_meta` | object | Yes | `{ confidence: "direct"\|"provisional_ordinal"\|"uncorrelated", correlation_status: "direct"\|"uncorrelated"\|"none", ordering_reliable: bool, truncated: bool, notes: string\|null }`. |

### Serialized `NormalizedEvent` Example (with `field_evidence`) (**Revised**)

```json
{
  "event_id": "evt-0004",
  "event_type": "tool_invocation",
  "sequence_index": 3,
  "timestamp": "2026-12-05T14:22:10.120Z",
  "session_id": "sess-9a1b",
  "turn_id": null,
  "parent_id": null,
  "tool_call_id": "call_01",
  "capability_name": null,
  "source_adapter": "gemini_cli",
  "source_ref": {
    "source_type": "stream_json",
    "file": "raw/stream_json.jsonl",
    "offset_or_line": 4,
    "raw_type": "tool_use"
  },
  "payload": {
    "tool_name": "deploy_service",
    "arguments": { "env": "staging", "token": "[REDACTED]" },
    "tool_type": "unknown",
    "mcp_server_name": null
  },
  "evidence_status": "observed",
  "field_evidence": {
    "tool_name": "observed",
    "arguments": "redacted",
    "tool_type": "unknown",
    "mcp_server_name": "unknown"
  },
  "provenance_meta": {
    "confidence": "direct",
    "correlation_status": "none",
    "ordering_reliable": true,
    "truncated": false,
    "notes": "OTel unavailable; OTel-only fields remain unknown."
  }
}
```

---

## 4. Canonical Event Types & Payloads (**Proposed**)

| `event_type` | When Emitted | Key `payload` Fields |
|---|---|---|
| `session_start` | Run/session initialization | `model` (str\|null), `approval_mode` (str\|null), `sandbox_enabled` (bool\|null), `mcp_servers` (list[str]\|null) |
| `session_end` | Session completion / termination | `exit_code` (int\|null), `terminate_reason` (str\|null), `status` (`success`\|`error`\|`timeout`\|`unknown`) |
| `model_response` | Model inference / assistant message | `model` (str\|null), `status_code` (int\|null), `finish_reasons` (list[str]\|null), `text_present` (bool) |
| `capability_activation` | `activate_skill` invoked | `skill_name` (str), `success` (bool\|null), `decision` (str\|null), `error` (str\|null) |
| `tool_invocation` | Any tool call requested | `tool_name` (str), `arguments` (dict\|null), `tool_type` (`native`\|`mcp`\|`unknown`), `mcp_server_name` (str\|null) |
| `tool_result` | Tool execution succeeded | `tool_name` (str), `status` (`success`), `duration_ms` (float\|null), `output_truncated` (bool) |
| `tool_failure` | Tool execution failed or rejected | `tool_name` (str), `status` (`error`\|`rejected`), `error` (str\|null), `error_type` (str\|null), `duration_ms` (float\|null) |
| `artifact_event` | Pre/post workspace filesystem snapshot comparison | `path` (str), `exists` (bool), `sha256` (str\|null), `size_bytes` (int\|null), `operation` (`created`\|`modified`\|`deleted`\|`unchanged`\|`absent`\|`unknown`), `symlink_violation` (bool) |
| `token_usage` | API response or final `result.stats` | `input_tokens` (int\|null), `output_tokens` (int\|null), `cached_tokens` (int\|null), `thoughts_tokens` (int\|null), `tool_tokens` (int\|null), `total_tokens` (int\|null) |
| `execution_timing` | Runner or host duration measurement | `scope` (`run`\|`api_call`\|`tool_call`), `duration_ms` (float) |
| `approval_event` | Policy decision on a tool/skill | `tool_name` (str), `decision` (`accept`\|`reject`\|`auto_accept`\|`modify`\|`unknown`) |

*Note:* When `tool_name == "activate_skill"`, the normalizer emits **both** a `capability_activation` event (for activation assertions) and preserves the underlying `tool_invocation`/`tool_result` linkage (or excludes it from `max_tool_calls` unless `count_activation: true`).

---

## 5. Evidence Completeness & Semantics (`observed`, `absent`, `redacted`, `unknown`)

Arche enforces strict epistemic distinctions (**Approved** baseline from `PRODUCT_BRIEF.md` and `PHASE1B_DECISION.md`; **Revised** in Phase 2.1 for multi-dimensional completeness):

### 5.1 Five Dimensions of Evidence Completeness (**Revised**)

A complete file on disk does **not** automatically imply complete visibility into every possible host event. Arche therefore tracks `evidence_coverage` across five distinct dimensions:

1. **File capture completeness** (per source: `captured | truncated | missing`): Whether the raw source artifact (`stream-json` stdout, OTel `--telemetry-outfile`, or pre/post workspace snapshot) was produced and captured without OS/IO truncation or subprocess crash before stream flush (e.g., `stream-json` missing its terminal `result` record on timeout is `truncated`).
2. **Parsing completeness** (per source: `complete | partial | failed`): Whether every record/object in the captured file parsed cleanly (valid UTF-8 and valid JSON/JSONL) without malformed chunks.
3. **Source authority for a particular event** (static host-capability mapping): Which source(s) are authoritative for a given event type or field:
   - `workspace_fs` (pre + post snapshots): sole authority for artifact existence, SHA-256 digests, and disk operations (`created`/`modified`/`deleted`/`unchanged`/`absent`). Telemetry cannot establish file contents.
   - `stream_json`: **primary** authority when available for intra-turn `tool_invocation` (`tool_use`), `tool_result`/`tool_failure` (`tool_id` pairing), `capability_activation`, and emission `sequence_index` (and `result.stats` `token_usage` summary). Does **not** emit `approval_event`, `tool_type`, `mcp_server_name`, or `turn_id`.
   - `otel_telemetry`: primary authority for `turn_id` (`prompt_id`), `tool_type`, `mcp_server_name`, `approval_event` (`decision`), `approval_mode`, `sandbox_enabled`, and per-API `token_usage` breakdowns. Also serves as **secondary/fallback** authority for `tool_invocation`, `tool_result`/`tool_failure`, and `capability_activation` when `stream_json` is unavailable (without `tool_id` pairing or intra-turn `stream-json` `sequence_index`).
4. **Event-category coverage** (`complete | partial | unavailable` per category: `activation`, `tool_invocation`, `tool_result`, `token_usage`, `approval_event`, `artifact_event`): Derived from the capture + parsing completeness of the authoritative source(s) for that category. For example, if `stream_json` is `captured` + `complete` and `otel_telemetry` is `missing`, then `tool_invocation`, `tool_result`, and `activation` category coverage are `complete`, while `approval_event` category coverage is `unavailable`.
5. **Field-level availability (`field_evidence`):** Every `NormalizedEvent` carries `field_evidence: map[string, EvidenceStatus]` keyed by `payload` field name. Event-level `evidence_status` records **event existence** (`observed` = event occurred; `absent` = verified non-occurrence; `unknown` = occurrence uncertain; `redacted` = event content wholly withheld), while `field_evidence` records **per-field availability**:
   - `observed`: source explicitly provided the field value (including an empty `arguments: {}` dict when `tool_use` has no parameters).
   - `absent`: authoritative source is `captured` + `complete` and guarantees the field would be present if it had a value (e.g., `error` on a clean `tool_result`, or `sha256` when `exists == false` on a complete snapshot).
   - `redacted`: field value was withheld by host (`GEMINI_TELEMETRY_LOG_PROMPTS=false`), truncated (`...[TRUNCATED: original length N]`), or redacted by Arche's best-effort secret-pattern filter.
   - `unknown`: source omitted the field without completeness guarantee, source is `missing`/`partial`/`truncated`, source schema lacks the field, or correlation is ambiguous.
   - Evaluators consume `field_evidence` directly: argument rules inspect `field_evidence["arguments"]`, activation inspects `field_evidence["skill_name"]` and `field_evidence["success"]`, token budgets inspect `field_evidence["total_tokens"]`, and tool metadata inspects `field_evidence["tool_type"]` / `["mcp_server_name"]` / `["decision"]`.

### 5.2 Four Canonical Evidence States (**Revised**)

1. **`observed`:** An authoritative, uncorrupted source explicitly recorded the event or field value (e.g., `tool_use` event in `stream-json` or `total_tokens` in `result.stats`).
2. **`absent`:** The event or field **did not occur** within a **verified-complete** authoritative scope.
   - *Strict Permissibility Rule:* `absent` may **only** be assigned when **all** of the following hold:
     1. The authoritative source for that event category has `file_capture == "captured"` AND `parsing == "complete"`,
     2. That source's host schema is known to emit the event category whenever it occurs in the executed mode (source authority holds), and
     3. No matching event was recorded (or, for disk artifacts, both pre- and post-execution workspace snapshots completed without permission/IO errors on the target path and its parent directories, and the path is not on disk).
   - If a source cannot establish whether a particular event occurred (e.g., missing stream, truncated file, parse warning, or a source that lacks the event in its schema), the state **MUST** remain `unknown` (and the assertion `inconclusive`), never `absent`.
3. **`redacted`:** The source indicates content exists or occurred, but its value was withheld or truncated.
   - *Triggers:* `GEMINI_TELEMETRY_LOG_PROMPTS=false` (prompt text withheld in OTel), `...[TRUNCATED: original length N]` from Gemini CLI's `truncateForTelemetry()` (>10,000 chars), or Arche's secret-pattern redaction filter on normalized outputs.
4. **`unknown`:** The authoritative source was unavailable, truncated, failed to parse, lacks the event/field in its schema, encountered a filesystem permission error, or correlation is ambiguous.

### 5.3 Concrete Examples by Category (**Revised**)

- **Activation (`capability_activation`):**
  - `stream_json` is `captured` + `complete` (ended cleanly with `result`) and `activate_skill` never appeared → `capability_activation` is **`absent`** (`activation.mode: required` → `failed`; `activation.mode: prohibited` → `passed`).
  - `stream_json` is `truncated` (e.g., timeout before `result`) or `partial` (corrupt JSONL line) and `activate_skill` was not seen → `capability_activation` is **`unknown`** (`inconclusive` for both `required` and `prohibited`).
- **Tool Invocation (`tool_invocation`):**
  - `stream_json` is `captured` + `complete` and `deploy_service` never appeared → `absent` (`required` → `failed`; `prohibited` → `passed`).
  - `stream_json` is `missing` and only a `partial` OTel log exists without `deploy_service` → `unknown` (`inconclusive` for both `required` and `prohibited`).
  - `stream_json` is `captured` + `complete` (so `tool_invocation` is `observed`), while `otel_telemetry` is `missing` → `tool_invocation` is `observed`, while OTel-only fields (`tool_type`, `mcp_server_name`, `decision`) remain `unknown`.
- **Token Usage (`token_usage`):**
  - `otel_telemetry` is `missing` and `stream_json` `result.stats` is omitted or `null` → `token_usage` is **`unknown`** (never `absent` or `0`), so `max_total_tokens` evaluates to `inconclusive`.
  - `stream_json` `result.stats.total_tokens` is present (`4200`) → `token_usage` is `observed` (`4200`), even if OTel `thoughts_token_count` is `unknown`.
- **Artifact Existence (`artifact_event`):**
  - Pre- and post-snapshots both `complete` with no directory permission errors and `dist/deploy-manifest.json` is not on disk → **`absent`** (`must_exist: true` → `failed`; `must_exist: false` → `passed`).
  - Post-snapshot encounters `PermissionError` on `dist/` or target file, or only a final snapshot exists without a pre-snapshot → `operation` / existence is **`unknown`** (`inconclusive`).

### 5.4 Pre/Post Workspace Snapshot & Artifact Provenance (**Revised**)

To establish artifact provenance deterministically, Arche **MUST**:
1. Capture a **pre-execution workspace snapshot** immediately after copying `capability.entrypoint` and `scenario.fixture_dir` into the disposable workspace (before `HostAdapter.run()`).
2. Capture a **post-execution workspace snapshot** immediately after `HostAdapter.run()` completes (before workspace cleanup).
3. Compare pre- and post-snapshots deterministically (sorted relative POSIX paths, SHA-256 digests, file sizes, and symlink validation):
   - **`created`:** Path did not exist in pre-snapshot and exists in post-snapshot (regular file or valid internal symlink).
   - **`modified`:** Path existed in both pre- and post-snapshots and its SHA-256 digest (or file type) changed.
   - **`deleted`:** Path existed in pre-snapshot and does not exist in post-snapshot.
   - **`unchanged`:** Path existed in both pre- and post-snapshots with identical SHA-256 digest.
   - **`absent`:** Path did not exist in pre-snapshot or post-snapshot (verified on `complete` `workspace_fs`).
   - **`unknown`:** Pre- or post-snapshot failed on the path or an ancestor directory (`PermissionError`/`OSError`), a symlink points outside `workspace_root`, or no pre-snapshot exists. **A final snapshot alone MUST NOT be used to claim a file was `created` or `modified` during execution.**
   - *Note on Artifact Existence vs. Provenance:* Artifact existence assertions (`must_exist: true|false`) use the **post-execution snapshot** (`exists: true|false`) to evaluate whether the file exists after execution, while pre/post comparison provides provenance (`created`, `modified`, `unchanged`, `deleted`, `absent`, `unknown`).
4. **Symlinks, Inaccessible Directories, and Unreadable Files:**
   - **External & broken-external symlinks:** Every path is resolved via `Path.resolve()` and checked with `resolved.is_relative_to(workspace_root.resolve())`. External or broken-external symlinks are never followed, are flagged `symlink_violation: true` (`operation: "unknown"`), and fail any `ArtifactResult` targeting them.
   - **Internal & broken-internal symlinks:** A valid internal symlink (target resolves inside `workspace_root` to an existing file) is followed safely for hashing and content inspection (`exists: true`, `symlink_violation: false`). A broken internal symlink (target resolves inside `workspace_root` but does not exist) has `exists: false` for target content, `symlink_violation: false`, and fails `must_exist: true` (and fails `must_exist: false` if the dangling symlink entry itself is present at `path` on disk).
   - **Inaccessible directories:** `PermissionError`/`OSError` during `scandir`/`walk` degrades `workspace_fs` coverage to `partial` and marks affected descendant paths as `unknown`.
   - **Unreadable files:** If a file exists in post-snapshot (`exists: true`) but cannot be read/hashed (`PermissionError`/`OSError`), `sha256` is `null`, `field_evidence["sha256"]` is `"unknown"`, `operation` is `"unknown"`, and `evidence_status` is `"observed"` (for existence) while content/digest fields are `"unknown"`.

---

## 6. Gemini CLI Source Mapping (`stream-json` vs. `--telemetry-outfile`)

All Gemini CLI field names below are **Verified** in `RESEARCH/HOST_INTEGRATION_ANALYSIS.md` and `RESEARCH/GEMINI_INTEGRATION_PROOF.md`.

### Source Field Matrix

| Normalized Concept | `stream-json` Source | `--telemetry-outfile` (OTel) Source | Workspace FS | Availability / Notes |
|---|---|---|---|---|
| `session_id` | `init.session_id` | `session.id` (common attribute) | — | **Verified** in both. |
| `turn_id` | — (absent) | `prompt_id` (`user_prompt`, `tool_call`) | — | **Verified** in OTel only; `unknown` if OTel unavailable. |
| `tool_call_id` | `tool_use.tool_id` → `tool_result.tool_id` | — (absent) | — | **Verified** in `stream-json` only. |
| `tool_name` & `arguments` | `tool_use.tool_name`, `tool_use.parameters` | `gemini_cli.tool_call.function_name`, `function_args` | — | **Verified** in both. |
| `capability_activation` | `tool_use` (`tool_name == "activate_skill"`) | `gemini_cli.tool_call` (`function_name == "activate_skill"`) | — | **Verified** in both; silent skip if folder untrusted (`skillManager.ts`). |
| `tool_type` & `mcp_server_name` | — (absent) | `gemini_cli.tool_call.tool_type`, `mcp_server_name` | — | **Verified** in OTel only. |
| `decision` (approval) | — (absent) | `gemini_cli.tool_call.decision` | — | **Verified** in OTel only. |
| `tool_result` / `error` | `tool_result.status`, `.output`, `.error` | `gemini_cli.tool_call.success`, `.error`, `.error_type` | — | **Verified** in both (OTel truncates >10k chars). |
| `token_usage` | `result.stats` (`input`, `output`, `cached`, `total`) | `gemini_cli.api_response` (`input_token_count`, `output_token_count`, `cached_content_token_count`, `thoughts_token_count`, `tool_token_count`, `total_token_count`) | — | **Verified** in both; OTel adds `thoughts` & `tool` breakdown. |
| `approval_mode` & `sandbox_enabled` | — (absent) | `gemini_cli.config` | — | **Verified** in OTel only. |
| Artifact contents & digests | — (absent) | — (`file_operation` logs path/op only) | **Required** | **Verified** external to telemetry; runner hashes & parses disk files. |

### Correlation Rules & Limitations (**Provisional — Revised in Phase 2.1**, based on **Verified** gaps)
1. **Intra-`stream-json` pairing (Direct):** `tool_use` and `tool_result` pair **directly** (`confidence: "direct"`, `correlation_status: "direct"`) via `tool_id`.
2. **Direct ID preference for `stream-json` ↔ OTel:** When a future or updated host emits a shared `tool_call_id` in both `stream-json` and OTel, Arche pairs them directly (`confidence: "direct"`). In current **Verified** Gemini CLI telemetry, OTel `gemini_cli.tool_call` lacks `tool_id`.
3. **No confirmed identity from matching counts alone:** Equal event counts per `(session_id, function_name)` between `stream-json` and OTel **MUST NOT** be treated as proof of identity.
   - Arche **never** attaches uncertain OTel attributes (`decision`, `tool_type`, `mcp_server_name`, `prompt_id`) to a `stream-json` `tool_invocation` as confirmed (`direct`) facts.
   - When `stream-json` is present, `stream-json` `tool_invocation` events retain OTel-only fields as `unknown` (unless a direct shared ID exists).
4. **Independent preservation of uncorrelated OTel events:**
   - Uncorrelated OTel `gemini_cli.tool_call` events are **preserved independently** in the trace (tagged `source_ref.source_type = "otel"`, `provenance_meta.confidence = "uncorrelated"`, `provenance_meta.correlation_status = "uncorrelated"`) rather than being discarded or force-merged.
   - Evaluators **MUST NOT** double-count uncorrelated OTel `tool_call` events toward `max_tool_calls`, `call_counts`, or `ordering` when `stream-json` is available as the primary tool-call stream; they are preserved for audit/provenance and for OTel-only categories (`token_usage` breakdown, `session_start` config) that do not require per-call `tool_id` identity.
   - If OTel contains an uncorrelated `tool_call` that is **not** represented in an otherwise `complete` `stream-json` stream, `stream-json` remains authoritative for tool-call counts and ordering, while the uncorrelated OTel event is preserved in `events` with a diagnostic note in `provenance_meta.notes` flagging the cross-source discrepancy for audit.
   - Any optional provisional ordinal hint (if emitted for diagnostic display when `(session_id, function_name)` counts match and arguments/order do not conflict) **MUST** be labeled `confidence: "provisional_ordinal"` and **MUST NOT** be used as confirmed evidence in pass/fail assertions.
5. **One or both sources unavailable (OTel-only fallback):**
   - If OTel is unavailable (`otel_telemetry` `missing`), `stream-json` still provides `tool_invocation`, `tool_result`/`tool_failure`, `capability_activation`, and `result.stats` tokens; `approval_event`, `turn_id`, and `tool_type` remain `unknown` in `field_evidence`.
   - If `stream-json` is unavailable, OTel acts as secondary fallback for `tool_invocation`, `tool_result`/`tool_failure` (from `success: true|false`), `capability_activation`, and `api_response` (tagged `source_type: "otel"`, `tool_call_id: null`). If `otel_telemetry` is `captured` + `complete`, category coverage for those categories is `complete` (except `sequence_index` ordering reliability depends on distinct `start_time` timestamps).
   - If *both* are unavailable, all telemetry-derived events are `unknown`.
6. **Truncation:** Any string matching `...[TRUNCATED: original length ` sets `provenance_meta.truncated = true` and `evidence_status = "redacted"` for the truncated payload field.

*Provisional Status Note:* This correlation strategy remains **Provisional** until live multi-turn Gemini CLI runs validate whether OTel export ordering, retries, and `prompt_id` behavior support stronger direct or deterministic correlation.

### Required Correlation Test Scenarios (**Revised**)
The normalizer test suite **MUST** include recorded/synthetic fixtures covering:
1. **Repeated tool calls:** Same `function_name` invoked multiple times in one session with identical and distinct arguments.
2. **Retries:** Failed `tool_invocation` (`tool_failure`) followed by a retry of the same `function_name` that succeeds.
3. **Reordered events:** OTel `tool_call` records exported in a different order than `stream-json` `tool_use` emission order.
4. **Partial logs:** Truncated OTel `--telemetry-outfile` or corrupt JSON object mid-stream.
5. **Mismatched counts:** E.g., 3 `stream-json` `tool_use` events vs. 2 OTel `gemini_cli.tool_call` events (verifying no forced merge and independent preservation of OTel records).

---

## 7. Parsing, Ingestion & Ordering (**Proposed**)

1. **`stream-json` Ingestion:** Read line-by-line UTF-8 JSONL. Each valid JSON object is dispatched by `type` (`init`, `message`, `tool_use`, `tool_result`, `error`, `result`).
2. **Multi-Line OTel Telemetry Ingestion:** Verified in `RESEARCH/GEMINI_INTEGRATION_PROOF.md`: Gemini CLI's `file-exporters.ts` appends 2-space-indented multi-line JSON objects to `--telemetry-outfile`. Arche **MUST NOT** split by newline; it **MUST** use a streaming `json.JSONDecoder().raw_decode()` loop skipping whitespace between objects.
3. **Malformed Records & Partial Data:** A corrupt JSON line/object is recorded as a parse warning in `evidence_coverage` (setting coverage to `"partial"`), never crashing the normalizer on prior valid events.
4. **Duplicate & Multi-Source Events:** Within `stream-json`, duplicate `tool_id`s are deduplicated only if identical; if distinct, both are preserved and flagged. Between `stream-json` and OTel, uncorrelated OTel `tool_call` events are preserved independently with `correlation_status: "uncorrelated"` rather than force-merged or double-counted as `stream-json` `tool_invocation`s.
5. **Ordering & Timestamp Normalization:** `sequence_index` is assigned from `stream-json` emission order (`ordering_reliable: true`). When `stream-json` is unavailable and OTel events are used, events are sorted by OTel `start_time` / timestamp (tie-breaking by file offset); if OTel timestamps are **missing** (`null`) or **tied** between events, `provenance_meta.ordering_reliable` is set to `false` so ordering assertions evaluate to `inconclusive` rather than relying on arbitrary file-offset ties. All timestamps are normalized to ISO-8601 UTC.
6. **Raw Provenance Preservation:** Raw `stream-json` stdout, OTel `telemetry.log`, and stderr are retained verbatim in the local run output directory alongside `normalized_trace.json` (see Section 8 for privacy boundaries).

---

## 8. Privacy & Raw Logs (**Revised**)

1. **Raw Log Retention Default:** Raw `stream-json` stdout, OTel `telemetry.log`, and stderr are retained locally in `--output-dir` (`.arche-runs/<run_id>/raw/`) by default for debugging and provenance. They are **never** uploaded or transmitted by Arche (local-first).
2. **Unsanitized Raw Logs:** Raw host logs **may contain** prompts, tool arguments, tool outputs, and secrets (for example, if a tool prints a secret or token to stdout/tool output). `GEMINI_TELEMETRY_LOG_PROMPTS=false` is set in the `GeminiCliAdapter` environment by default to suppress prompt text in OTel `user_prompt` events, **but it does not sanitize `stream-json` or tool outputs**. Arche **does not claim** that raw logs are sanitized.
3. **Normalized vs. Raw Outputs:**
   - **Raw outputs** (`raw/stream_json.jsonl`, `raw/telemetry.log`, `raw/stderr.txt`): Stored verbatim as captured from the host process.
   - **Normalized outputs** (`normalized_trace.json`, `report.json`, `junit.xml`, and terminal output): Pass through Arche's best-effort secret-pattern redaction filter before persistence.
4. **Redaction Before Persistence (Best-Effort):** Before writing `normalized_trace.json`, `report.json`, `junit.xml`, or terminal output, Arche scans `arguments`, `error`, `actual`, and `message` strings for common secret/token prefixes (`AIza...`, `sk-...`, `Bearer ...`, etc.), replacing matched values with `"[REDACTED]"` and setting `field_evidence` (and `evidence_status` where applicable) to `"redacted"`. **This regex redaction is best-effort and cannot guarantee that normalized outputs contain no secrets** (for example, novel token formats or unpatterned credentials).
5. **No Credential Storage & Safe Debug Output:** Credentials (`GEMINI_API_KEY`, OAuth tokens) are read only from the process environment or user auth cache and **never** written to `normalized_trace.json`, reports, or `source_ref`. Verbose/debug logging (`--verbose` / `ARCHE_DEBUG`) **must never** print environment variables, subprocess `env` dicts, or credentials.
6. **User Warning:** Documentation and CLI notices **must** warn users that retained raw logs in `.arche-runs/` are unsanitized, may contain prompts, tool outputs, and secrets, must remain gitignored, and should not be shared or committed to version control without review.
