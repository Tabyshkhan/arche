# Arche Phase 2.2 — Final Specification Corrections Response

**Date:** December 5, 2026  
**Product:** Arche v0.1  
**Target Release:** January 1, 2027 (Public Developer Preview)  
**Scope Status:** Preserved (0 capabilities added; 22 v0.1 deliverables unchanged)

---

## 1. Corrections Made

### R1 — Field-Level Evidence Representation
- Added `field_evidence: map[string, EvidenceStatus]` (`observed | absent | redacted | unknown`) as a required field on `NormalizedEvent` (`SPEC/EVENT_MODEL.md` §3) and updated the serialized `NormalizedEvent` JSON example to show mixed event/field availability (`evidence_status: "observed"` alongside `field_evidence` per payload key).
- Defined assignment rules for `observed`, `absent`, `redacted`, and `unknown` per field, distinguished event existence (`evidence_status`) from field availability (`field_evidence`), and wired evaluator consumption (`arguments`, `skill_name`/`success`, `total_tokens`, `tool_type`/`mcp_server_name`/`decision`) in `SPEC/EVALUATOR_AND_CLI.md` §1 & §3.

### R2 — Tool Result and Activation Semantics
- Explicitly defined evaluator behavior for:
  - Observed activation with `success: true`, `success: false`, and `success: null` (`mode: required` → `inconclusive`; `mode: prohibited` → `failed`).
  - Tool invocation with verified `tool_result` (`success`), verified `tool_failure`, and missing/ambiguous result evidence (never treated as success or failure).
  - Partial `tool_invocation` coverage, partial `tool_result` coverage, and OTel-only fallback when `stream-json` is unavailable.
- Enforced the rule that a verified violation always yields `failed` even when other evidence is incomplete.
- Reconciled `SPEC/EVENT_MODEL.md` §5.1 (Source Authority) with §6 (Source Field Matrix) by designating `stream_json` as primary authority when present and `otel_telemetry` as secondary/fallback authority when `stream_json` is unavailable.

### R3 — Strict Allowlist Semantics
- Defined complete evaluator behavior for `strict_allowlist: true` in `SPEC/CONTRACT_SCHEMA.md` §C and `SPEC/EVALUATOR_AND_CLI.md` §3:
  1. Observed disallowed tool → `failed`
  2. Complete tool stream with no disallowed tool → `passed`
  3. Incomplete stream with no disallowed tool → `inconclusive`
  4. Observed violation alongside incomplete evidence → `failed`
- Added load-time validation rule rejecting contradictory overlap between `optional` and `prohibited` (`SPEC/CONTRACT_SCHEMA.md` §G).
- Updated `SPEC/CONSISTENCY_REPORT.md` Check #4 to explicitly include `strict_allowlist` and `optional` ∩ `prohibited` validation.

### R4 — Artifact Existence Semantics
- Adopted the v0.1 post-execution semantics for `must_exist` (`true` = must exist after execution; `false` = must not exist after execution) evaluated from the post-execution snapshot, while retaining pre/post snapshots for provenance (`created | modified | deleted | unchanged | absent | unknown`).
- Explicitly defined behavior for files absent before & after, created, unchanged, modified, deleted, unreadable files (`exists: true` with `PermissionError`), external/broken-external symlinks (`symlink_violation: true` → `failed`), and inaccessible parent directories (`inconclusive`).

