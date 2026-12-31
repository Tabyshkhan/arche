# Arche Quickstart

This guide walks through installing Arche v0.1.0, running the included [`deploy-python-service`](../examples/deploy-python-service/contract.yaml) example, inspecting outputs, and running the CI workflow.

---

## 1. Prerequisites & Installation

Arche requires **Python 3.13+**.

### With `uv` (Recommended)

```powershell
uv venv .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
```

On Linux / macOS, use `.venv/bin/python`:

```bash
uv venv .venv
uv pip install --python .venv/bin/python -e ".[dev]"
```

### With `python -m pip`

Standard (non-editable) installation:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install .
```

Developer / editable installation (includes `pytest`, `build`, `ruff`, and `pyright`):

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

On Linux / macOS, replace `.venv\Scripts\python.exe` with `.venv/bin/python` (for example, `.venv/bin/python -m pip install -e ".[dev]"`).

> **Windows App Control Note:** On Windows environments where `pip.exe` or `.venv\Scripts\*.exe` wrappers (`arche.exe`, `pytest.exe`, `ruff.exe`) are blocked by App Control policies, invoke modules through Python directly:
> ```powershell
> .venv\Scripts\python.exe -m arche.cli --version
> .venv\Scripts\python.exe -m pytest -v
> .venv\Scripts\python.exe -m ruff check src tests examples
> .venv\Scripts\python.exe -m pyright
> ```

---

## 2. Inspecting the Example Capability

`examples/deploy-python-service/` contains a complete, self-contained verification target:

- `SKILL.md` — The capability entrypoint declaring the `deploy-python-service` skill and safety rules (inspect -> test -> build -> deploy to staging; never call `delete_database`).
- `contract.yaml` — The v0.1 verification contract checking required activation, required/prohibited tools, `strict_allowlist: true`, `call_counts`, exact `deploy_service(env="staging")` arguments, ordered execution (`sequence`), budgets, and the `dist/deploy-manifest.json` workspace artifact.
- `mock_mcp.py` — A standalone Python 3.13 stdio JSON-RPC 2.0 MCP server exposing `inspect_project`, `run_tests`, `build_artifact`, `deploy_service`, and `delete_database`.
- `fixtures/python-service/` — Minimal Python service files (`pyproject.toml`, `app.py`) copied into the disposable workspace before execution.

---

## 3. Validate the Contract

Ensure `.venv` is activated (`.venv\Scripts\Activate.ps1` on Windows or `source .venv/bin/activate` on Linux/macOS), or invoke `.venv\Scripts\python.exe` / `.venv/bin/python` directly:

```powershell
python -m arche.cli validate examples/deploy-python-service/contract.yaml
```

Expected output (exit code `0`):

```text
Valid contract: deploy-python-service / deploy-staging-happy-path (sha256:22bfda31583e)
```

For machine-readable validation output:

```powershell
python -m arche.cli validate examples/deploy-python-service/contract.yaml --json
```

Invalid YAML syntax, duplicate keys, unknown fields, `..` traversal paths, or missing referenced files fail cleanly with exit code `2`.

---

## 4. Run Verification with the Deterministic Fixture Adapter

```powershell
python -m arche.cli run examples/deploy-python-service/contract.yaml `
  --adapter fixture `
  --format terminal,json,junit `
  --output-dir .arche-runs/smoke
```

> On Linux / macOS (`bash`/`zsh`), replace `` ` `` with `\` for line continuations (or run on one line), and set env vars inline (e.g. `ARCHE_MOCK_BUILD_FAIL=once python -m arche.cli run ...`).

What happens during `arche run`:
1. Arche loads and validates `contract.yaml`, computing SHA-256 `contract_digest` and `capability_digest`.
2. Creates a disposable temporary directory (`arche_run_*`), stages `SKILL.md` into `.gemini/skills/deploy-python-service/SKILL.md`, and copies `fixtures/python-service/` into the workspace root.
3. Captures a pre-execution `WorkspaceSnapshot`.
4. Launches `FixtureAdapter`, which spawns `mock_mcp.py` over stdio JSON-RPC 2.0, discovers tools via `tools/list`, activates `deploy-python-service`, and calls `inspect_project`, `run_tests`, `build_artifact`, and `deploy_service(env="staging")`.
5. Captures a post-execution `WorkspaceSnapshot` and writes raw telemetry into `.arche-runs/smoke/raw/`.
6. Normalizes telemetry and filesystem diffs into `.arche-runs/smoke/normalized_trace.json`, evaluates all assertions, and writes `.arche-runs/smoke/report.json` and `.arche-runs/smoke/junit.xml`.
7. Removes the disposable `arche_run_*` directory (unless `--keep-workspace` is specified).

You can also test transient build retry behavior without editing the contract:

```powershell
$env:ARCHE_MOCK_BUILD_FAIL = "once"
python -m arche.cli run examples/deploy-python-service/contract.yaml --adapter fixture --output-dir .arche-runs/retry-check
Remove-Item Env:ARCHE_MOCK_BUILD_FAIL
```

Because `contract.yaml` configures `build_artifact` with `min: 1`, `max: 2`, and `allow_failed: true`, the retry succeeds and the overall contract still passes.

---

## 5. Inspect Generated Outputs & Re-Render Reports

Inside `.arche-runs/smoke/`:

- `report.json` — Machine-readable `EvaluationReport` v0.1 (`overall_status`, `summary_counts`, `evidence_coverage`, `assertions`, `artifacts`, and provenance digests).
- `junit.xml` — Standard JUnit XML `<testsuite>` for CI test reporters.
- `normalized_trace.json` — Canonical `NormalizedTrace` v0.1 events with 4-state `evidence_status` and `field_evidence`.
- `raw/` — Unsanitized `stream_json.jsonl`, `telemetry.log`, and `stderr.txt` (keep gitignored and never publish raw logs).

To re-render an existing `report.json` without re-running the adapter:

```powershell
python -m arche.cli report .arche-runs/smoke/report.json --format terminal
python -m arche.cli report .arche-runs/smoke/report.json --format junit --out .arche-runs/smoke/recheck.xml
```

---

## 6. Running in CI (GitHub Actions)

The repository includes [`.github/workflows/arche-example.yml`](../.github/workflows/arche-example.yml), which:
1. Checks out the repository with `permissions: contents: read`.
2. Sets up Python 3.13 (`actions/setup-python@v5`) on `ubuntu-latest` and `windows-latest`.
3. Installs `.[dev]` via `python -m pip install -e ".[dev]"`.
4. Runs `python -m ruff check src tests examples`, `python -m pyright`, and `python -m pytest -v`.
5. Builds the wheel and sdist into `.arche-runs/dist`, installs the built wheel cleanly, and checks `python -m arche.cli --version`.
6. Validates and runs `examples/deploy-python-service/contract.yaml` using `--adapter fixture --format terminal,json,junit --output-dir .arche-runs/ci`.
7. Uploads only `report.json`, `junit.xml`, and `normalized_trace.json` (never `raw/`) with `if: always()`.
