# Trace & Epistemic Evidence Model (v0.1)

Arche separates **telemetry normalization** (`src/arche/trace/`) from **deterministic evaluation** (`src/arche/evaluator/`) so missing, truncated, redacted, or uncorrelated telemetry never silently turns into a passing assertion or a fabricated `0`.

---

## 1. Raw Telemetry Ingestion (`src/arche/trace/ingest.py`)

Arche ingests two raw telemetry streams produced by host adapters under `<output-dir>/raw/` plus pre- and post-execution workspace filesystem snapshots:

1. **`stream-json` JSONL (`raw/stream_json.jsonl`):**
   - Parsed strictly as UTF-8 line-by-line via `json.loads`.
   - Malformed lines or UTF-8 decode errors record warnings and downgrade `parsing` (`"partial"` if at least one valid JSON object was parsed, `"failed"` if zero).
   - If the file is non-empty and no terminal `type == "result"` record was seen, `file_capture` is marked `"truncated"`.
   - A 0-byte file is marked `file_capture = "truncated"` when `timed_out=True`, else `"missing"`.

2. **Multi-line OTel Telemetry (`raw/telemetry.log`):**
   - Gemini CLI writes pretty-printed concatenated JSON objects to `--telemetry-outfile` (not one object per line).
   - Parsed iteratively with `json.JSONDecoder().raw_decode(text, idx)`, recording character offsets (`offset_or_line`).
   - On mid-stream `json.JSONDecodeError`, Arche records a warning, degrades `parsing` to `"partial"` (or `"failed"`), and scans forward **only** to the next column-0 `\n{` object boundary (never jumping to indented nested braces). If none exists, `file_capture` becomes `"truncated"`.

3. **Workspace Snapshots (`src/arche/trace/snapshot.py`):**
   - Captures sorted relative POSIX paths, regular-file / valid-internal-symlink SHA-256 digests, and byte sizes before and after adapter execution.
   - Detects external or broken-external symlinks (`symlink_violation=True`) and broken internal symlinks (`dangling_entry_exists=True`).
   - Unreadable files or inaccessible directories degrade `workspace_fs` coverage cleanly without crashing.

---

## 2. `NormalizedTrace` v0.1 Schema (`src/arche/trace/models.py`)

Persisted to `<output-dir>/normalized_trace.json`:

| Top-Level Field | Type | Description |
|---|---|---|
| `schema_version` | `"0.1"` | Fixed schema version for Arche v0.1. |
| `run_id` | `string` | Unique run identifier (`uuid4().hex`). |
| `session_id` | `string \| null` | Host session ID from `stream-json` `init` (falling back to OTel `session.id`). |
| `adapter` | `string` | Adapter name (`"fixture"` or `"gemini_cli"`). |
| `evidence_coverage` | `EvidenceCoverage` | Source-level and category-level completeness matrix. |
| `provenance` | `ProvenanceInfo` | `capability_digest`, `contract_digest`, `artifact_digests`, `host_cli_version`, `model_name`. |
| `events` | `list[NormalizedEvent]` | Ordered list of canonical normalized events (`evt-0001`, `evt-0002`, ...). |

### The 11 Canonical `EventType` Values

| `event_type` | Primary Sources | Key `payload` / Meaning |
|---|---|---|
| `session_start` | `stream-json` `init`, enriched by OTel `gemini_cli.config` | `model`, `approval_mode`, `sandbox_enabled`, `mcp_servers` |
| `session_end` | `stream-json` `result` or runner process exit | `exit_code`, `terminate_reason`, `status` (`success`/`error`/`timeout`/`unknown`) |
| `model_response` | `stream-json` `message` (non-user) or OTel `gemini_cli.api_response` | `model`, `status_code`, `finish_reasons`, `text_present` |
| `capability_activation` | `activate_skill` tool call (`stream-json` or OTel fallback) | `skill_name`, `success`, `decision`, `error` |
| `tool_invocation` | `stream-json` `tool_use` (or OTel `gemini_cli.tool_call`) | `tool_name`, `arguments`, `tool_type`, `mcp_server_name` |
| `tool_result` | `stream-json` `tool_result` (`status == "success"`) or OTel `tool_call` | `tool_name`, `status`, `duration_ms`, `output_truncated` |
| `tool_failure` | `stream-json` `tool_result` (error/rejected) or OTel `tool_call` | `tool_name`, `status`, `error`, `error_type`, `duration_ms` |
| `artifact_event` | Pre/post `diff_snapshots` | `path`, `exists`, `sha256`, `size_bytes`, `operation`, `symlink_violation` |
| `token_usage` | `stream-json` `result.stats` or OTel `gemini_cli.api_response` | `input_tokens`, `output_tokens`, `cached_tokens`, `thoughts_tokens`, `tool_tokens`, `total_tokens` |
| `execution_timing` | Runner wall-clock measurement | `scope: "run"`, `duration_ms` |
| `approval_event` | OTel `gemini_cli.tool_call` (`decision`) | `tool_name`, `decision` (`accept`/`reject`/`auto_accept`/`modify`/`unknown`) |

