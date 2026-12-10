# Arche v0.1 — Evaluator and CLI Specification

**Status:** Revised (Phase 2.2 Specification — Final Product Owner review corrections applied)

---

## 1. Evaluation Engine Lifecycle (**Proposed**)

1. **Load contract:** Read YAML file strictly as UTF-8 and parse using Arche's custom `PyYAML` `SafeLoader` subclass (YAML 1.2 Core Schema boolean/scalar behavior, rejecting duplicate mapping keys, invalid encoding, YAML syntax errors, and non-mapping roots).
2. **Validate contract:** Validate against Pydantic `Contract` schema (`extra="forbid"`, path traversal checks, regex compilation, contradictory rules check). On failure → exit `2`.
3. **Prepare scenario & pre-snapshot:** Create isolated disposable workspace (`tempfile.mkdtemp(prefix="arche_run_")`), copy `capability.entrypoint` / `scenario.fixture_dir`, compute `capability_digest` and `contract_digest` (SHA-256), capture the **pre-execution workspace snapshot**, and configure adapter environment (e.g., workspace trust & scoped policy for Gemini CLI, or mocked MCP fixture).
4. **Execute agent:** Invoke selected `HostAdapter` (`fixture` or `gemini_cli`) with `scenario.prompt` and `scenario.timeout_seconds`. Enforce subprocess-tree termination on timeout. Capture exit code, stdout (`stream-json`), stderr, wall-clock duration, and `--telemetry-outfile` (if configured).
5. **Collect post-snapshot & raw logs:** Capture the **post-execution workspace snapshot** (checking for external symlinks and inaccessible paths), deterministically compare pre- vs. post-snapshots to classify `created | modified | deleted | unchanged | unknown`, compute `artifact_digests`, and preserve raw logs verbatim in `output_dir`.
6. **Normalize events:** Parse `stream-json` and multi-line OTel telemetry (`JSONDecoder.raw_decode`), preserve uncorrelated OTel events independently without fabricating identity, apply best-effort secret-pattern redaction to normalized fields, and build `NormalizedTrace` with multi-dimensional `evidence_coverage`, event-level `evidence_status`, and per-field `field_evidence` (`observed | absent | redacted | unknown`).
7. **Evaluate assertions:** Run deterministic evaluators over `NormalizedTrace` for activation, tools, call counts, arguments, ordering, and budgets.
8. **Validate artifacts:** Inspect workspace disk files against `expectations.artifacts` (existence, format parsing, `required_fields`, `optional_fields`, `json_schema`, `contains`).
9. **Produce report:** Build the common `EvaluationReport` model and render requested outputs (Terminal, JSON, JUnit XML). Clean up disposable workspace unless `--keep-workspace` is set.
10. **Return process exit code:** Map `EvaluationReport.overall_status` to process exit code (`0`, `1`, `2`, or `3`).

---

## 2. Result States & Internal Result Model (**Proposed**)

### Five Canonical States
- **`passed`:** Required evidence is `observed` (or `absent` on a complete stream/disk for negative assertions) and satisfies the contract rule.
- **`failed`:** Observed evidence directly violates the contract rule (e.g., prohibited tool called, wrong argument, missing required artifact on disk).
- **`inconclusive`:** Evidence required to evaluate the assertion is `unknown` or `redacted` (e.g., token budget check when OTel and `result.stats` are unavailable). **Never treated as `passed`.**
- **`error`:** Infrastructure, adapter, or runtime failure prevented normal evaluation (e.g., `gemini` binary not found, timeout, unhandled adapter crash).
- **`skipped`:** Assertion was not applicable (e.g., `activation.mode == "optional"`).

### `AssertionResult` Structure
Each evaluated check produces an `AssertionResult`:
- `assertion_id`: string (e.g., `activation.required`, `tools.ordering[0]`, `artifacts[0].schema`)
- `category`: `activation | tool_selection | tool_args | ordering | budget | artifact`
- `status`: `passed | failed | inconclusive | error | skipped`
- `evidence_status`: `observed | absent | redacted | unknown`
- `message`: concise human-readable explanation of pass/failure/inconclusive reason
- `evidence_refs`: list of `{ event_id, sequence_index, source_ref }` or `{ artifact_path }`
- `expected`: summary of contract expectation
- `actual`: summary of observed value (or `"<unknown>"` / `"<redacted>"`)

