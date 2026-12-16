# Arche Contract Reference (v0.1)

Arche contracts are strict, UTF-8 YAML files validated by `StrictYamlLoader` and Pydantic v2 models (`src/arche/contracts/models.py`, `src/arche/contracts/loader.py`). Any unknown field, duplicate mapping key, invalid path, or contradictory rule fails validation with exit code `2`.

---

## 1. Strict YAML Parsing Rules (`StrictYamlLoader`)

Arche uses a custom `StrictYamlLoader(yaml.SafeLoader)` that enforces a predictable YAML 1.2-compatible scalar subset:

- **UTF-8 required:** Contract bytes are decoded strictly as UTF-8. Invalid byte sequences fail with `ContractError` (exit `2`).
- **5 MiB size limit & NUL-byte guards:** Contract files exceeding `5 MiB` (`5,242,880` bytes) are rejected before YAML parsing with `ContractError` (exit `2`). NUL bytes (`\x00`) in contract file paths, YAML text, or CLI path arguments (`--output-dir`, `--out`, `report <input_path>`) are rejected cleanly without unhandled `ValueError` tracebacks.
- **Root mapping required:** Empty files or non-mapping roots (lists, scalars) are rejected.
- **No duplicate keys:** Duplicate mapping keys at any nesting level raise `DuplicateKeyError` with exact line and column numbers.
- **YAML 1.2 booleans only:** Only `true`, `True`, `TRUE`, `false`, `False`, and `FALSE` resolve to booleans. YAML 1.1 aliases such as `yes`, `no`, `on`, `off`, `y`, and `n` remain strings.
- **No sexagesimal coercion:** Values such as `12:30` remain strings rather than being coerced to base-60 integers or floats.
- **No extra fields:** All contract models use `extra="forbid"`. Typos or unknown keys (for example `expectations.tools.tool_order`) are rejected with exact dot/bracket field locations.
- **Type-preserving JSON equality & `bool`-safe numbers:** Contract validation and evaluation treat `true`/`false` strictly as booleans (`True != 1`, `False != 0`). Booleans are rejected for integer and numeric fields such as `timeout_seconds`, `CountRule.min/max`, `ArgFieldRule.min/max`, and `BudgetsExpectation`.

---

## 2. Path Validation & Containment (`normalize_contract_relpath`)

All local paths declared in a contract (`capability.entrypoint`, `scenario.fixture_dir`, `scenario.mcp_fixture.command` when it contains path separators, and `expectations.artifacts[].path`) are normalized to relative POSIX segments and checked against strict rules:

