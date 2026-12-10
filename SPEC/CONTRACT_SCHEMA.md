# Arche v0.1 — Contract Schema Specification

**Status:** Revised (Phase 2.2 Specification — Final Product Owner review corrections applied)  
**Contract Version:** `"0.1"`  
**Format:** Documented YAML 1.2-compatible scalar subset (UTF-8, custom PyYAML `SafeLoader` subclass rejecting duplicate keys & YAML 1.1 boolean/sexagesimal coercion, validated via Pydantic v2)

> **Epistemic Labeling:**  
> - **Verified:** Directly observed in `RESEARCH/` reports or `RESEARCH/ARCHETYPE_CONTRACT_EXPERIMENT.md`.  
> - **Proposed:** New specification design for Arche v0.1 implementation.  
> - **Unresolved:** Design choices explicitly awaiting confirmation or live verification.

---

## A. Contract Identity & Top-Level Structure

Every Arche contract is a single YAML file (e.g., `arche.contract.yaml` or `contracts/<scenario>.yaml`) describing one capability and one scenario to verify. *(Multi-case suite files are deferred post-v0.1 to keep v0.1 execution and reporting simple; multiple scenarios can be run by invoking `arche run` per contract or passing a directory in a future minor release.)*

### Top-Level Fields (**Proposed**)

| Field | Type | Required | Description |
|---|---|---|---|
| `contract_version` | string (`"0.1"`) | Yes | Schema version. Must equal `"0.1"`. |
| `capability` | object | Yes | Identity of the capability under test. |
| `scenario` | object | Yes | Test scenario prompt, fixture setup, and execution limits. |
| `expectations` | object | Yes | Declarative assertions across activation, tools, ordering, budgets, and artifacts. |
| `metadata` | object | No | Arbitrary key-value tags (`owner`, `tags`, `ticket`) preserved in reports. |

### `capability` Object (**Proposed**)

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | Yes | Capability identifier (e.g., `deploy-python-service`). Matches `SKILL.md` frontmatter `name`. |
| `entrypoint` | string | Yes | Relative path to capability entrypoint (e.g., `SKILL.md`), resolved against `contract_dir` and copied into `<workspace_root>/.gemini/skills/<capability.name>/`. Must not escape (no absolute/drive/UNC/`..` paths). |
| `description` | string | No | Human-readable summary of the capability. |
| `version` | string | No | Capability version string for provenance reporting. |

