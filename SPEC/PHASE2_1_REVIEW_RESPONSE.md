# Arche Phase 2.1 — Product Owner Review Response

**Date:** December 5, 2026  
**Target Release:** January 1, 2027 (Public Developer Preview, v0.1)  
**Scope Status:** Preserved (0 capabilities added; counting clarification only)

---

## 1. Review Findings & Exact Corrections

### Finding 1: Evidence Completeness
- **Correction Made:** Defined evidence completeness across five explicit dimensions: (1) file capture completeness (`captured | truncated | missing`), (2) parsing completeness (`complete | partial | failed`), (3) static source authority per event type, (4) event-category coverage (`complete | partial | unavailable`), and (5) field-level availability (`observed | absent | redacted | unknown`). Added an explicit rule that a complete file does not imply complete visibility into every host event, restricted `absent` strictly to verified-complete authoritative sources, and added concrete examples for `activation`, `tool_invocation`, `token_usage`, and `artifact_event`.
- **Files & Sections Modified:**
  - `SPEC/EVENT_MODEL.md` §2, §5 (`5.1`–`5.3`)
  - `SPEC/EVALUATOR_AND_CLI.md` §1, §3, §5

### Finding 2: OTel Correlation
- **Correction Made:** Removed the assumption that equal `(session_id, function_name)` event counts prove identity. Direct IDs (`tool_id` within `stream-json`, or future shared `tool_call_id`) are preferred. Uncorrelated OTel `tool_call` events are preserved independently (`confidence: "uncorrelated"`, `correlation_status: "uncorrelated"`) without double-counting in evaluators, and uncertain OTel attributes (`decision`, `tool_type`, `mcp_server_name`, `prompt_id`) are never attached to `stream-json` `tool_invocation` events as confirmed facts. Added five required correlation test scenarios (repeated calls, retries, reordered events, partial logs, mismatched counts) and kept ADR-004 `Provisional`.
- **Files & Sections Modified:**
  - `SPEC/ARCHITECTURE_DECISIONS.md` (ADR-004)
  - `SPEC/EVENT_MODEL.md` §3, §6, §7

### Finding 3: Contract Schema Consistency
- **Correction Made:** Documented `CountRule.allow_failed` (default `false`) and its interaction with `required` and `prohibited`; added explicit `type: after` alongside `type: before` and defined `strict: bool` (`false` vs. `true`) for both; defined missing ordering-step behavior under complete (`failed`) and incomplete (`inconclusive`, unless an observed violation is already proven) evidence; defined zero-call behavior for `applies_to` (`all_calls` → `skipped` on complete stream / `inconclusive` on incomplete; `any_call` and `last_successful_call` → `failed` on complete stream / `inconclusive` on incomplete); and clarified mixed success/failure invocation semantics across `required`, `prohibited`, `call_counts`, `arguments`, and `ordering` without introducing an expression language.
- **Files & Sections Modified:**
  - `SPEC/CONTRACT_SCHEMA.md` §C, §D, §G
  - `SPEC/EVALUATOR_AND_CLI.md` §3

### Finding 4: Artifact Provenance
- **Correction Made:** Required both a pre-execution workspace snapshot (after fixture copy, before `HostAdapter.run()`) and a post-execution workspace snapshot (before cleanup) with deterministic sorted-path SHA-256 comparison. Defined `created`, `modified`, `deleted`, `unchanged`, and `unknown` explicitly, forbade claiming `created` or `modified` from a final snapshot alone, and specified handling for external/broken symlinks (`symlink_violation: true` → `failed`), inaccessible directories (`workspace_fs` `partial` → `inconclusive`), and unreadable files (`sha256: null`, `operation: "unknown"` → `inconclusive`).
- **Files & Sections Modified:**
  - `SPEC/ARCHITECTURE.md` §3, §4, §6, §7
  - `SPEC/EVENT_MODEL.md` §4, §5 (`5.4`)
  - `SPEC/EVALUATOR_AND_CLI.md` §1, §3

