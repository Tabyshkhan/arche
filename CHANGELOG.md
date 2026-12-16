# Changelog

All notable changes to Arche will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - Public Developer Preview

### Added
- **Strict YAML Contracts (`arche.contracts`)**:
  - `StrictYamlLoader` enforcing strict UTF-8 decoding, YAML 1.2 boolean subset (`true`/`false` only), no sexagesimal coercion, and duplicate-key rejection with line/column locations.
  - Frozen Pydantic v2 `Contract` schema (`extra="forbid"`) with `5 MiB` contract size cap, NUL-byte path guards, `CapabilityConfig.name` segment validation (`^[A-Za-z0-9][A-Za-z0-9._-]*$`), relative POSIX path normalization, regex/Draft 2020-12 JSON Schema validation, and cross-field contradiction checks.
- **Disposable Workspace Runner & CLI (`arche.runner`, `arche.cli`)**:
  - CLI commands `arche validate [--json]`, `arche run`, `arche report`, and `arche --version` with deterministic exit codes (`0`, `1`, `2`, `3`).
  - Disposable `arche_run_*` workspace staging with pre/post `WorkspaceSnapshot` capture, SHA-256 provenance digests, symlink containment checks, and `finally:` cleanup (`--keep-workspace` optional).
- **Host Adapters (`arche.adapters`)**:
  - `HostAdapter` protocol with `FixtureAdapter` (canned plans, recorded-stream override, and live stdio JSON-RPC 2.0 MCP execution with bounded stderr draining).
  - Experimental, mock-verified `GeminiCliAdapter` featuring isolated `GEMINI_CLI_HOME`, `trustedFolders.json`, `arche-scope.toml` policy generation, `GEMINI_TELEMETRY_LOG_PROMPTS=false`, Windows `.exe`/`.cmd`/`.bat` shim resolution, and process-tree cleanup.
- **Trace Normalization & 4-State Epistemic Evidence (`arche.trace`)**:
  - Canonical 11-event `NormalizedTrace` (`schema_version="0.1"`) covering `session_start`, `session_end`, `model_response`, `capability_activation`, `tool_invocation`, `tool_result`, `tool_failure`, `artifact_event`, `token_usage`, `execution_timing`, and `approval_event`.
  - Line-by-line `stream-json` JSONL parser, multi-line OTel `json.JSONDecoder().raw_decode()` parser with `\n{` boundary recovery, and ADR-004 cross-source correlation.
  - 4-state epistemic evidence model (`observed`, `absent`, `redacted`, `unknown`) and 5-dimensional `EvidenceCoverage` preventing missing or partial telemetry from silently passing.
- **Deterministic Evaluator, Artifact Checks & Reporters (`arche.evaluator`, `arche.reports`)**:
  - 5-state evaluator (`passed`, `failed`, `inconclusive`, `error`, `skipped`) across activation, tool selection/allowlist/call counts, argument rules/JSON Schema, ordering (`before`, `after`, `sequence`, `any_of`), budgets, and post-execution workspace disk artifacts (`json`, `yaml`, `toml`, `text`, `any`).
  - Terminal, JSON (`EvaluationReport` v0.1), and JUnit XML report renderers.
- **Best-Effort Redaction & Output Sanitization (`arche.redaction`, `arche.reports`, `arche.cli`)**:
  - Idempotent regex and sensitive-key redaction covering provider/service tokens (`AIza...`, `sk-...`, `sk-ant-...`, `ghp_/gho_/ghu_/ghs_/ghr_/github_pat_...`, `ya29.`, `npm_`, `AKIA...`, `xox...`, `Bearer ...`), PEM private key blocks/headers, URL userinfo credentials, inline `KEY=secret`/`KEY: secret` assignments, and expanded `SENSITIVE_KEY_NAMES`.
  - Redact-before-slice enforcement for runner error excerpts and artifact snippets, plus ANSI/C0 control-character stripping in terminal, CLI, and JUnit outputs.
- **Example, Packaging & CI**:
  - Self-contained [`examples/deploy-python-service/`](examples/deploy-python-service/contract.yaml) verification target with `SKILL.md`, `contract.yaml`, `mock_mcp.py`, and Python service fixture files.
  - GitHub Actions verification workflow ([`.github/workflows/arche-example.yml`](.github/workflows/arche-example.yml)) and MIT `LICENSE`.

### Known Limitations (v0.1.0)
- `GeminiCliAdapter` is **experimental / mock-verified** in v0.1.0; live end-to-end runs require `@google/gemini-cli` and `GEMINI_API_KEY` on `PATH` / environment.
- Disposable `arche_run_*` workspaces provide **filesystem staging isolation only** (not OS, process, privilege, or network sandboxing). Do not run untrusted contracts, skills, or MCP servers directly on a host outside a container, VM, or ephemeral CI runner.
- Secret redaction is best-effort regex and sensitive-key matching; `<output-dir>/raw/` logs remain unsanitized and must stay gitignored and excluded from CI artifact uploads.
- Out-of-scope for v0.1: skill marketplace, hosted dashboard, user accounts, cloud execution, LLM-as-judge grading, `--approval-mode yolo`, and Windows-specific `icacls` ACL sandboxing.