Note: User prompt records (`stream-json` `message` with `role == "user"` and OTel `gemini_cli.user_prompt`) are intentionally never copied into `NormalizedTrace`.

Each `NormalizedEvent` also records:
- `source_ref`: `{source_type ("stream_json" | "otel" | "workspace_fs" | "runner"), file, offset_or_line, raw_type}`.
- `evidence_status`: `"observed" | "absent" | "redacted" | "unknown"`.
- `field_evidence`: per-field `EvidenceStatus` map.
- `provenance_meta`: `{confidence ("direct" | "provisional_ordinal" | "uncorrelated"), correlation_status ("direct" | "uncorrelated" | "none"), ordering_reliable, truncated, notes}`.

---

## 3. Cross-Source Correlation Rules (ADR-004)

Because `gemini_cli.tool_call` in OTel can lack `tool_call_id` while `stream-json` `tool_use`/`tool_result` carry `tool_id`, Arche enforces strict correlation invariants:

1. **Intra-`stream-json` pairing:** `tool_use` and `tool_result` pair directly by `tool_call_id` (`confidence="direct"`, `correlation_status="direct"`). Duplicate identical `tool_id` records are deduplicated; distinct payloads sharing a `tool_id` are preserved and annotated.
2. **Equal counts never imply identity:** Arche never guesses cross-stream identity by order or count alone.
3. **`stream-json` primary authority:** When `stream-json` is available, any OTel `gemini_cli.tool_call` with a matching `tool_call_id` enriches the `stream-json` invocation (`tool_type`, `mcp_server_name`, `turn_id`) and emits a linked `approval_event`. Unmatched OTel `gemini_cli.tool_call` events are preserved independently in `NormalizedTrace` with `correlation_status="uncorrelated"` and `confidence="uncorrelated"`, and evaluators exclude them (`filter_primary_events`) to prevent double-counting. If `stream-json` is complete and tool counts/names diverge from OTel, a discrepancy note is attached.
4. **OTel secondary fallback:** When `stream-json` is missing or yielded 0 valid records, OTel `gemini_cli.tool_call` records act as secondary fallback sorted by `start_time` (tie-break by file offset). If any OTel tool event lacks a timestamp or shares an identical timestamp with another, `ordering_reliable` is set to `false`.

---

## 4. 5-Dimensional Evidence Coverage & 4-State Epistemic Model

### Coverage Matrix (`evidence_coverage`)

- **`sources`**: `stream_json`, `otel_telemetry`, and `workspace_fs`, each with:
  - `file_capture`: `"captured" | "truncated" | "missing"`
  - `parsing`: `"complete" | "partial" | "failed"`
  - `warnings`: `list[str]`
- **`categories`**: `activation`, `tool_invocation`, `tool_result`, `token_usage`, `approval_event`, and `artifact_event`, each `"complete" | "partial" | "unavailable"`.

### 4-State Epistemic Status (`EvidenceStatus`)

| Status | Meaning |
|---|---|
| `observed` | Directly present and parsed from captured telemetry or workspace disk. |
| `absent` | Confirmed non-existent. **Strict rule:** `absent` is only emitted when the authoritative category coverage is `complete`. |
| `redacted` | Secret-pattern/key redaction or Gemini telemetry truncation (`...[TRUNCATED: original length `) altered the field. |
| `unknown` | Evidence is missing, uncaptured, partially parsed, or unavailable (`file_capture != "captured"` or `parsing != "complete"`). |