### Overall Run Status Aggregation
1. If any infrastructure/adapter error occurred before evaluation completed → `overall_status = "error"` (exit `3`).
2. Else if any assertion is `failed` → `overall_status = "failed"` (exit `1`).
3. Else if any assertion is `inconclusive` → `overall_status = "inconclusive"` (exit `1`).
4. Else → `overall_status = "passed"` (exit `0`).

---

## 3. Deterministic Assertion Semantics (**Revised**)

Every assertion evaluates using category-level `evidence_coverage`, event-level `evidence_status`, and per-field `field_evidence` defined in `SPEC/EVENT_MODEL.md` §3 & §5. When `stream-json` is available, it is the primary authority for tool-call counts and ordering; uncorrelated OTel `tool_call` records are never double-counted. **A verified contract violation always yields `failed`, even when other evidence in the run is partial or incomplete.** Missing result evidence is never treated as success or failure.

| Assertion | Pass Condition | Fail Condition | Incomplete / Ambiguous Evidence |
|---|---|---|---|
| **Activation (`required`)** | `capability_activation` `observed` with `skill_name` and `success == true` (`field_evidence["success"] == "observed"`). | `capability_activation` `observed` with `success == false`, OR `activation` category coverage is `complete` and activation is `absent`. | `capability_activation` `observed` with `success: null` (`field_evidence["success"] == "unknown"`) and no other successful activation, OR `activation` coverage `partial`/`unavailable` → `inconclusive`. |
| **Activation (`prohibited`)** | `activation` category coverage is `complete` and matching `capability_activation` is `absent`. | Matching `capability_activation` `observed` (regardless of `success`: `true`, `false`, or `null`). | `activation` coverage `partial`/`unavailable` and no matching activation observed → `inconclusive`. |
| **Required Tools** | Every tool in `tools.required` has >= 1 `tool_invocation` (`observed`) with verified `tool_result` (`status == "success"`), OR >= 1 `tool_invocation` (`observed`, any/null result) when `call_counts.<tool>.allow_failed == true`. | `tool_invocation` & `tool_result` coverage `complete` and tool is `absent`, OR (when `allow_failed == false`) `tool_invocation` & `tool_result` coverage `complete` and all observed invocations ended in verified `tool_failure`. | `tool_invocation` or `tool_result` coverage `partial`/`unavailable`, OR only unconfirmed invocations (missing result) exist when `allow_failed == false` → `inconclusive`. |
| **Prohibited Tools** | `tool_invocation` category coverage is `complete` and zero `tool_invocation`s for any tool in `tools.prohibited`. | >= 1 `tool_invocation` (`observed`) for a prohibited tool (even on partial stream, regardless of result). | `tool_invocation` coverage `partial`/`unavailable` and tool not observed → `inconclusive`. |
| **Strict Allowlist (`strict_allowlist: true`)** | `tool_invocation` category coverage is `complete` and every observed `tool_name` is in `required ∪ optional ∪ {"activate_skill"}`. | >= 1 observed `tool_invocation` whose `tool_name` is not in `required ∪ optional ∪ {"activate_skill"}` (even when other evidence is partial/incomplete). | `tool_invocation` coverage `partial`/`unavailable` and no disallowed tool observed → `inconclusive`. |
| **Tool Call Counts** | If `allow_failed: false`: verified `tool_result` (`success`) count `c` satisfies `min <= c <= max` (with `tool_invocation` & `tool_result` coverage `complete` and 0 unconfirmed results when `max` is checked). If `allow_failed: true`: all observed `tool_invocation` count `c` satisfies `min <= c <= max` (with `tool_invocation` coverage `complete` for `max`). | `c > max` (verified count exceeds `max`, even on partial stream), OR (`tool_invocation` + `tool_result` coverage `complete` and `c + unconfirmed < min`). | `c < min` when unconfirmed results or `partial`/`unavailable` coverage could reach `min`, OR `c <= max` on incomplete coverage / unconfirmed results → `inconclusive`. |
| **Tool Arguments** | **Zero calls** on complete stream: `all_calls` → `skipped`; `any_call` / `last_successful_call` → `failed`. **>= 1 call:** `all_calls` (all observed calls pass `fields` AND `json_schema`), `any_call` (>= 1 observed call passes both), or `last_successful_call` (highest-index verified `tool_result` `success` call passes both). | **Any** observed target invocation violates `fields`, `json_schema`, or `exact` key set (in `all_calls`, a single verified violation → `failed` even if other calls have `unknown`/`redacted` args; in `any_call`, all calls verified-violate → `failed`; in `last_successful_call`, 0 successful calls on complete `tool_result` coverage → `failed`). | No verified violation in `all_calls` (or no verified pass in `any_call`) and >= 1 relevant call has `field_evidence["arguments"]` in `{"redacted", "unknown"}`, OR 0 calls on `partial`/`unavailable` stream → `inconclusive`. |
| **Execution Ordering** | `sequence_index` (`ordering_reliable == true`) satisfies `before` / `after` (`strict`), `sequence` (`allow_interleaved`), or `any_of` over `observed` invocations. | `observed` invocations with `ordering_reliable == true` violate required order (even on partial stream), OR `tool_invocation` coverage is `complete` and any required step is `absent`. | `ordering_reliable == false` (e.g., OTel-only with missing/tied timestamps), OR `partial`/`unavailable` stream where a required step was not observed → `inconclusive`. |
| **Budgets (Tool Calls)** | `tool_invocation` coverage `complete` and `total_tool_calls <= max_tool_calls`. | `observed` count already `> max_tool_calls` (even on partial stream). | Incomplete stream and count `<= max_tool_calls` → `inconclusive`. |
| **Budgets (Tokens)** | `token_usage` `observed` (`field_evidence["total_tokens"] == "observed"`) and `total_tokens <= max_total_tokens`. | `total_tokens > max_total_tokens`. | `token_usage` `absent`/`unknown`/`redacted` (or `field_evidence["total_tokens"] != "observed"`) → `inconclusive`. |
| **Budgets (Duration)** | Runner `execution_timing` (`scope == "run"`) `<= max_duration_seconds`. | Runner duration `> max_duration_seconds`. | N/A (runner always measures wall time). |
| **Artifact Existence (`must_exist`)** | Evaluated from **post-execution snapshot** (pre/post retained for provenance): `must_exist: true` and post-snapshot shows `exists: true` (regular file or valid internal symlink, even if unchanged/unreadable when no schema/content checks apply); or `must_exist: false` and `exists: false` on `complete` `workspace_fs` (not a dangling internal symlink). | `must_exist: true` and `exists: false` on `complete` `workspace_fs` (absent before & after, deleted, or broken internal symlink); `must_exist: false` and path entry exists on disk (`created`, `unchanged`, `modified`, unreadable file, or broken internal symlink); OR external/broken-external symlink detected (`symlink_violation: true`). | `workspace_fs` `partial`/`unavailable` (e.g., `PermissionError` on an ancestor directory) → `inconclusive`. |
| **Artifact Schema / Content** | File exists (`exists: true`), is readable, inside workspace, parses as `format`, and passes **both** `required_fields`/`optional_fields` **and** `json_schema` and `contains`. | Parse error, missing required field, type/enum/pattern/schema/`contains` mismatch, or external symlink. | File unreadable (`PermissionError`) or `workspace_fs` `partial` → `inconclusive`. |