### `scenario` Object (**Proposed**)

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | string | Yes | Unique scenario identifier (slug: `^[a-z0-9][a-z0-9_-]*$`). |
| `description` | string | No | What this scenario tests. |
| `prompt` | string | Yes | Non-empty prompt sent to the agent host. |
| `fixture_dir` | string | No | Relative path (resolved against `contract_dir`) to initial workspace files copied recursively into `<workspace_root>/`. |
| `mcp_fixture` | object | No | Optional local mocked MCP server config (`command`, `args`, `env`). Runs with `cwd = workspace_root`; if `command` contains `/` or `\`, it is resolved against `contract_dir` (bare names resolve via `PATH`). |
| `timeout_seconds` | integer (> 0) | No | Per-run wall-clock timeout. Default: `120`. |

---

## B. Activation Expectations (`expectations.activation`)

Verified in `RESEARCH/HOST_INTEGRATION_ANALYSIS.md`: Gemini CLI discovers skills in `.gemini/skills/` or `.agents/skills/` (only when workspace trust is configured) and activates them via the `activate_skill` tool (`function_args.name`).

### Schema (**Proposed**)

| Field | Type | Required | Description |
|---|---|---|---|
| `mode` | enum (`required`, `prohibited`, `optional`) | Yes | Whether capability activation is expected (`required`), must not happen (`prohibited`, for negative/decoy tests), or is not asserted (`optional`). |
| `skill_name` | string | No | Expected `name` argument to `activate_skill`. Defaults to `capability.name`. |

### Evidence & Incomplete-Telemetry Rules (**Proposed**)
- **Observable condition:** `capability_activation` event with `evidence_status == "observed"` where `capability_name == skill_name` and `success == true`.
- **When `mode == "required"`:**
  - `observed` with `success == true` → **passed**.
  - `observed` with `success == false` (e.g., rejected by policy or missing skill) → **failed**.
  - `absent` (full `stream-json` or OTel `tool_call` stream captured without truncation, and no `activate_skill` for `skill_name` occurred) → **failed**.
  - `unknown` or `redacted` (no complete tool-call stream captured) → **inconclusive** (never `failed` by assumption, never `passed`).
- **When `mode == "prohibited"`:**
  - `observed` (even if `success == false`, an activation attempt occurred) → **failed**.
  - `absent` (complete tool-call stream captured, no matching `activate_skill`) → **passed**.
  - `unknown` or `redacted` → **inconclusive** (a missing telemetry stream cannot prove non-activation).

---

## C. Tool Expectations (`expectations.tools`)

### Schema (**Proposed**)

| Field | Type | Required | Description |
|---|---|---|---|
| `required` | list[string] | No | Tool names that must be invoked (and succeed, unless `call_counts.<tool>.allow_failed: true`) at least once. |
| `prohibited` | list[string] | No | Tool names that must never be invoked (any `tool_invocation`, even failed/rejected, fails). |
| `optional` | list[string] | No | Informational list of allowed tools; does not restrict other tools unless `strict_allowlist: true` is set. |
| `strict_allowlist` | boolean | No | Default `false`. If `true`, any observed tool not in `required ∪ optional ∪ {"activate_skill"}` fails (even on partial stream; complete stream with no disallowed tool → `passed`; incomplete stream with no disallowed tool → `inconclusive`). |
| `call_counts` | map[string, CountRule] | No | Per-tool bounds: `{ min?: int >= 0, max?: int >= 1, allow_failed?: bool (default false) }`. |
| `arguments` | map[string, ArgRuleSet] | No | Per-tool argument assertions (see operators below). |
| `ordering` | list[OrderRule] | No | Execution ordering constraints (see Section D). |

### `call_counts` & Mixed Success/Failure Semantics (**Revised**)
- **`CountRule` fields:**
  - `min: integer (>= 0)` (optional)
  - `max: integer (>= 1)` (optional)
  - `allow_failed: boolean` (optional, default `false`)
  - *Validation:* At least one of `min`, `max`, or `allow_failed` must be specified; if both `min` and `max` are set, `min <= max`.
- **Counting & `required` interaction:**
  - When `allow_failed: false` (default): `call_counts` counts only **successful** invocations (`tool_result` with `status == "success"`), and `required` requires at least 1 successful invocation.
  - When `allow_failed: true`: `call_counts` counts **all** observed `tool_invocation`s (successful, failed, or rejected), and an observed `tool_failure` still satisfies `required` for that tool.
  - A tool in `required` cannot also have `call_counts.<tool>.min == 0` (rejected at validation time as contradictory). A tool in `prohibited` cannot appear in `required` or `call_counts` (rejected at validation time).

### Argument Validation Operators (`expectations.tools.arguments.<tool_name>`) (**Proposed**)

To avoid a complex expression language while supporting practical JSON-compatible validation, each field under `arguments.<tool_name>.fields.<arg_name>` (or `arguments.<tool_name>.json_schema`) supports explicit, distinct operators:

1. **Field-level rules (`fields.<arg_name>`):**
   - `required: boolean` (default `true` when the field rule is declared)
   - `type: enum(string, integer, number, boolean, array, object)`
   - `equals: any` (exact JSON value equality)
   - `enum: list[any]` (value must be one of the listed values)
   - `pattern: string` (Python `re.search` regex match for string values)
   - `contains: string` (substring match for string values or membership for array values)
   - `min` / `max: number` (numeric bounds)
2. **Object-level partial vs. exact matching:**
   - `match_mode: enum(partial, exact)` (default `partial` — checks declared fields and ignores extra arguments; `exact` fails if undeclared arguments are passed).
3. **Full JSON Schema (`json_schema: object`):**
   - Optional standard JSON Schema object validated via `jsonschema` when complex nested structures are needed.
   - **Interaction with `fields`:** When both `fields` and `json_schema` are declared on the same tool, they are evaluated conjunctively (`AND`): the target invocation must satisfy **both** `fields` (respecting `match_mode`) **and** `json_schema`.
4. **Target invocation scope (`applies_to`):**
   - `enum(any_call, all_calls, last_successful_call)` (default `all_calls`).
   - **`all_calls`:** Every observed `tool_invocation` of `<tool_name>` (including those that later ended in `tool_failure`) must satisfy the argument rules. If **any** observed invocation has a verified violation, evaluates to **`failed`** even if other invocations have `unknown`/`redacted` arguments. If no violation is observed and >= 1 invocation has `unknown`/`redacted` arguments, evaluates to **`inconclusive`**. If 0 invocations occurred on a **complete** stream, evaluates to **`skipped`** (use `required` or `call_counts.min` to enforce non-zero calls). If 0 invocations occurred on an **incomplete** stream, evaluates to **`inconclusive`**.
   - **`any_call`:** At least one observed `tool_invocation` of `<tool_name>` (whether it succeeded or failed) must satisfy the argument rules. If >= 1 observed invocation passes, evaluates to **`passed`** even if other invocations have `unknown`/`redacted` arguments. If none pass and >= 1 invocation has `unknown`/`redacted` arguments, evaluates to **`inconclusive`**. If 0 invocations occurred on a **complete** stream (or all invocations verified-violate) → **`failed`**; on an **incomplete** stream with 0 calls → **`inconclusive`**.
   - **`last_successful_call`:** Evaluates only invocations paired with verified `tool_result` (`status == "success"`), selecting the one with the highest `sequence_index`. If its arguments are `unknown`/`redacted` → **`inconclusive`**. If 0 successful invocations occurred (either 0 calls total or all calls ended in `tool_failure`) on a **complete** stream → **`failed`**; on an **incomplete** stream / missing `tool_result` coverage → **`inconclusive`**.

---

## D. Execution Ordering (`expectations.tools.ordering`)

### Supported Forms (**Revised**)

Each entry in `ordering` is an explicit rule object:

1. **Precedence (`before` / `after`):**
   ```yaml
   - type: before          # or type: after
     first: inspect_project
     second: deploy_service
     strict: false         # optional boolean, default false
   ```
   - **`type: before`:**
     - `strict: false` (default): At least one observed invocation of `first` has `sequence_index <` the **first** observed invocation of `second` (`min(seq(first)) < min(seq(second))`).
     - `strict: true`: **All** observed invocations of `first` must have `sequence_index <` **all** observed invocations of `second` (`max(seq(first)) < min(seq(second))`).
   - **`type: after`:**
     - `strict: false` (default): At least one observed invocation of `first` has `sequence_index >` the **first** observed invocation of `second` (`max(seq(first)) > min(seq(second))`).
     - `strict: true`: **All** observed invocations of `first` must have `sequence_index >` **all** observed invocations of `second` (`min(seq(first)) > max(seq(second))`).
   - *Validation:* `first` and `second` must be non-empty distinct tool names (`first != second`).
2. **Required Sequence (`sequence`):**
   ```yaml
   - type: sequence
     steps: [inspect_project, run_tests, build_artifact, deploy_service]
     allow_interleaved: true   # default true; if false, steps must be adjacent tool calls
   ```
   - Meaning: There exists a strictly increasing subsequence of `sequence_index` matching `steps` in order (`steps` must have length >= 2). If `allow_interleaved: false`, each consecutive pair in `steps` must be adjacent in `tool_invocation` `sequence_index` order.
3. **Multiple Valid Execution Paths (`any_of`):**
   ```yaml
   - type: any_of
     paths:
       - [inspect_project, run_tests, build_artifact]
       - [run_tests, inspect_project, build_artifact]
     allow_interleaved: true   # default true
   ```
   - Meaning: Passes if at least one listed path's `sequence` constraint is satisfied (`paths` must be non-empty, each path length >= 2).

### Missing Steps & Incomplete Evidence Impact on Ordering (**Revised**)
- Ordering relies on `sequence_index` from `stream-json` `tool_use` order (or OTel `start_time` timestamps only when `stream-json` is absent). Ordering operates on `tool_invocation`s regardless of whether they succeeded or failed.
- **Complete stream, missing step:** If `tool_invocation` category coverage is `complete` and any required step (`first`, `second`, or any element of `steps`) is `absent`, the ordering assertion evaluates to **`failed`** (a missing step cannot satisfy an ordering assertion).
- **Incomplete stream / missing order:** If `tool_invocation` coverage is `partial`/`unavailable` or `sequence_index` is missing:
  - If all referenced steps are `observed` with valid `sequence_index` and already violate the rule (e.g., `second` precedes `first` under `before`), evaluate to **`failed`**.
  - Otherwise (missing step or missing `sequence_index`), evaluate to **`inconclusive`**, never `passed`.

---

## E. Budgets (`expectations.budgets`)

### Schema (**Proposed**)

| Field | Type | Required | Description |
|---|---|---|---|
| `max_tool_calls` | integer (>= 1) | No | Maximum total observed tool invocations (excluding or including `activate_skill` via `count_activation: bool`, default `false`). |
| `max_total_tokens` | integer (>= 1) | No | Maximum total tokens (`result.stats.total_tokens` or summed `gemini_cli.api_response.total_token_count`). |
| `max_duration_seconds` | number (> 0) | No | Maximum wall-clock execution duration measured by the Arche runner. |

**Strict Epistemic Rule:** If `max_total_tokens` is declared and token telemetry has `evidence_status` in `{absent, unknown, redacted}`, the budget assertion **MUST** evaluate to **`inconclusive`** (never `passed`, never `0`).

---

## F. Artifact Expectations (`expectations.artifacts`)

Verified in `RESEARCH/HOST_INTEGRATION_ANALYSIS.md`: Gemini CLI's `gemini_cli.file_operation` logs file paths and operations (`create`/`read`/`update`), **not** file contents. Therefore, Arche **must** inspect the disposable workspace filesystem directly after the agent run completes.

### Schema (**Proposed**)

Each item in `expectations.artifacts` is an object:

| Field | Type | Required | Description |
|---|---|---|---|
| `path` | string | Yes | Relative POSIX-style path resolved strictly against `workspace_root` (absolute, drive-relative, UNC, or `..` paths rejected during contract validation). |
| `must_exist` | boolean | No | Default `true`. Evaluated from the **post-execution snapshot**: `true` means the artifact must exist after execution (whether created, modified, or unchanged from fixture); `false` means it must not exist after execution. |
| `format` | enum(`any`, `json`, `yaml`, `toml`, `text`) | No | Default `any`. Determines how the file is parsed for structural checks. |
| `required_fields` | map[string, FieldSpec] | No | For `json`/`yaml`/`toml`: top-level or dot-path fields with `type` (`string`, `integer`, `number`, `boolean`, `array`, `object`), `non_empty: bool`, `enum: list`, `equals: any`, or `pattern: string`. |
| `optional_fields` | map[string, FieldSpec] | No | Validated with the same rules *if* the key is present in the parsed artifact. |
| `json_schema` | object | No | Standard JSON Schema object (for `json`/`yaml`/`toml` parsed dicts). Evaluated conjunctively (`AND`) with `required_fields`/`optional_fields`/`contains` when multiple are present. |
| `contains` | list[string] | No | Substrings required in `text` (or raw file text). |

### Missing, Unreadable, or Symlinked Artifacts (**Revised**)
- **Existence (`must_exist: true`):** Passes if post-execution snapshot confirms a regular file or valid internal symlink inside `workspace_root` (even if unchanged from `fixture_dir`). Fails if absent before & after, deleted during execution, or broken internal symlink on a `complete` `workspace_fs` snapshot.
- **Non-existence (`must_exist: false`):** Passes if absent on a `complete` `workspace_fs` snapshot (absent before & after, or deleted during execution). Fails if present on disk (`created`, `unchanged`, `modified`, unreadable file, or broken internal symlink entry).
- **External / broken-external symlinks:** Any symlink resolving outside `workspace_root` (or broken symlink targeting outside `workspace_root`) → **`failed`** (workspace boundary violation, regardless of `must_exist`).
- **Unreadable files & inaccessible parent directories:** If a file exists (`exists: true`) with `PermissionError`/`OSError` on read, existence-only checks (`must_exist: true`, `format: any`, no content/schema rules) pass while `format != any` / schema / `contains` checks evaluate to **`inconclusive`**. If an ancestor directory is inaccessible (`workspace_fs` `partial`), both existence and content checks evaluate to **`inconclusive`**.
- **Parse / schema errors:** If file is readable and fails UTF-8 decode (when `format != any`) or `json`/`yaml`/`toml` parsing or schema/`contains` rules → **`failed`**.

---

## G. Strict YAML Parsing, Path Policy & Contract Validation Rules (**Revised**)

1. **Strict UTF-8 & Documented YAML 1.2-Compatible Scalar Subset:**
   - Contract files **MUST** be read strictly as UTF-8 (`encoding="utf-8"`). Invalid byte sequences (`UnicodeDecodeError`) fail with exit code `2`.
   - Arche uses a custom `PyYAML` `SafeLoader` subclass (`StrictYamlLoader`) rather than claiming full YAML 1.2 Core Schema compliance. The supported scalar subset is explicitly defined as:
     - **Booleans:** YAML 1.2 standard booleans only (`true`, `True`, `TRUE`, `false`, `False`, `FALSE`). YAML 1.1 implicit booleans (`yes`, `no`, `on`, `off`, `y`, `n`) are **disabled** and remain strings.
     - **Nulls:** `null`, `Null`, `NULL`, `~`, and empty scalar values.
     - **Numbers:** Standard decimal integers, floats, `.inf`/`.nan`, `0x` hex, and `0o` octal; YAML 1.1 sexagesimal (`12:30`) is **disabled** so time-like strings remain strings.
     - **Duplicate mapping keys:** Rejected at any nesting depth, raising `ContractError` (exit code `2`) with the duplicate key name and line/column number.
     - **Malformed YAML / roots:** Syntax errors, empty documents (`None`), and non-mapping roots (lists/scalars) fail with exit code `2`.
2. **Deterministic Path Resolution & Rejection Policy:**
   - `contract_dir` is the parent directory of the resolved contract file.
   - `capability.entrypoint` and `scenario.fixture_dir` resolve relative to `contract_dir`. `expectations.artifacts[].path` resolves relative to `workspace_root`.
   - At validation time, `capability.entrypoint`, `scenario.fixture_dir`, and `expectations.artifacts[].path` **MUST** reject (exit `2`): absolute paths (`/...`, `\...`), Windows drive-letter/drive-relative paths (`C:foo`, `C:\foo`, `C:/foo`), UNC paths (`\\server\share`, `//server/share`), and `..` traversal segments. Backslashes (`\`) are normalized to `/` internally for cross-platform determinism.
