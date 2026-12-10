# Arche v0.1 — Architecture Decisions (ADRs)

**Status:** Revised (Phase 2.2 — Final Product Owner review corrections applied)  
**Decision Status Legend:** `Approved` | `Revised` | `Provisional` | `Deferred`

---

## ADR-001: Python Project Structure (`src/` layout + `uv`)
- **Problem:** How to structure the Python 3.13 package for clean imports, testing, and packaging on Windows.
- **Options:** (A) Flat root package (`arche/`), (B) `src/arche/` layout with `pyproject.toml` + `uv`.
- **Recommendation:** **Option B (`src/arche/` + `pyproject.toml` + `uv`)**.
- **Reasoning:** Prevents accidental imports from the repo root during `pytest`, aligns with `ROADMAP.md` Phase 4, and `uv 0.13.12` is verified working on this machine (unlike `pip.exe` which is blocked by App Control).
- **Trade-offs:** Requires editable install (`uv pip install -e .` or `python -m pip install -e .`) for local dev.
- **Risks:** Contributors unfamiliar with `uv` may try `pip.exe`. *Mitigation:* Document `uv` and `python -m pip`.
- **Reversibility:** High (moving directories before v0.1 release is trivial).
- **Status:** **Provisional** (awaiting Product Owner approval).

## ADR-002: Strict YAML Parsing & Validation (`PyYAML` `StrictYamlLoader` + `Pydantic v2` + `jsonschema`)
- **Problem:** How to parse YAML contracts with predictable YAML 1.2-compatible scalar semantics, reject duplicate mapping keys and invalid UTF-8, and validate both contract structure and user-supplied JSON Schemas.
- **Options:** (A) Default `yaml.safe_load` + custom dict validation, (B) Custom `PyYAML` `SafeLoader` subclass (`StrictYamlLoader`: documented YAML 1.2-compatible boolean/sexagesimal/null scalar subset + duplicate-key rejection + strict UTF-8) + `Pydantic v2` + `jsonschema`, (C) `ruamel.yaml` + `jsonschema` only.
- **Recommendation:** **Option B (`StrictYamlLoader` + `Pydantic v2` + `jsonschema`)**.
- **Reasoning:** Default `PyYAML` `SafeLoader` uses YAML 1.1 (`yes`/`no`/`on`/`off` coerced to `bool`, sexagesimal `12:30` coerced) and silently overwrites duplicate keys. `StrictYamlLoader` narrows scalar resolution to a documented YAML 1.2-compatible subset (`true`/`false` booleans, no sexagesimal coercion) and rejects duplicate keys with zero new dependencies, rather than claiming full YAML 1.2 Core Schema compliance. `Pydantic v2` gives strict `extra="forbid"`, typed models, and clear dot/bracket field paths; `jsonschema` handles optional user-defined `json_schema` blocks without re-implementing JSON Schema Draft 2020-12.
- **Trade-offs:** 3 runtime dependencies; schema-level validation errors report field paths rather than YAML line numbers (syntax/duplicate-key errors report line/column).
- **Risks:** Low (custom loader is ~20 lines and covered by dedicated parser unit tests).
- **Reversibility:** Medium (isolated in `arche/contracts/loader.py`).
- **Status:** **Revised** (Phase 2.2 — awaiting Product Owner sign-off).

## ADR-003: Event Representation (Flat Ordered `NormalizedTrace` with Epistemic Tags)
- **Problem:** How to represent heterogeneous host events (`stream-json`, OTel, disk) without losing incomplete-telemetry honesty.
- **Options:** (A) Raw OTel span tree, (B) Flat ordered `NormalizedEvent` list inside `NormalizedTrace` with `observed | absent | redacted | unknown`.
- **Recommendation:** **Option B (Flat ordered list with explicit `evidence_status`)**.
- **Reasoning:** Assertion evaluators (ordering, required/prohibited tools, budgets) operate naturally on an ordered sequence; explicit `evidence_status` prevents missing keys from being treated as `absent` or `0`.
- **Trade-offs:** Nested OTel span hierarchies are flattened via `parent_id` / `turn_id`.
- **Risks:** Multi-turn nesting in future versions may need richer turn grouping.
- **Reversibility:** Medium (`schema_version: "0.1"` versions the format).
- **Status:** **Approved** (Final for v0.1 design; grounded in `DECISIONS/0001-product-direction.md` and `PHASE1B_DECISION.md`).