---

## 4. CLI Design (**Proposed**)

Implemented with Python stdlib `argparse` (see `SPEC/ARCHITECTURE_DECISIONS.md` ADR-007). Three commands only:

### 1. `arche validate <contract_path>`
- **Purpose:** Parse and validate a YAML contract without executing any agent.
- **Options:** `--json` (emit validation result as JSON).
- **Outputs:** Validation summary (valid/invalid + exact field error paths).
- **Exit Codes:** `0` valid, `2` invalid contract or file not found.
- **Example:** `arche validate examples/deploy-python-service/contract.yaml`

### 2. `arche run <contract_path>`
- **Purpose:** Execute a scenario against an adapter, normalize evidence, evaluate assertions, and emit reports.
- **Options:**
  - `--adapter {fixture,gemini}` (default: `fixture` until Gemini live is explicitly selected)
  - `--output-dir <path>` (default: `.arche-runs/<run_id>`)
  - `--format <list>` (comma-separated: `terminal,json,junit`; default: `terminal`)
  - `--timeout <seconds>` (overrides `scenario.timeout_seconds`)
  - `--keep-workspace` (retain disposable temp workspace for debugging)
- **Outputs:** Terminal summary (stdout), `report.json`, `junit.xml`, `normalized_trace.json`, and raw host logs in `--output-dir`.
- **Exit Codes:** `0` passed, `1` failed or inconclusive, `2` invalid contract/CLI args, `3` infrastructure/adapter error (e.g., `gemini` binary missing, timeout).
- **Example:** `arche run examples/deploy-python-service/contract.yaml --adapter fixture --format terminal,json,junit --output-dir ./out`