- Empty or whitespace-only paths are rejected.
- NUL bytes (`\x00`) are rejected.
- Absolute paths (leading `/` or `\`), UNC prefixes (`//` or `\\`), and Windows drive or drive-relative prefixes (`C:\...`, `C:/...`, `C:foo`) are rejected.
- Parent traversal (`..` in any `/` or `\` segment) and `.`-only paths are rejected.
- On disk (`arche validate` / `arche run`), `capability.entrypoint`, `scenario.fixture_dir`, and relative `scenario.mcp_fixture.command` / script arguments must resolve inside the contract's directory (`contract_dir`) without escaping through symlinks.

---

## 3. Top-Level Structure

```yaml
contract_version: "0.1"

capability:
  name: deploy-python-service
  entrypoint: SKILL.md
  description: Optional description
  version: "0.1.0"

scenario:
  id: deploy-staging-happy-path
  description: Optional scenario description
  prompt: "Use the deploy-python-service skill..."
  fixture_dir: fixtures/python-service
  mcp_fixture:
    command: python
    args:
      - mock_mcp.py
    env: {}
  timeout_seconds: 30

expectations:
  activation: ...
  tools: ...
  budgets: ...
  artifacts: ...

metadata:
  owner: team-name
```

| Field | Type | Required | Notes |
|---|---|---|---|
| `contract_version` | `"0.1"` | Yes | Must be the string `"0.1"`. |
| `capability` | `CapabilityConfig` | Yes | Capability metadata and entrypoint path. |
| `scenario` | `ScenarioConfig` | Yes | Prompt, workspace fixture, optional MCP fixture, and timeout. |
| `expectations` | `ExpectationsConfig` | Yes | Deterministic assertions across activation, tools, budgets, and artifacts. |
| `metadata` | `dict[str, Any]` | No | Free-form mapping copied into `EvaluationReport.contract_summary.metadata`. Default `{}`. |

---

## 4. `capability` (`CapabilityConfig`)

| Field | Type | Required | Default | Rules |
|---|---|---|---|---|
| `name` | `string` | Yes | — | Stripped non-empty single-segment identifier matching `^[A-Za-z0-9][A-Za-z0-9._-]*$` (forbids `/`, `\`, `..`, NUL bytes, and leading `.`). Used as the staged directory name under `.gemini/skills/<name>/` and default skill name for activation checks. |
| `entrypoint` | `string` | Yes | — | Validated via `normalize_contract_relpath`. Must exist as a regular file inside `contract_dir`. |
| `description` | `string \| null` | No | `null` | Optional human-readable description. |
| `version` | `string \| null` | No | `null` | Optional version string copied into `contract_summary.capability_version`. |

---

## 5. `scenario` (`ScenarioConfig` & `McpFixtureConfig`)

| Field | Type | Required | Default | Rules |
|---|---|---|---|---|
| `id` | `string` | Yes | — | Must match `^[a-z0-9][a-z0-9_-]*$`. |
| `description` | `string \| null` | No | `null` | Optional scenario description. |
| `prompt` | `string` | Yes | — | Non-empty, non-whitespace string passed to the host adapter. |
| `fixture_dir` | `string \| null` | No | `null` | Relative path to a directory inside `contract_dir` whose contents are copied into the disposable workspace root before execution. External symlinks inside `fixture_dir` are rejected. |
| `mcp_fixture` | `McpFixtureConfig \| null` | No | `null` | Optional local stdio MCP server specification. |
| `timeout_seconds` | `integer` | No | `120` | Positive integer (`> 0`; booleans rejected). Can be overridden at runtime via `arche run --timeout <N>`. |

### `scenario.mcp_fixture` (`McpFixtureConfig`)

| Field | Type | Required | Default | Rules |
|---|---|---|---|---|
| `command` | `string` | Yes | — | Non-empty, non-`.`, non-`..`, no NUL bytes. Bare command names (`python`, `node`, etc.) resolve via `sys.executable` (for `python`/`python3`) or `PATH`. Any value containing `/`, `\`, or `^[A-Za-z]:` is validated with `normalize_contract_relpath` and must exist inside `contract_dir`. |
| `args` | `list[string]` | No | `[]` | Rejects NUL bytes, UNC prefixes, Windows drive prefixes, leading `/` or `\` on non-flag arguments (not starting with `-`), and `..` segments. Existing relative script paths in `contract_dir` are verified not to escape via symlinks. |
| `env` | `dict[string, string]` | No | `{}` | Additional environment variables passed to the MCP server subprocess. Never serialized into normalized traces or reports. |

---

## 6. `expectations` (`ExpectationsConfig`)

All four sections under `expectations` are optional, though a meaningful contract normally specifies at least one.

### 6.1 `expectations.activation` (`ActivationExpectation`)

Verifies `capability_activation` events (derived from `activate_skill`).

| Field | Type | Required | Default | Rules |
|---|---|---|---|---|
| `mode` | `"required" \| "prohibited" \| "optional"` | Yes | — | `required` passes only on observed activation with `success: true`; `prohibited` passes only when activation coverage is `complete` and zero matching activations occurred; `optional` emits `skipped`. |
| `skill_name` | `string \| null` | No | `null` | Non-empty when provided. Defaults to `capability.name` (`Contract.effective_skill_name()`). |

---

### 6.2 `expectations.tools` (`ToolsExpectation`)

| Field | Type | Required | Default | Notes |
|---|---|---|---|---|
| `required` | `list[string]` | No | `[]` | Each tool must be invoked at least once. Unless `call_counts.<tool>.allow_failed` is `true`, at least one invocation must have a verified successful `tool_result`. |
| `prohibited` | `list[string]` | No | `[]` | Emits `tools.prohibited`. Fails immediately if any prohibited tool is observed; passes only when `tool_invocation` coverage is `complete` with zero calls. |
| `optional` | `list[string]` | No | `[]` | Allowed tools that are not required. Relevant when `strict_allowlist: true`. |
| `strict_allowlist` | `boolean` | No | `false` | When `true`, emits `tools.strict_allowlist`. Every observed tool must be in `required ∪ optional ∪ {"activate_skill"}`. |
| `call_counts` | `dict[string, CountRule]` | No | `{}` | Per-tool invocation count bounds. |
| `arguments` | `dict[string, ArgRuleSet]` | No | `{}` | Per-tool argument assertions. |
| `ordering` | `list[OrderingRule]` | No | `[]` | Ordered execution constraints over tool invocations. |

#### Cross-field contradiction rules on `expectations.tools`

Contract loading rejects contradictory tool expectations:
- `prohibited` cannot overlap with `required`, `optional`, `call_counts` keys, or `arguments` keys.
- Any tool in `required` cannot have `call_counts.<tool>.min == 0`.
- No rule in `ordering` (`first`, `second`, `steps`, or `paths`) may reference a tool listed in `prohibited`.

#### `call_counts.<tool>` (`CountRule`)

At least one of `min`, `max`, or `allow_failed` must be explicitly specified (`{}` is rejected).

| Field | Type | Default | Rules |
|---|---|---|---|
| `min` | `integer \| null` | `null` | `>= 0` (booleans rejected). Must be `<= max` when both are set. |
| `max` | `integer \| null` | `null` | `>= 1` (booleans rejected). |
| `allow_failed` | `boolean` | `false` | When `false`, only invocations with verified successful `tool_result` count toward `min`/`max` satisfaction (and unconfirmed calls prevent passing `max`). When `true`, all `tool_invocation` events count regardless of result status. |

#### `arguments.<tool>` (`ArgRuleSet` & `ArgFieldRule`)

`ArgRuleSet` requires at least one of: non-empty `fields`, non-null `json_schema`, or `match_mode: exact` with an explicit `fields` key (for example `fields: {}` to assert zero arguments).

| Field | Type | Default | Notes |
|---|---|---|---|
| `match_mode` | `"partial" \| "exact"` | `"partial"` | `exact` fails if any argument key is present outside `fields`. |
| `applies_to` | `"any_call" \| "all_calls" \| "last_successful_call"` | `"all_calls"` | Note: if the tool has 0 invocations on a complete stream, `all_calls` evaluates to `skipped`, while `any_call` and `last_successful_call` evaluate to `failed`. |
| `fields` | `dict[string, ArgFieldRule]` | `{}` | Top-level argument key rules. |
| `json_schema` | `dict[string, Any] \| null` | `null` | JSON Schema Draft 2020-12 object validated at load time (`check_schema`) and evaluated conjunctively (`AND`) with `fields`. |

Each entry in `fields` (`ArgFieldRule`) supports:

| Field | Type | Default | Semantics |
|---|---|---|---|
| `required` | `boolean` | `true` | Whether the argument key must exist. |
| `type` | `"string" \| "integer" \| "number" \| "boolean" \| "array" \| "object" \| null` | `null` | JSON type check (`bool` is never accepted as `integer` or `number`). |
| `equals` | `any` | unset | Presence-tracked via `model_fields_set` (so `equals: null` is supported). Uses type-preserving JSON equality (`True != 1`, `False != 0`). |
| `enum` | `list[any] \| null` | `null` | Non-empty list if provided. Uses type-preserving JSON equality. |
| `pattern` | `string \| null` | `null` | Regex compiled via `re.compile` at load time; evaluated with `re.search` on string values. |
| `contains` | `string \| null` | `null` | Substring check on `str` values, or type-preserving element membership on `array` (`list`) values. |
| `min` | `integer \| number \| null` | `null` | Inclusive numeric lower bound (booleans and non-finite floats rejected). Must be `<= max` if both set. |
| `max` | `integer \| number \| null` | `null` | Inclusive numeric upper bound (booleans and non-finite floats rejected). |

#### `ordering[]` (`OrderingRule` discriminated union on `type`)

1. **`before` / `after` (`BeforeAfterOrderRule`)**:
   ```yaml
   - type: before   # or "after"
     first: inspect_project
     second: deploy_service
     strict: false
   ```
   - `first` and `second` must be distinct non-empty tool names.
   - `before` with `strict: false`: `min(first) < min(second)`.
   - `before` with `strict: true`: `max(first) < min(second)` (every `first` precedes every `second`, requiring complete coverage to pass).
   - `after` with `strict: false`: `max(first) > min(second)`.
   - `after` with `strict: true`: `min(first) > max(second)` (every `first` follows every `second`, requiring complete coverage to pass).

2. **`sequence` (`SequenceOrderRule`)**:
   ```yaml
   - type: sequence
     steps:
       - inspect_project
       - run_tests
       - build_artifact
       - deploy_service
     allow_interleaved: true
   ```
   - `steps` must contain at least 2 non-empty tool names.
   - Evaluated over the filtered primary `tool_invocation` stream ordered by `sequence_index` (excluding `tool_result`, `model_response`, `token_usage`, and uncorrelated OTel events).
   - `allow_interleaved: true` matches an ordered subsequence; `allow_interleaved: false` requires contiguous `tool_invocation` steps.

3. **`any_of` (`AnyOfOrderRule`)**:
   ```yaml
   - type: any_of
     paths:
       - [inspect_project, deploy_service]
       - [inspect_project, run_tests, deploy_service]
     allow_interleaved: true
   ```
   - `paths` must be non-empty, and every path must have at least 2 non-empty tool names.
   - Passes if any candidate path matches according to `allow_interleaved`.

---

### 6.3 `expectations.budgets` (`BudgetsExpectation`)

| Field | Type | Default | Rules |
|---|---|---|---|
| `max_tool_calls` | `integer \| null` | `null` | `>= 1`. Counts observed primary `tool_invocation` events. |
| `count_activation` | `boolean` | `false` | Whether `activate_skill` counts toward `max_tool_calls`. |
| `max_total_tokens` | `integer \| null` | `null` | `>= 1`. Uses `stream-json` `result.stats` `total_tokens` (or `total`) when observed; otherwise sums observed OTel `gemini_cli.api_response` `token_usage` events. |
| `max_duration_seconds` | `number \| null` | `null` | `> 0` (booleans rejected). Evaluated against runner wall-clock `execution_timing` (`duration_ms / 1000.0`). |

---

### 6.4 `expectations.artifacts[]` (`ArtifactExpectation` & `ArtifactFieldSpec`)

Each artifact entry produces `artifacts[i].existence` (and `artifacts[i].content` when `must_exist: true`, the file exists on disk without symlink violation, and any content/schema rule is configured), plus an entry in `EvaluationReport.artifacts`.

| Field | Type | Required | Default | Rules |
|---|---|---|---|---|
| `path` | `string` | Yes | — | Workspace-relative path validated via `normalize_contract_relpath`. |
| `must_exist` | `boolean` | No | `true` | Evaluated against the **post-execution** disk state. Symlink escapes fail regardless of `must_exist`. Broken internal symlinks fail `must_exist: true` and also fail `must_exist: false`. |
| `format` | `"any" \| "json" \| "yaml" \| "toml" \| "text"` | No | `"any"` | `yaml` is parsed with `StrictYamlLoader`; `toml` with `tomllib`; `json` with `json.loads`. Structured checks (`required_fields`, `optional_fields`, `json_schema`) require `format` in `{"json", "yaml", "toml"}`. |
| `required_fields` | `dict[string, ArtifactFieldSpec]` | No | `{}` | Dot-path field assertions (`a.b.c`) that must exist on a mapping root. |
| `optional_fields` | `dict[string, ArtifactFieldSpec]` | No | `{}` | Dot-path field assertions validated only when present. |
| `json_schema` | `dict[string, Any] \| null` | No | `null` | JSON Schema Draft 2020-12 schema validated at load time and checked against the parsed artifact. |
| `contains` | `list[string]` | No | `[]` | Substrings that must appear in the decoded UTF-8 file text. |

Each `ArtifactFieldSpec` supports:
- `type`: `"string" | "integer" | "number" | "boolean" | "array" | "object" | null` (`bool` rejected for `integer`/`number`).
- `non_empty`: `boolean | null` (`true` requires non-whitespace `str` or non-empty `list`/`dict`; `false` requires whitespace-only/empty `str` or empty `list`/`dict`).
- `enum`: `list[any] | null` (non-empty list, type-preserving JSON equality).
- `equals`: `any` (presence-tracked, type-preserving JSON equality).
- `pattern`: `string | null` (regex compiled at load time, matched with `re.search` on strings).