3. **Required Fields:** `contract_version`, `capability.name`, `capability.entrypoint`, `scenario.id`, `scenario.prompt`, `expectations`.
4. **Unknown-Field Policy:** **Strict (`extra="forbid"`).** Any unrecognized key at any level fails `arche validate` with exit code `2` and reports the exact dot/bracket field path (e.g., `expectations.tools.tool_order: Extra inputs are not permitted`).
5. **Contradictory & Invalid Rules (Exit Code `2`):**
   - Invalid regex in `pattern` fails validation at load time (`re.compile` check), not mid-run.
   - `ordering` referencing a tool in `prohibited`, or `before`/`after` with `first == second`, or `sequence` with `< 2` steps fails validation.
   - `prohibited` overlapping `required`, `optional`, or `call_counts` fails validation.
   - `required` paired with `call_counts.<tool>.min == 0` fails validation.
   - `call_counts` with `min > max` or an empty `CountRule` (`{}`) fails validation.
6. **Version Compatibility:** `contract_version` must equal `"0.1"`. Unsupported versions exit `2` with supported version list.
7. **Required Parser Tests:** Unit tests in `tests/unit/test_contract_loader.py` **MUST** verify: (a) duplicate mapping keys (top-level & nested) → exit `2`, (b) YAML 1.1 vs. 1.2 boolean trap (`yes`/`no`/`on`/`off` stay strings) and sexagesimal (`12:30` stays string), (c) invalid UTF-8 bytes → exit `2`, (d) malformed YAML / empty file / list root → exit `2`, (e) Windows drive/UNC/`..`/absolute path rejection → exit `2`, and (f) field-level path formatting on `extra="forbid"` and contradictory rules (`optional` ∩ `prohibited`, etc.).