### 3. `arche report <input_path>`
- **Purpose:** Re-render a saved `report.json` into `terminal`, `json`, or `junit` format without re-running the agent.
- **Options:** `--format {terminal,json,junit}` (default: `terminal`), `--out <file_path>` (optional output file).
- **Exit Codes:** `0` success, `2` invalid CLI args, `3` unreadable or invalid `report.json`.
- **Example:** `arche report ./out/report.json --format junit --out ./out/junit.xml`

---

## 5. Common Internal Report Model & Output Formats (**Proposed**)

`EvaluationReport` (Pydantic model) contains:
- `schema_version`: `"0.1"`
- `run_id`, `timestamp_utc`, `adapter`, `contract_digest`, `capability_digest`
- `contract_summary`: `{ capability_name, scenario_id }`
- `overall_status`: `passed | failed | inconclusive | error`
- `summary_counts`: `{ passed, failed, inconclusive, error, skipped }`
- `evidence_coverage`: `{ sources: { stream_json, otel_telemetry, workspace_fs }, categories: { activation, tool_invocation, tool_result, token_usage, approval_event, artifact_event } }`
- `assertions`: `list[AssertionResult]`
- `artifacts`: `list[ArtifactResult]`

All three renderers consume `EvaluationReport` directly:
1. **Terminal:** Human-readable table/list showing overall status, evidence coverage, each assertion (`[PASS]`, `[FAIL]`, `[INCONCLUSIVE]`, `[ERR]`), and failure details.
2. **JSON (`report.json`):** Direct `EvaluationReport.model_dump_json(indent=2)` serialization.
3. **JUnit XML (`junit.xml`):** Standard `<testsuite name="<capability>.<scenario>" tests="..." failures="..." errors="..." skipped="...">` where each `AssertionResult` maps to `<testcase>`: `passed` → empty element; `failed` → `<failure>`; `inconclusive` → `<failure type="Inconclusive">` (so CI never treats inconclusive as green); `error` → `<error>`; `skipped` → `<skipped>`.

---

## 6. Non-Interactive CI Behavior (**Proposed**)

- **No Interactive OAuth Assumption:** CI workflows must **not** rely on interactive Google browser login. Headless Gemini CLI runs require `GEMINI_API_KEY` (or Vertex AI service account) injected via CI secrets—never committed in YAML contracts or source control.
- **Untrusted Fork Safety:** Pull requests from forks must run using `--adapter fixture` (deterministic mocked MCP) with zero secrets exposed.
- **Trusted Runner Policy:** Live `--adapter gemini` runs in CI should be restricted to protected branches/manual dispatch with scoped `--approval-mode` inside a container or ephemeral CI runner.
- **Exit Code Gating:** Non-zero exit codes (`1`, `2`, `3`) fail the CI step; `junit.xml` and `report.json` are uploaded as workflow artifacts even on failure (`if: always()`).