### Finding 5: Privacy and Raw Logs
- **Correction Made:** Explicitly stated that raw logs (`stream-json` stdout, OTel `telemetry.log`, stderr) are retained locally in `--output-dir` by default (never uploaded), are **unsanitized**, and may contain prompts, tool arguments, tool outputs, and secrets (even with `GEMINI_TELEMETRY_LOG_PROMPTS=false`). Distinguished raw logs (verbatim) from normalized outputs (`normalized_trace.json`, `report.json`, `junit.xml`, terminal output) which undergo best-effort secret-pattern redaction before persistence. Prohibited `--verbose`/`ARCHE_DEBUG` from printing environment variables or credentials, and required explicit user warnings to keep `.arche-runs/` gitignored and unshared without review.
- **Files & Sections Modified:**
  - `SPEC/EVENT_MODEL.md` §7, §8
  - `SPEC/ARCHITECTURE.md` §4, §7

### Finding 6: Execution and Workspace Boundaries
- **Correction Made:** Documented trust assumptions for `scenario.mcp_fixture` commands (trusted code running with user OS privileges), subprocess timeout behavior (exit `3`, partial log/post-snapshot collection), child-process-tree termination (POSIX `start_new_session` + `killpg`, Windows `CREATE_NEW_PROCESS_GROUP` / `taskkill /T /F`), runtime `Path.resolve().is_relative_to(workspace_root)` checks, `finally:` workspace cleanup guarantees, and the explicit distinction between disposable filesystem isolation and OS/network security sandboxing—without introducing Docker or Windows `icacls`.
- **Files & Sections Modified:**
  - `SPEC/ARCHITECTURE.md` §4, §6, §7
  - `SPEC/ARCHITECTURE_DECISIONS.md` (ADR-008)

### Finding 7: Strict YAML Parsing
- **Correction Made:** Addressed `PyYAML` `SafeLoader`'s YAML 1.1 quirks by specifying a custom `PyYAML` `SafeLoader` subclass (`StrictYamlLoader`) that enforces YAML 1.2 Core Schema booleans (`true`/`false` only; `yes`/`no`/`on`/`off` stay strings), rejects duplicate mapping keys at any depth with line/column errors, enforces strict UTF-8 decoding, rejects malformed/empty/non-mapping YAML roots, formats Pydantic v2 field-level error paths cleanly, and adds explicit parser unit tests to the test plan.
- **Files & Sections Modified:**
  - `SPEC/CONTRACT_SCHEMA.md` Header, §G
  - `SPEC/ARCHITECTURE_DECISIONS.md` (ADR-002)
  - `SPEC/ARCHITECTURE.md` §4, §6
  - `SPEC/EVALUATOR_AND_CLI.md` §1

### Finding 8: Scope Count
- **Correction Made:** Itemized all 22 v0.1 deliverables explicitly in `SPEC/CONSISTENCY_REPORT.md` as a counting clarification only, with zero added capabilities.
- **Files & Sections Modified:**
  - `SPEC/CONSISTENCY_REPORT.md`

---

## 2. Decision Status Summary

### Approved (Baseline Preserved)
- **ADR-003:** Flat ordered `NormalizedTrace` with explicit `observed | absent | redacted | unknown` states.
- **ADR-005:** 5-state deterministic evaluator (`passed`, `failed`, `inconclusive`, `error`, `skipped`).
- **ADR-009:** Deterministic `FixtureAdapter` baseline + bounded live trials.

### Revised (Phase 2.1 — Awaiting Sign-Off)
- **ADR-002:** Strict YAML 1.2-compatible custom `PyYAML` `SafeLoader` subclass + `Pydantic v2` + `jsonschema`.