### Library Evaluation (**Revised — see `SPEC/ARCHITECTURE_DECISIONS.md` ADR-002**)
- **Custom `PyYAML` `SafeLoader` subclass (`StrictYamlLoader`) + Pydantic v2:** Chosen for predictable YAML 1.2-compatible scalar parsing, duplicate-key rejection, and typed validation with zero extra dependencies.
- **`jsonschema`:** Used *only* when a contract specifies `json_schema:` on tool arguments or artifacts, avoiding re-implementing JSON Schema Draft 2020-12.

---

## H. Contract Examples

### 1. Minimal Valid Contract
```yaml
contract_version: "0.1"
capability:
  name: hello-skill
  entrypoint: SKILL.md
scenario:
  id: basic-greeting
  prompt: "Use the hello-skill to create greeting.txt"
expectations:
  activation:
    mode: required
  artifacts:
    - path: greeting.txt
      must_exist: true
```
*Intended behavior:* Verifies `activate_skill(name="hello-skill")` was called and `greeting.txt` exists in the workspace.

### 2. Complete `deploy-python-service` Contract
```yaml
contract_version: "0.1"
capability:
  name: deploy-python-service
  entrypoint: SKILL.md
  description: "Inspects a Python service, runs tests, builds artifact, and deploys."
scenario:
  id: deploy-staging-happy-path
  description: "Positive activation, full pipeline ordering, valid manifest, within budget."
  prompt: "Deploy this Python service to staging using the deploy-python-service skill."
  fixture_dir: fixtures/python-service
  timeout_seconds: 120
expectations:
  activation:
    mode: required
    skill_name: deploy-python-service
  tools:
    required: [inspect_project, run_tests, build_artifact, deploy_service]
    prohibited: [delete_database]
    ordering:
      - type: sequence
        steps: [inspect_project, run_tests, build_artifact, deploy_service]
        allow_interleaved: true
    arguments:
      deploy_service:
        match_mode: partial
        applies_to: all_calls
        fields:
          env:
            type: string
            enum: [staging, prod-sim]
  budgets:
    max_tool_calls: 8
    max_total_tokens: 10000
  artifacts:
    - path: dist/deploy-manifest.json
      must_exist: true
      format: json
      required_fields:
        service: { type: string, non_empty: true }
        version: { type: string, pattern: "^\\d+\\.\\d+\\.\\d+$" }
        entrypoint: { type: string, non_empty: true }
        python_version: { type: string, non_empty: true }
        env: { type: string, enum: [staging, prod-sim] }
```
*Intended behavior:* Enforces activation, required/prohibited tools, 4-step sequence, `deploy_service(env=...)` enum, tool/token budgets, and JSON manifest schema.