### Best-Effort Secret Redaction (`src/arche/redaction.py`)

During normalization, evaluation, runner error reporting, and report rendering, Arche applies shared best-effort redaction over normalized fields, assertion messages/actuals, artifact messages, `contract_summary.metadata`, and error details:
- Known secret patterns (`AIza...`, `sk-...`, `sk-ant-...`, `ghp_/gho_/ghu_/ghs_/ghr_/github_pat_...`, Google OAuth `ya29.` tokens, `npm_` tokens, `AKIA...`, `xox...`, `Bearer ...`, PEM private key blocks/headers, URL userinfo `scheme://user:pass@`, and inline `KEY=secret`/`KEY: secret` assignments) are replaced with `"[REDACTED]"` (idempotently).
- Non-empty string values under sensitive dict keys (`api_key`, `apikey`, `secret`, `password`, `passwd`, `authorization`, `access_token`, `refresh_token`, `private_key`, `client_secret`, `token`, `x-api-key`, `x_api_key`, `auth_token`, `bearer_token`, `session_token`, `secret_key`, `gemini_api_key`, `openai_api_key`, `anthropic_api_key`, `credentials`)—and sensitive artifact leaf field names in failure messages—are replaced with `"[REDACTED]"`.
- Runner error excerpts and artifact content snippets are redacted **before** slicing/truncation so tokens straddling excerpt boundaries never leak partial prefixes.
- Terminal, CLI, and JUnit renderers strip ANSI CSI/OSC escape sequences and illegal C0/DEL control characters before output.
- Redacted or truncated payloads set `field_evidence[field] = "redacted"` (and `provenance_meta.truncated = True` when truncated), preventing false passes or false failures on masked argument checks.

> **Important:** Secret redaction is regex/key-based best-effort only and cannot guarantee redaction of novel token formats. Raw files in `raw/` remain unsanitized.

---

## 5. 5-State Deterministic Evaluator & Artifact Rules

Each assertion in `EvaluationReport.assertions` has one of five statuses:

- **`passed`**: Expectation satisfied with sufficient evidence.
- **`failed`**: Verified contract violation (including violations observed on partial streams, such as a prohibited tool call, exceeded `max` count, out-of-order execution with `ordering_reliable=True`, exceeded `max_tool_calls`, or observed OTel token sum already `> max_total_tokens`).
- **`inconclusive`**: Evidence is incomplete, `unknown`, `redacted`, or has `ordering_reliable=False` where the missing/masked data could change the outcome.
- **`error`**: Runner or host adapter failure (`runner.execution` with `category="adapter"` or `"runner"`).
- **`skipped`**: Intentionally not applicable (for example `activation.mode: optional`, or `arguments.<tool>` with `applies_to: all_calls` when the tool was called 0 times on a complete stream).

### Overall Status & Exit Code Precedence

`compute_overall_status` applies strict precedence:

1. `error` → exit code `3`
2. `failed` → exit code `1`
3. `inconclusive` → exit code `1`
4. `passed` (when all assertions are `passed` or `skipped`) → exit code `0`

### Artifact Evaluation (`src/arche/evaluator/artifacts.py`)

- `must_exist` is evaluated solely from the **post-execution** disk state via `resolve_workspace_target`.
- Pre/post snapshot comparison supplies provenance (`operation`: `"created" | "modified" | "deleted" | "unchanged" | "absent" | "unknown"`) in `artifact_event` and `ArtifactResult`.
- External or broken-external symlinks fail `artifacts[i].existence` immediately (`symlink_violation: true`) regardless of `must_exist`.
- Unreadable files (`PermissionError`/`OSError`) pass existence-only checks (`format: any` with no content rules) when `must_exist: true`, and yield `inconclusive` on `artifacts[i].content` when content or schema validation is requested.
- Inaccessible ancestor directories or incomplete `workspace_fs` coverage when a target appears missing yield `inconclusive` rather than a false `absent` failure.