## ADR-004: Event Correlation (`stream-json` `tool_id` + Independent OTel Preservation)
- **Problem:** `stream-json` has `tool_id` for call/result pairing, whereas OTel `gemini_cli.tool_call` has `decision`, `tool_type`, `mcp_server_name`, and `prompt_id` but no `tool_id`.
- **Options:** (A) Heuristic fuzzy matching or treating equal ordinal counts per `(session_id, function_name)` as confirmed identity, (B) Direct ID matching where available (`tool_id` within `stream-json`), preserving uncorrelated OTel events independently without treating matching counts as proof of identity.
- **Recommendation:** **Option B (Direct ID preference + independent OTel preservation; never fabricate identity from counts)**.
- **Reasoning:** Equal event counts do not prove identity across retries, repeated calls, or reordered async OTel exports. Arche must never attach uncertain OTel attributes (`decision`, `tool_type`, `mcp_server_name`, `prompt_id`) to a `stream-json` `tool_invocation` as confirmed (`direct`) facts. Uncorrelated OTel events remain independently preserved in the trace (never double-counted by evaluators when `stream-json` is present), with explicit `confidence` (`direct | provisional_ordinal | uncorrelated`).
- **Trade-offs:** Without a shared `tool_call_id` in OTel, OTel-only enrichment fields on `stream-json` `tool_invocation` events remain `unknown`.
- **Risks:** Low (core tool/arg/order assertions use `stream-json`; OTel enrichment stays honest).
- **Reversibility:** High (isolated in `trace/normalizer.py`).
- **Status:** **Provisional** (Revised in Phase 2.1; pending live multi-turn Gemini CLI verification).

## ADR-005: Assertion Evaluation Model (Deterministic Pure Functions + `inconclusive` State)
- **Problem:** How to evaluate contracts deterministically while handling missing telemetry.
- **Options:** (A) Pass/Fail binary evaluator, (B) 5-state evaluator (`passed`, `failed`, `inconclusive`, `error`, `skipped`) with pure functions over `(Contract, NormalizedTrace, workspace)`.
- **Recommendation:** **Option B (5-state deterministic evaluator)**.
- **Reasoning:** Binary pass/fail forces missing telemetry to either falsely pass or falsely fail; `inconclusive` (exiting `1` in CI) preserves honesty.
- **Trade-offs:** Users with broken telemetry see `inconclusive` failures until telemetry is fixed.
- **Risks:** None; aligns directly with `PRODUCT_BRIEF.md`.
- **Reversibility:** High.
- **Status:** **Approved** (Final for v0.1).

## ADR-006: Report Generation (Shared `EvaluationReport` Model → Terminal / JSON / JUnit XML)
- **Problem:** How to ensure Terminal, JSON, and JUnit XML reports never disagree on test outcomes.
- **Options:** (A) Independent formatters reading raw results, (B) Single Pydantic `EvaluationReport` model rendered by 3 thin formatters using stdlib `xml.etree.ElementTree` for JUnit.
- **Recommendation:** **Option B (Single `EvaluationReport` model + thin renderers)**.
- **Reasoning:** Guarantees identical counts and statuses across all 3 formats with zero extra XML dependencies.
- **Trade-offs:** JUnit XML has no native `inconclusive` tag, so `inconclusive` maps to `<failure type="Inconclusive">` to prevent false-green CI builds.
- **Risks:** Low.
- **Reversibility:** High.
- **Status:** **Provisional** (awaiting Product Owner approval).

