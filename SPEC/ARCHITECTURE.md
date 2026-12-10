# Arche v0.1 — System Architecture Specification

**Status:** Revised (Phase 2.2 Specification — Final Product Owner review corrections applied)  
**Target Environment:** Python 3.13+, Windows / Linux CI, lightweight local execution (no Docker or local LLM required)

---

## 1. Architectural Principles (**Proposed**)

- **Simplicity & Low Dependency Count:** 3 runtime dependencies (`pyyaml`, `pydantic`, `jsonschema`); stdlib `argparse`, `subprocess`, `json`, `tomllib`, `xml.etree.ElementTree`, `hashlib`, `tempfile`.
- **Explicit Boundaries:** Strict separation between contract loading, host execution, trace normalization, deterministic evaluation, and report rendering.
- **No Premature Abstractions:** Single `HostAdapter` protocol with two concrete implementations (`FixtureAdapter` and `GeminiCliAdapter`). No dynamic plugin loader, database, or cloud service.
- **Honest Epistemics & Provenance:** Raw traces preserved; missing telemetry never inferred as pass or `0`.

---

## 2. Component Architecture Diagram (**Proposed**)

```mermaid
flowchart TD
    CLI["CLI (arche validate / run / report)"] --> Loader["Contract Loader & Validator (PyYAML + Pydantic)"]
    CLI --> Runner["Test Runner (Workspace + Timeout + Provenance)"]
    CLI --> Reporters["Report Generators (Terminal / JSON / JUnit XML)"]

    Runner --> Adapter["HostAdapter Protocol"]
    Adapter --> Fixture["FixtureAdapter (Mocked MCP + Recorded Streams)"]
    Adapter --> Gemini["GeminiCliAdapter (gemini -p stream-json + OTel)"]

    Runner --> Ingestion["Event Ingestion (stream-json + raw_decode OTel)"]
    Ingestion --> Normalizer["Event Normalizer & Privacy Redactor"]
    Normalizer --> Trace["NormalizedTrace + Evidence Model"]

    Runner --> ArtifactVal["Artifact Validator (Disk + JSON/YAML/TOML/Schema)"]
    Trace --> Evaluator["Deterministic Assertion Evaluator"]
    ArtifactVal --> ReportModel["EvaluationReport Model"]
    Evaluator --> ReportModel
    ReportModel --> Reporters
```

---

## 3. Execution Sequence Diagram (**Proposed**)

```mermaid
sequenceDiagram
    participant User as Developer / CI
    participant CLI as Arche CLI
    participant Loader as Contract Loader
    participant Runner as Test Runner
    participant Adapter as HostAdapter
    participant Norm as Ingestion & Normalizer
    participant Eval as Evaluator & ArtifactVal
    participant Rep as Report Generators

    User->>CLI: arche run contract.yaml
    CLI->>Loader: load_and_validate(contract.yaml)
    alt Invalid Contract
        Loader-->>CLI: ContractValidationError
        CLI-->>User: Exit 2
    end
    CLI->>Runner: execute(contract)
    Runner->>Runner: Create temp workspace, digests & pre-snapshot
    Runner->>Adapter: run(workspace, prompt, timeout)
    Adapter-->>Runner: RawRunOutput (exit_code, stream_json, otel_log, duration)
    Runner->>Runner: Capture post-snapshot & preserve raw logs
    Runner->>Norm: normalize(RawRunOutput, pre_snap, post_snap)
    Norm-->>Runner: NormalizedTrace
    Runner->>Eval: evaluate(contract, NormalizedTrace, workspace)
    Eval-->>Runner: EvaluationReport
    Runner->>Runner: Cleanup temp workspace (unless --keep-workspace)
    Runner-->>CLI: EvaluationReport
    CLI->>Rep: render(EvaluationReport, formats)
    CLI-->>User: Exit 0 / 1 / 3
```

---

## 4. Logical Components Specification (**Proposed**)

