# Arche v0.1 — Feature Completeness Matrix

**Release:** `v0.1.0` Public Developer Preview  
**Reference:** `SPEC/CONSISTENCY_REPORT.md` (22 Itemized v0.1 Deliverables)

| # | Deliverable | Module(s) | Status | Verification Coverage |
|---|---|---|---|---|
| 1 | Python CLI (`validate`, `run`, `report`, `--version`) | `src/arche/cli.py`, `src/arche/__main__.py` | **Complete** | Unit + integration + clean-venv CLI tests |
| 2 | Strict YAML 1.2 contract parser & Pydantic v2 validator | `src/arche/contracts/loader.py`, `src/arche/contracts/models.py` | **Complete** | Unit + integration rejection tests (exit `2`) |
| 3 | Disposable workspace test runner & SHA-256 provenance | `src/arche/runner.py`, `src/arche/trace/snapshot.py` | **Complete** | Integration tests (cleanup, timeout, symlink guard, digests) |
| 4 | Mocked stdio JSON-RPC 2.0 MCP fixture & `FixtureAdapter` | `src/arche/adapters/fixture.py`, `examples/deploy-python-service/mock_mcp.py` | **Complete** | Unit + end-to-end integration tests |
| 5 | `GeminiCliAdapter` (`gemini -p`, `GEMINI_TELEMETRY_LOG_PROMPTS=false`) | `src/arche/adapters/gemini_cli.py` | **Complete (Offline-Verified)** | 7 unit/mocked-subprocess tests pass; 1 live smoke skipped (CLI/creds absent) |
| 6 | `stream-json` JSONL event ingestion | `src/arche/trace/ingest.py` | **Complete** | Unit tests with complete, malformed, truncated, and secret-bearing fixtures |
| 7 | Multi-line OTel `--telemetry-outfile` ingestion (`raw_decode`) | `src/arche/trace/ingest.py` | **Complete** | Unit tests with multiline, nested-brace-truncated, and corrupt OTel logs |
| 8 | Normalized event model (`NormalizedTrace` v0.1, 11 event types) | `src/arche/trace/models.py`, `src/arche/trace/normalizer.py` | **Complete** | Unit tests covering all 11 event types & ordinal correlation |
| 9 | Multi-dimensional evidence completeness & 4-state epistemic model | `src/arche/trace/models.py`, `src/arche/trace/normalizer.py` | **Complete** | Unit + integration tests (`observed`, `absent`, `redacted`, `unknown`) |
| 10 | Best-effort secret-pattern redaction | `src/arche/redaction.py` | **Complete** | Unit + integration + challenger regression tests |
| 11 | Activation assertions (`required`, `prohibited`, `optional`) | `src/arche/evaluator/assertions.py` | **Complete** | Unit + integration failure-path tests |
| 12 | Tool selection & call-count assertions | `src/arche/evaluator/assertions.py` | **Complete** | Unit + integration tests (`required`, `prohibited`, `strict_allowlist`, `call_counts`) |
| 13 | Tool argument assertions & JSON Schema validation | `src/arche/evaluator/assertions.py` | **Complete** | Unit + integration tests (`partial`, `exact`, `applies_to`, `json_schema`) |
| 14 | Execution ordering assertions (`before`, `after`, `sequence`, `any_of`) | `src/arche/evaluator/assertions.py` | **Complete** | Unit + integration tests (`strict`, `allow_interleaved`, unreliable order) |
| 15 | Budget assertions (`max_tool_calls`, `max_total_tokens`, `max_duration_seconds`) | `src/arche/evaluator/assertions.py` | **Complete** | Unit + integration tests (observed pass/fail, missing -> `inconclusive`) |
| 16 | Direct workspace artifact validation | `src/arche/evaluator/artifacts.py` | **Complete** | Unit + integration tests (JSON/YAML/TOML/text, schema, traversal/symlink guards) |
| 17 | Terminal report renderer | `src/arche/reports/terminal.py` | **Complete** | Unit + integration tests |
| 18 | JSON report renderer (`report.json`) | `src/arche/reports/json_report.py`, `src/arche/reports/models.py` | **Complete** | Unit + integration tests |
| 19 | JUnit XML report renderer (`junit.xml`, `inconclusive` -> failure) | `src/arche/reports/junit.py` | **Complete** | Unit + integration + challenger regression tests |
| 20 | Deterministic exit codes (`0`, `1`, `2`, `3`) | `src/arche/cli.py`, `src/arche/errors.py` | **Complete** | Integration tests across all 4 exit codes |
| 21 | Example capability, contract & mocked MCP server | `examples/deploy-python-service/` | **Complete** | Clean-venv `validate` + `run` + 3/3 reproducibility tests |
| 22 | GitHub Actions workflow & v0.1 documentation | `.github/workflows/arche-example.yml`, `README.md`, `docs/` | **Complete** | Workflow YAML linted; README quickstart verified in clean venv |