## ADR-007: CLI Framework (`argparse` vs. `Typer`/`Click`)
- **Problem:** Choosing a CLI framework for 3 commands (`validate`, `run`, `report`) within a 27-day deadline.
- **Options:** (A) `Typer` + `Rich`, (B) Stdlib `argparse` + clean ASCII/ANSI terminal formatter.
- **Recommendation:** **Option B (`argparse`)**.
- **Reasoning:** Zero extra dependencies, zero version/completion boilerplate, 100% deterministic exit-code control, and trivial to wrap or migrate to Typer in v0.2 if CLI surface grows.
- **Trade-offs:** Slightly less colorful terminal output than Rich out of the box.
- **Risks:** Low.
- **Reversibility:** High (isolated in `cli.py`).
- **Status:** **Provisional** (revises `ROADMAP.md` Phase 3's tentative Typer+Rich suggestion for v0.1 speed/simplicity; awaiting Product Owner approval).

## ADR-008: Execution & Workspace Boundaries (`subprocess` Process-Tree + Disposable Dir + Pre/Post Snapshots)
- **Problem:** How to invoke Gemini CLI and `mcp_fixture` commands headlessly on Windows/Linux without Docker (`docker: NOT FOUND`) or `icacls` side effects, while guaranteeing cleanup and honest boundary semantics.
- **Options:** (A) Require Docker, (B) Use Windows native `icacls` sandbox, (C) Run in a disposable `tempfile.mkdtemp` workspace with pre/post snapshots, process-tree termination on timeout, `finally:` cleanup, explicit folder trust, and `GEMINI_TELEMETRY_LOG_PROMPTS=false` (no `--yolo`).
- **Recommendation:** **Option C (Disposable temp dir + process-tree termination + pre/post snapshots; no Docker/`icacls`)**.
- **Reasoning:** Docker is absent on the 7.42 GB RAM workstation; `icacls` persists Low integrity on Windows files. Option C works on both Windows and Linux CI, prevents orphaned child processes on timeout, and establishes deterministic artifact provenance.
- **Trade-offs:** Disposable temp dirs provide filesystem isolation between runs, **not** OS/network security sandboxing. `scenario.mcp_fixture` commands and untrusted capabilities execute with the host user's privileges.
- **Risks:** Live `trustedFolders` / `activate_skill` approval behavior is **unverified** live until owner approves Gemini CLI install + auth.
- **Reversibility:** High (isolated in `adapters/gemini_cli.py` and `runner.py`).
- **Status:** **Provisional** (Revised in Phase 2.1; pending live Gemini CLI smoke test).

## ADR-009: Fixture & Integration Test Strategy (Mocked JSON-RPC 2.0 MCP + Recorded Streams)
- **Problem:** How to develop and CI-test Arche reliably without burning API quotas or blocking on live Gemini CLI installation.
- **Options:** (A) Live LLM tests only, (B) Deterministic `FixtureAdapter` (mocked stdio MCP + recorded `stream-json` & multi-line OTel fixtures) for all automated tests/CI, plus optional live smoke tests.
- **Recommendation:** **Option B (Deterministic fixture baseline + bounded live trials)**.
- **Reasoning:** Guarantees fast, zero-cost, 100% repeatable CI on untrusted PRs and unblocks Dec 8–23 engineering regardless of Gemini CLI install status.
- **Trade-offs:** Does not measure live LLM non-determinism on every commit.
- **Risks:** Recorded fixtures could drift from future Gemini CLI versions. *Mitigation:* Pin/document tested Gemini CLI version and run periodic live smoke checks.
- **Reversibility:** High.
- **Status:** **Approved** (Final for v0.1).

## ADR-010: Package Distribution Approach (Editable/Wheel Local Install + GitHub Release)
- **Problem:** How to distribute Arche v0.1 on January 1, 2027.
- **Options:** (A) GitHub repository + `pip install git+...` / wheel artifact in GitHub Release, (B) Public PyPI publish (`arche` name availability unchecked).
- **Recommendation:** **Option A (GitHub Release wheel/sdist + `uv`/`python -m pip install`) as baseline; PyPI optional only if package name is available and Product Owner approves**.
- **Reasoning:** Avoids PyPI account/name-squatting blockers on the 27-day critical path while remaining cleanly installable in one command.
- **Trade-offs:** Slightly longer install command than `pip install arche` if PyPI is skipped.
- **Risks:** `pip.exe` blocked on some Windows policies; docs must show `uv` and `python -m pip`.
- **Reversibility:** High.
- **Status:** **Provisional** (awaiting Product Owner release-channel decision).