| Component | Responsibility | Inputs | Outputs | Dependencies | Error Boundary |
|---|---|---|---|---|---|
| **CLI** | Parse args, dispatch `validate`/`run`/`report`, map status to exit code | `sys.argv` | Stdout/stderr, exit code (`0,1,2,3`) | Loader, Runner, Reporters | Catches domain exceptions; never leaks raw tracebacks for expected errors |
| **Contract Loader & Validator** | Strict UTF-8 read, `StrictYamlLoader` (documented YAML 1.2-compatible scalar subset + duplicate-key rejection), Pydantic validation (`extra="forbid"`), deterministic path/regex/contradiction checks | YAML file path | `Contract` model + `contract_digest` | `pyyaml`, `pydantic` | Raises `ContractError` → exit `2` |
| **Test Runner** | Manage disposable temp dir, fixture copy, pre/post snapshots, process-tree timeouts, `finally:` cleanup | `Contract`, `HostAdapter` | `EvaluationReport` + raw logs | Adapter, Normalizer, Evaluator, ArtifactVal | Guarantees `finally:` temp cleanup; raises `RunnerError` → exit `3` |
| **HostAdapter Interface** | Python `Protocol` (`run(workspace, contract, timeout) -> RawRunOutput`) | Workspace path, prompt, timeout | `RawRunOutput` | None (pure interface) | Returns structured `AdapterError` on missing binary/timeout |
| **FixtureAdapter & MCP Fixture** | Deterministic local execution using mocked stdio JSON-RPC 2.0 MCP server (`mcp_fixture`) + recorded `stream-json`/OTel streams | Workspace, `scenario.mcp_fixture` | `RawRunOutput` (deterministic) | Python stdlib (`subprocess`, `json`) | Terminates process tree on timeout; fails with `AdapterError` if fixture script missing |
| **GeminiCliAdapter** | Invoke `gemini -p ... --output-format stream-json --telemetry-outfile ...` with `GEMINI_TELEMETRY_LOG_PROMPTS=false` | Workspace, prompt, timeout | `RawRunOutput` (raw stdout, OTel log) | `subprocess`, `shutil.which` | Checks `gemini` binary first; terminates process tree on timeout; returns `AdapterError` (exit `3`) if missing |
| **Event Ingestion** | Parse `stream-json` lines and multi-line OTel objects (`JSONDecoder.raw_decode`) | Raw stdout & OTel log paths | Raw parsed event lists + parse warnings | Python stdlib `json` | Corrupt records degrade capture/parse `evidence_coverage` without crashing |
| **Event Normalizer & Evidence Model** | Map raw events to `NormalizedEvent`s, preserve uncorrelated OTel events independently, redact secrets on normalized outputs, tag `observed\|absent\|redacted\|unknown` | Raw parsed events, pre/post snapshots | `NormalizedTrace` | `re`, `hashlib` | Never fabricates identity from counts; ambiguous/partial evidence stays `unknown` |
| **Evaluator** | Evaluate activation, tools, args, ordering, budgets against `NormalizedTrace` | `Contract`, `NormalizedTrace` | `list[AssertionResult]` | `re`, `jsonschema` | Incomplete evidence yields `inconclusive` |
| **Artifact Validator** | Compare pre/post snapshots (`created\|modified\|deleted\|unchanged\|unknown`), enforce external-symlink & permission guards, parse JSON/YAML/TOML, check schemas/fields | `Contract.expectations.artifacts`, pre/post snapshots | `list[ArtifactResult]` | `json`, `pyyaml`, `tomllib`, `jsonschema` | External symlink/parse mismatch → `failed`; unreadable/inaccessible → `inconclusive` |
| **Report Generators** | Render `EvaluationReport` to Terminal, JSON, and JUnit XML | `EvaluationReport` | Formatted text/files | `pydantic`, `xml.etree.ElementTree` | Raises `ReportError` on unwritable output path → exit `3` |
| **CI Integration** | `.github/workflows/arche-example.yml` running `arche run --adapter fixture` | Repo checkout | Exit code + uploaded JSON/JUnit artifacts | GitHub Actions, Python 3.13 | Runs fixture on untrusted PRs with zero secrets |