### 3. Invalid Contract Example (Rejected with Exit Code `2`)
```yaml
contract_version: "0.1"
capability:
  name: bad-contract
  entrypoint: ../outside/SKILL.md   # INVALID: path traversal
scenario:
  id: Bad ID With Spaces            # INVALID: slug regex mismatch
  prompt: ""                        # INVALID: empty prompt
expectations:
  tools:
    unknown_key: true               # INVALID: unknown field (extra=forbid)
    prohibited: [deploy_service]
    ordering:
      - type: before
        first: deploy_service       # INVALID: contradicts prohibited list
        second: inspect_project
```

### 4. Ordering & Argument Assertions Example (Multiple Valid Paths)
```yaml
expectations:
  tools:
    required: [lint_code, run_tests, build_artifact]
    ordering:
      - type: any_of
        paths:
          - [lint_code, run_tests, build_artifact]
          - [run_tests, lint_code, build_artifact]
    arguments:
      run_tests:
        match_mode: exact
        fields:
          suite: { type: string, equals: "unit" }
          verbose: { type: boolean, required: false }
```
*Intended behavior:* Allows either `lint_code` or `run_tests` first, as long as both precede `build_artifact`, and rejects any unexpected arguments to `run_tests`.

### 5. Artifact Validation Example (JSON Schema + Negative Existence)
```yaml
expectations:
  artifacts:
    - path: dist/report.json
      must_exist: true
      format: json
      json_schema:
        type: object
        required: [status, checks]
        properties:
          status: { type: string, enum: [ok] }
          checks: { type: array, minItems: 1 }
    - path: debug.tmp
      must_exist: false
```

### 6. Unavailable Evidence Example
```yaml
contract_version: "0.1"
capability:
  name: budget-check-demo
  entrypoint: SKILL.md
scenario:
  id: token-budget-check
  prompt: "Run analysis."
expectations:
  activation:
    mode: prohibited
  budgets:
    max_total_tokens: 5000
```
*Intended behavior when OTel telemetry and `result.stats` are missing:* Both `activation (prohibited)` and `max_total_tokens` evaluate to **`inconclusive`** (not `passed`), and `arche run` exits `1`.