### R5 — Deterministic Path Resolution
- Defined base directories: `contract_dir` for `capability.entrypoint`, `scenario.fixture_dir`, and `scenario.mcp_fixture.command` (when containing `/` or `\`); `workspace_root` for `expectations.artifacts[].path` and `mcp_fixture` `cwd`.
- Specified copy behavior into `<workspace_root>/.gemini/skills/<capability.name>/<entrypoint_basename>` and `<workspace_root>/`.
- Defined load-time rejection (`ContractError`, exit `2`) for absolute paths, Windows drive-letter/drive-relative paths (`C:foo`, `C:\foo`), UNC paths (`\\server\share`, `//server/share`), and `..` traversal, with `/` normalization internally.

### R6 — YAML Compatibility Claim
- Narrowed the claim from full "YAML 1.2 Core Schema" to a **documented YAML 1.2-compatible scalar subset** enforced by `StrictYamlLoader` (`true`/`True`/`TRUE` and `false`/`False`/`FALSE` booleans; `yes`/`no`/`on`/`off`/`y`/`n` remain strings; `null`/`Null`/`NULL`/`~`/empty scalar for null; decimal/float/`.inf`/`.nan`/`0x` hex/`0o` octal; sexagesimal `12:30` disabled; duplicate mapping keys rejected; strict UTF-8).

### Additional Consistency Corrections
1. **Uncorrelated OTel tool call absent from complete `stream-json`:** Preserved independently in `events` with `correlation_status: "uncorrelated"` and a diagnostic note in `provenance_meta.notes`; does not alter `stream-json`-authoritative counts or ordering.
2. **OTel missing/tied timestamps when `stream-json` is unavailable:** Added `provenance_meta.ordering_reliable: bool`; set to `false` when timestamps are missing or tied so ordering assertions evaluate to `inconclusive` rather than relying on file-offset ties.
3. **`fields` + `json_schema` interaction:** Evaluated conjunctively (`AND`) in both tool `arguments` and `artifacts[]`; both must pass.
4. **Mixed violation vs. `unknown`/`redacted` argument aggregation:** `all_calls` → `failed` on any verified violation, else `inconclusive` if any target call has `unknown`/`redacted` args; `any_call` → `passed` on any verified pass, else `inconclusive` if any target call has `unknown`/`redacted` args.
5. **Internal and broken-internal symlinks:** Valid internal symlinks are followed safely inside `workspace_root`; broken internal symlinks have `exists: false`, `symlink_violation: false`, fail `must_exist: true`, and fail `must_exist: false` if the dangling link entry exists on disk.
6. **Best-effort secret-pattern redaction:** Explicitly stated in `EVENT_MODEL.md` §8 and `ARCHITECTURE.md` §7 that regex redaction on normalized outputs is best-effort and cannot guarantee zero secrets.
7. **Package-tree comment:** Updated `src/arche/contracts/loader.py` comment in `SPEC/ARCHITECTURE.md` §5 from `# yaml.safe_load + validation` to `# StrictYamlLoader + Pydantic validation`.

---

## 2. Exact Files & Sections Modified

| File | Sections Modified |
|---|---|
| `SPEC/EVENT_MODEL.md` | Header, §3 (`NormalizedEvent` + `field_evidence` + JSON example), §4 (`artifact_event`), §5 (`5.1`, `5.4`), §6 (`4`, `5`), §7 (`5`), §8 (`4`) |
| `SPEC/EVALUATOR_AND_CLI.md` | Header, §1 (`6`), §3 (Assertion Semantics table: all 13 rows incl. `Strict Allowlist`) |
| `SPEC/CONTRACT_SCHEMA.md` | Header, §A (`capability`, `scenario`), §C (`strict_allowlist`, `json_schema` + `fields`, `applies_to`), §F (`artifacts`, missing/unreadable/symlink rules), §G (`StrictYamlLoader`, path policy, validation rules, parser tests) |
| `SPEC/ARCHITECTURE_DECISIONS.md` | Header, ADR-002 |
| `SPEC/ARCHITECTURE.md` | Header, §4 (`Contract Loader & Validator`), §5 (`loader.py` comment), §7 (`4`, `7`) |
| `SPEC/CONSISTENCY_REPORT.md` | Header, Cross-Document Validation Checklist (Checks #3 and #4) |
| `SPEC/PHASE2_2_FINAL_REVIEW_RESPONSE.md` | Created (this document) |

*(Note: `SPEC/PHASE2_1_REVIEW_RESPONSE.md` was inspected and left untouched as the historical Phase 2.1 record.)*

---

## 3. Remaining Unresolved Assumptions

1. **Live Gemini CLI behavior (`ADR-004`, `ADR-008`):** Exact `trustedFolders` + `activate_skill` approval behavior and multi-turn OTel export ordering/retries remain `Provisional` until live Gemini CLI smoke tests are authorized.
2. **Distribution channel (`ADR-010`):** GitHub Release wheel/sdist vs. PyPI publish remains `Provisional` awaiting Product Owner release-channel decision.

---

## 4. Design Decisions Requiring Product Owner Confirmation

1. **ADR-001, ADR-002, ADR-006, ADR-007, ADR-010** sign-off to begin Dec 8 implementation.
2. **`applies_to: all_calls` on 0 invocations:** Evaluates to `skipped` on a complete stream (use `tools.required` or `call_counts.min >= 1` to fail on 0 calls).
3. **`must_exist: true` on unreadable file with `format: any` and no content checks:** Evaluates to `passed` (existence confirmed on disk) while `sha256` remains `unknown` (`inconclusive` if `format != any` or content/schema checks are present).

---

## 5. Cross-Document Consistency Results

| Check | Result |
|---|---|
| Every contract field has a validation rule and evaluation meaning | **PASS** |
| Every assertion has explicit pass/fail/inconclusive/skipped semantics | **PASS** |
| Every evidence state has defensible assignment conditions | **PASS** |
| Event-level (`evidence_status`) and field-level (`field_evidence`) representations agree | **PASS** |
| Source-authority rules (§5.1) agree with source field matrix (§6), normalizer, and evaluator | **PASS** |
| Artifact existence (`must_exist` post-snapshot) and provenance (pre/post diff) agree across all docs | **PASS** |
| Path resolution rules agree across contract loader, runner, and workspace snapshot | **PASS** |
| CLI exit codes (`0`, `1`, `2`, `3`) remain consistent | **PASS** |
| No excluded feature entered v0.1 | **PASS** |
| All 22 deliverables remain unchanged | **PASS** |
| January 1, 2027 target remains unchanged | **PASS** |

---

## 6. Items Ready for Implementation (December 8)

1. `src/arche/contracts/` — `StrictYamlLoader` + Pydantic v2 `Contract` schema + deterministic path/contradiction validators + unit tests.
2. `src/arche/trace/` — `stream-json` & `JSONDecoder.raw_decode` OTel ingestion, `NormalizedTrace`/`NormalizedEvent` with `field_evidence`, independent OTel preservation, pre/post `snapshot.py` + symlink/permission guards, best-effort redaction.
3. `src/arche/evaluator/` — Pure deterministic assertion evaluators (`activation`, `tools`, `strict_allowlist`, `call_counts`, `arguments`, `ordering`, `budgets`, `artifacts`).
4. `src/arche/adapters/base.py` & `fixture.py` — `HostAdapter` protocol, `FixtureAdapter` + mocked stdio JSON-RPC 2.0 MCP server + process-tree timeout cleanup.
5. `src/arche/runner.py`, `reports/`, `cli.py`, `examples/deploy-python-service/`, and `.github/workflows/arche-example.yml`.

*(Note: `GeminiCliAdapter` implementation can proceed against the `HostAdapter` contract using recorded fixtures, with live smoke verification gated on Product Owner approval of Gemini CLI install + auth.)*

---

## 7. Non-Modification Declaration

No application code, tests, packages, software installations, Gemini CLI installations/authentications, or Git operations (commits, pushes, or remote changes) were performed during Phase 2.2.