---

## 5. Proposed Python Package Structure (**Proposed**)

```text
arche/
├── pyproject.toml
├── src/
│   └── arche/
│       ├── __init__.py
│       ├── cli.py                  # argparse entrypoint (validate, run, report)
│       ├── errors.py               # ContractError, RunnerError, AdapterError
│       ├── contracts/
│       │   ├── models.py           # Pydantic v2 Contract schema
│       │   └── loader.py           # StrictYamlLoader + Pydantic validation
│       ├── adapters/
│       │   ├── base.py             # HostAdapter Protocol & RawRunOutput
│       │   ├── fixture.py          # FixtureAdapter (deterministic mocked MCP)
│       │   └── gemini_cli.py       # GeminiCliAdapter
│       ├── trace/
│       │   ├── models.py           # NormalizedTrace, NormalizedEvent, EvidenceStatus
│       │   ├── ingest.py           # stream-json + raw_decode OTel parsers
│       │   ├── normalizer.py       # Correlation, epistemic tagging, redaction
│       │   └── snapshot.py         # Workspace hashing & symlink guard
│       ├── evaluator/
│       │   ├── engine.py           # Orchestrates assertion & artifact checks
│       │   ├── assertions.py       # Activation, tools, args, ordering, budgets
│       │   └── artifacts.py        # Disk existence, JSON/YAML/TOML/schema checks
│       ├── reports/
│       │   ├── models.py           # EvaluationReport, AssertionResult
│       │   ├── terminal.py         # Terminal renderer
│       │   ├── json_report.py      # JSON renderer
│       │   └── junit.py            # JUnit XML renderer
│       └── runner.py               # Disposable workspace lifecycle & digests
├── examples/
│   └── deploy-python-service/
│       ├── SKILL.md
│       ├── contract.yaml
│       └── mock_mcp.py
├── tests/
│   ├── unit/
│   ├── integration/
│   └── fixtures/                   # Recorded stream-json & multi-line OTel samples
└── .github/
    └── workflows/
        └── arche-example.yml
```

### Dependency Direction
`cli` → `{contracts, runner, reports}`  
`runner` → `{contracts, adapters, trace, evaluator, reports}`  
`evaluator` → `{contracts, trace, reports}`  
`trace` → `adapters` (raw output types only)  
*Rule:* `contracts`, `trace`, and `evaluator` have **zero** dependency on `adapters.gemini_cli` or `cli`.

---

## 6. Test Boundaries & Error Propagation (**Revised**)

- **Unit Tests:** Test in complete isolation using in-memory/fixture inputs:
  - `contracts/loader.py`: Strict YAML parser tests (duplicate mapping keys at top-level & nested, YAML 1.1 vs. 1.2 boolean trap `yes`/`no`/`on`/`off`, invalid UTF-8 bytes, malformed YAML/empty/list root, `extra="forbid"`, contradictory rules).
  - `trace/ingest.py` & `trace/normalizer.py`: Multi-line OTel & corrupt chunks, repeated tool calls, retries, reordered events, partial logs, mismatched counts, and secret redaction.
  - `trace/snapshot.py`: Pre/post workspace snapshot diffing (`created`, `modified`, `deleted`, `unchanged`, `unknown`), external symlinks, inaccessible directories, and unreadable files.
  - `evaluator/assertions.py`, `evaluator/artifacts.py`, and `reports/`.
- **Integration Tests:** Run `runner.py` with `FixtureAdapter` end-to-end against `examples/deploy-python-service/` covering baseline cases, subprocess timeout + child-process cleanup, missing binary, and symlink escape.
- **Error Propagation:** Typed exceptions (`ContractError` → exit `2`, `AdapterError` / `RunnerError` → exit `3`) are caught at `cli.py` to emit clean messages and valid JSON/JUnit error reports when applicable.