### Provisional (Awaiting Owner Sign-Off or Live Verification)
- **ADR-001:** `src/arche/` layout + `pyproject.toml` + `uv` (awaiting PO approval).
- **ADR-004:** Event correlation (`stream-json` `tool_id` + independent OTel preservation; revised in Phase 2.1, pending live multi-turn Gemini CLI verification).
- **ADR-006:** Shared `EvaluationReport` model → Terminal / JSON / JUnit XML (awaiting PO approval).
- **ADR-007:** Stdlib `argparse` CLI framework (awaiting PO approval).
- **ADR-008:** Subprocess process-tree invocation + disposable dir + pre/post snapshots (revised in Phase 2.1, pending live Gemini CLI smoke test).
- **ADR-010:** Distribution via GitHub Release wheel/sdist vs. PyPI (awaiting PO release-channel decision).

### Deferred (Post-v0.1)
- Multi-case suite contract files (`SPEC/CONTRACT_SCHEMA.md` §A).
- Rich/Typer CLI migration (`SPEC/ARCHITECTURE_DECISIONS.md` ADR-007).
- OS/container sandboxing, hosted dashboards, marketplace, accounts/billing, multi-host adapters, and LLM-as-judge (`SPEC/CONSISTENCY_REPORT.md`).

---

## 3. Technical Disagreements / Design Notes for Product Owner

No substantive disagreements with the Product Owner review findings; all eight corrections strengthen epistemic honesty and runtime safety without expanding v0.1 scope. One minor semantic choice is highlighted for explicit PO confirmation:
- **`applies_to: all_calls` on 0 invocations (`SPEC/CONTRACT_SCHEMA.md` §C & `SPEC/EVALUATOR_AND_CLI.md` §3):** When `<tool_name>` has 0 calls on a complete stream, `all_calls` evaluates to `skipped` (whereas `any_call` and `last_successful_call` evaluate to `failed`). *Reasoning:* `arguments` rules on optional tools ("if `run_tests` is called, it must use `suite: unit`") should not fail when the tool is legitimately skipped; authors who require at least one call already declare the tool in `tools.required` or `call_counts.min >= 1`.

---

## 4. Final Cross-Document Consistency Verification

| Check | Result | Notes |
|---|---|---|
| Every contract field has a defined meaning | **PASS** | `allow_failed`, `before`/`after`, `strict`, `allow_interleaved`, `applies_to`, and all `artifacts` / `budgets` / `activation` fields are defined in `CONTRACT_SCHEMA.md` and `EVALUATOR_AND_CLI.md`. |
| Every assertion has explicit pass/fail/inconclusive/skipped behavior | **PASS** | Verified in `EVALUATOR_AND_CLI.md` §3. |
| Every evidence state has defensible assignment conditions | **PASS** | Five-dimensional completeness and strict `absent` permissibility rules verified in `EVENT_MODEL.md` §5. |
| Every event used by the evaluator is defined | **PASS** | All 11 `NormalizedEvent` types and payload fields verified in `EVENT_MODEL.md` §4. |
| Correlation never fabricates identity | **PASS** | Equal counts are never treated as identity; uncorrelated OTel events preserved independently (`EVENT_MODEL.md` §6, ADR-004). |
| Workspace & privacy guarantees are consistent | **PASS** | Pre/post snapshots, symlink/permission rules, process-tree cleanup, unsanitized raw logs vs. redacted normalized outputs match across `ARCHITECTURE.md`, `EVENT_MODEL.md`, and ADR-008. |
| CLI exit codes remain consistent | **PASS** | `0` passed, `1` failed/inconclusive, `2` invalid contract/CLI args, `3` infrastructure/adapter/report error across `CONTRACT_SCHEMA.md`, `EVALUATOR_AND_CLI.md`, and `ARCHITECTURE.md`. |
| Excluded features remain excluded | **PASS** | No Docker, `icacls`, expression language, or post-v0.1 features added. |
| January 1, 2027 deadline preserved | **PASS** | 3-runtime-dependency design and 22 itemized deliverables remain unchanged. |
