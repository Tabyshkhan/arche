# Arche v0.1 — Specification Consistency Report

**Date:** December 5, 2026 (Revised in Phase 2.2)  
**Reviewed Documents:** `SPEC/CONTRACT_SCHEMA.md`, `SPEC/EVENT_MODEL.md`, `SPEC/EVALUATOR_AND_CLI.md`, `SPEC/ARCHITECTURE.md`, `SPEC/ARCHITECTURE_DECISIONS.md`

---

## Itemized v0.1 Deliverables (22 Items)

> **Scope Note:** This list is a **counting clarification only** for the 22 v0.1 deliverables referenced in the checklist below. It introduces **zero** new capabilities and preserves the fixed January 1, 2027 public developer-preview scope.

1. Python CLI (`arche validate`, `arche run`, `arche report`)
2. Strict YAML 1.2-compatible contract parser & Pydantic validator (`extra="forbid"`, duplicate-key rejection, UTF-8 enforcement)
3. Disposable workspace test runner (pre/post snapshots, timeouts, process-tree cleanup, SHA-256 digests)
4. Mocked stdio JSON-RPC 2.0 MCP fixture & `FixtureAdapter`
5. `GeminiCliAdapter` (headless `gemini -p` invocation + `GEMINI_TELEMETRY_LOG_PROMPTS=false`)
6. `stream-json` JSONL event ingestion
7. Multi-line OTel `--telemetry-outfile` ingestion (`JSONDecoder.raw_decode`)
8. Normalized event model (`NormalizedTrace` & 11 canonical `NormalizedEvent` types)
9. Multi-dimensional evidence completeness & 4-state epistemic model (`observed`, `absent`, `redacted`, `unknown`)
10. Best-effort secret-pattern redaction on normalized traces & reports
11. Activation assertions (`required`, `prohibited`, `optional`)
12. Tool selection & call-count assertions (`required`, `prohibited`, `optional`, `strict_allowlist`, `call_counts` with `allow_failed`)
13. Tool argument assertions (`fields` operators, `match_mode`, `applies_to`, `json_schema`)
14. Execution ordering assertions (`before`, `after`, `sequence`, `any_of`, `strict`, `allow_interleaved`)
15. Budget assertions (`max_tool_calls`, `max_total_tokens`, `max_duration_seconds`)
16. Artifact assertions (pre/post provenance, external-symlink & permission guards, `json`/`yaml`/`toml`/`text` parsing, `required_fields`, `optional_fields`, `json_schema`, `contains`)
17. Terminal report renderer
18. JSON report renderer (`report.json`)
19. JUnit XML report renderer (`junit.xml`, mapping `inconclusive` to `<failure type="Inconclusive">`)
20. Deterministic process exit codes (`0`, `1`, `2`, `3`)
21. Example capability, contract, and mocked MCP server (`examples/deploy-python-service/`)
22. GitHub Actions CI workflow example (`.github/workflows/arche-example.yml`) & v0.1 documentation

---

## Cross-Document Validation Checklist (Section 10)

| # | Check | Status | Verification Notes |
|---|---|---|---|
| 1 | **Every v0.1 capability has a corresponding design** | **PASS** | All 22 itemized v0.1 deliverables above are mapped in `SPEC/ARCHITECTURE.md` and `EXECUTION/MASTER_PLAN.md`. |
| 2 | **No excluded feature entered implementation scope** | **PASS** | Marketplace, hosted dashboard, accounts, billing, enterprise admin, cloud execution, multi-host adapters, proprietary model, LLM-as-judge, static security scanning, Docker requirement, and Windows `icacls` sandbox remain explicitly excluded across all `SPEC/` documents. |
| 3 | **All event fields used by assertions exist in the event model** | **PASS** | Activation checks use `capability_activation` (`skill_name`, `success`) + `field_evidence`; tool/arg/ordering checks use `tool_invocation` (`tool_name`, `arguments`, `sequence_index`, `field_evidence`, `ordering_reliable`) and `tool_result`/`tool_failure` (`status`); budgets use `token_usage` (`total_tokens`, `field_evidence`) and `execution_timing` (`duration_ms`); artifacts use `artifact_event` (`operation`, `exists`, `sha256`, `symlink_violation`) + pre/post disk inspection. All are defined in `SPEC/EVENT_MODEL.md` §3–5. |
| 4 | **All contract fields have defined evaluation semantics** | **PASS** | Every field under `expectations` (`activation` incl. `success: null`, `tools.required/prohibited/optional/strict_allowlist/call_counts` incl. `allow_failed`, `arguments` incl. `applies_to` zero-call & mixed-evidence rules and `fields` + `json_schema` conjunction, `ordering` incl. `before`/`after`/`strict`/`sequence`/`any_of` and OTel missing/tied timestamp handling, `budgets`, `artifacts` incl. post-execution `must_exist` and symlink/permission rules) has explicit validation and pass/fail/inconclusive/skipped rules in `SPEC/CONTRACT_SCHEMA.md` and `SPEC/EVALUATOR_AND_CLI.md` §3. |
| 5 | **All evaluation states have defined report representations** | **PASS** | `passed`, `failed`, `inconclusive`, `error`, and `skipped` are represented in `EvaluationReport`, Terminal output, `report.json`, and JUnit XML (`inconclusive` mapped to `<failure type="Inconclusive">` so CI never treats it as green). |
| 6 | **CLI interface matches the architecture** | **PASS** | `arche validate`, `arche run`, and `arche report` in `SPEC/EVALUATOR_AND_CLI.md` §4 match `src/arche/cli.py` and component responsibilities in `SPEC/ARCHITECTURE.md` §4–5, with consistent exit codes `0`, `1`, `2`, `3`. |
| 7 | **Gemini integration claims match existing research** | **PASS** | `stream-json` events, `--telemetry-outfile` multi-line JSON (`JSONDecoder.raw_decode`), `activate_skill` trust/approval caveats, >10k char truncation, `GEMINI_TELEMETRY_LOG_PROMPTS=false`, and absence of `tool_id` in OTel all match `RESEARCH/HOST_INTEGRATION_ANALYSIS.md` and `RESEARCH/GEMINI_INTEGRATION_PROOF.md` without fabricated fields. |
| 8 | **Unresolved assumptions are explicitly recorded** | **PASS** | Live Gemini CLI variance, `trustedFolders` + `activate_skill` live approval behavior, OTel correlation under multi-turn/retry runs (kept `Provisional`, no identity fabricated from counts), and PyPI vs. GitHub Release distribution are explicitly marked `Provisional` in `SPEC/ARCHITECTURE_DECISIONS.md` and `SPEC/EVENT_MODEL.md`. |
| 9 | **Specifications fit the January 1, 2027 deadline** | **PASS (with noted dependency)** | 3-runtime-dependency design (`pyyaml`, `pydantic`, `jsonschema`), stdlib `argparse`/`xml`/`tomllib`, and `FixtureAdapter` baseline fit the Dec 8–23 engineering window. Timeline remains sensitive to contributor hours/holiday compression (`RISK_REGISTER.md` `R-07`) and owner sign-off. |