---

## 7. Execution, Workspace, Security & Privacy Boundaries (**Revised**)

1. **Trust Assumptions for Contract & Fixture Commands:** `scenario.mcp_fixture` (`command`, `args`, `env`) executes local commands declared in the contract. Contracts and `mcp_fixture` scripts are therefore **trusted code** executing with the current user's OS privileges.
2. **Disposable Workspaces vs. Execution Sandboxing:** Every run creates a fresh `tempfile.mkdtemp(prefix="arche_run_")`. This provides **filesystem isolation between runs** (preventing state leakage), **not** an OS/network/process security sandbox. Without an external container or VM, the agent and `mcp_fixture` can still access host network, environment variables, and user-readable paths outside the temp dir. Documentation must warn users not to run untrusted third-party capabilities or contracts without container/VM isolation.
3. **No Mandatory Docker or `icacls`:** Arche v0.1 does not require Docker and never invokes Windows `icacls` or Gemini `--yolo` by default.
4. **Deterministic Path Resolution, Copy Behavior & Symlink Guard:**
   - **Base directories:** `contract_dir = Path(contract_path).resolve().parent`. `capability.entrypoint` and `scenario.fixture_dir` resolve relative to `contract_dir`; `expectations.artifacts[].path` resolves strictly relative to `workspace_root`; `scenario.mcp_fixture.command` runs with `cwd = workspace_root` (if `command` contains `/` or `\`, it resolves relative to `contract_dir`; bare command names resolve via `PATH`).
   - **Workspace copy behavior:** `capability.entrypoint` is copied into `<workspace_root>/.gemini/skills/<capability.name>/<entrypoint_basename>`; `scenario.fixture_dir` contents are copied recursively into `<workspace_root>/`.
   - **Load-time path rejections:** Absolute paths, Windows drive-letter/drive-relative paths (`C:foo`, `C:\foo`), UNC paths (`\\server\share`, `//server/share`), and `..` traversal segments are rejected with `ContractError` (exit `2`); `/` and `\` separators normalize to POSIX relative segments internally.
   - **Runtime symlink guard:** Workspace reads, fixture copies, and snapshots verify `Path.resolve().is_relative_to(root.resolve())`. External and broken-external symlinks are never followed (`symlink_violation: true` → `failed`); valid internal symlinks are followed safely; broken internal symlinks fail `must_exist: true` (and fail `must_exist: false` if the dangling link entry exists on disk).
5. **Subprocess Timeout & Child-Process-Tree Cleanup:** Enforces `timeout_seconds` (default `120`). On timeout or cancellation, Arche terminates the entire spawned process group/tree (POSIX: `start_new_session=True` + `os.killpg` `SIGTERM` → `SIGKILL`; Windows: `CREATE_NEW_PROCESS_GROUP` / `taskkill /T /F` fallback) so child MCP servers or subshells are not orphaned, collects any partial logs/post-snapshot, and exits `3`.
6. **Workspace Cleanup Guarantees:** Disposable workspaces are removed in a `try ... finally:` block unless `--keep-workspace` is passed (handling Windows read-only bits and logging a warning if OS locks block deletion).
7. **Raw Logs vs. Normalized Redaction & Debug Safety:** Raw logs (`stream-json`, OTel `telemetry.log`, stderr) are retained locally in `--output-dir` by default (never uploaded) and are **unsanitized**—they may contain prompts, tool arguments, tool outputs, and secrets (even with `GEMINI_TELEMETRY_LOG_PROMPTS=false`). Normalized outputs (`normalized_trace.json`, `report.json`, `junit.xml`, terminal output) undergo **best-effort** secret-pattern redaction before persistence; **Arche cannot guarantee that normalized outputs contain zero secrets** (e.g., novel token formats). `--verbose` / `ARCHE_DEBUG` must never print environment variables or credentials. Documentation and CLI notices must warn users to keep `.arche-runs/` gitignored and never share raw logs without review.
