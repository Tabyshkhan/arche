# Arche v0.1.0 (Public Developer Preview)

**Arche** is a local-first, contract-driven verification and testing engine for AI-agent capabilities (`SKILL.md` skills and MCP tool workflows).

Instead of relying on ad-hoc prompts or manual checks, Arche lets you declare deterministic YAML contracts covering skill activation, tool selection, tool arguments, execution ordering, resource budgets, and workspace artifacts—and verifies runs with a 4-state epistemic evidence model (`observed`, `absent`, `redacted`, `unknown`) so missing or truncated telemetry never silently passes.

---

## Prerequisites

- **Python 3.13+** (`requires-python = ">=3.13"`)
- Optional: `uv` for fast virtual environments and dependency installation
- Optional: `@google/gemini-cli` and `GEMINI_API_KEY` if running with `--adapter gemini` (experimental / mock-verified in `v0.1.0`; the built-in `--adapter fixture` runs offline with zero API keys)

---

## Installation

Clone the repository and run commands from the repository root (`v0.1.0` is currently installed from source checkout or built release artifacts):

```bash
git clone https://github.com/Tabyshkhan/arche.git
cd arche
```

### Option 1: Using `uv` (Recommended)

```powershell
uv venv .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
```

On Linux / macOS:

```bash
uv venv .venv
uv pip install --python .venv/bin/python -e ".[dev]"
```

### Option 2: Using `python -m pip`

Standard (non-editable) installation (Windows PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install .
```

Developer / editable installation (includes `pytest`, `build`, `ruff`, and `pyright`):

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

On Linux / macOS, replace `.venv\Scripts\python.exe` with `.venv/bin/python`:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"   # or `.` for non-editable
```

> **Windows App Control Note:** On managed Windows environments, `pip.exe` or `.venv\Scripts\*.exe` entrypoints (`arche.exe`, `pytest.exe`, `ruff.exe`) may be blocked by Windows App Control / Smart App Control. Always prefer `python -m pip`, `python -m arche.cli`, `python -m pytest`, and `python -m ruff` (or invoke `.venv\Scripts\python.exe -m ...` directly) whenever `.exe` wrappers are blocked.

---

## Quickstart

Activate your `.venv` first (`.venv\Scripts\Activate.ps1` on Windows or `source .venv/bin/activate` on Linux/macOS), or prefix `python` with `.venv\Scripts\python.exe` / `.venv/bin/python`.

Run the included [`examples/deploy-python-service`](examples/deploy-python-service/contract.yaml) capability using the deterministic offline `fixture` adapter (which speaks real JSON-RPC 2.0 over stdio to `mock_mcp.py`):

```powershell
# 1. Validate the contract YAML and local paths
python -m arche.cli validate examples/deploy-python-service/contract.yaml

# 2. Execute the verification contract and write terminal, JSON, and JUnit XML reports
python -m arche.cli run examples/deploy-python-service/contract.yaml `
  --adapter fixture `
  --format terminal,json,junit `
  --output-dir .arche-runs/smoke

# (On Linux / macOS bash or zsh, use `\` instead of `` ` `` for line continuations, or run on a single line.)

# 3. Re-render a saved report.json into JUnit XML or terminal output
python -m arche.cli report .arche-runs/smoke/report.json --format junit --out .arche-runs/smoke/recheck.xml
```

See [docs/quickstart.md](docs/quickstart.md) for a full walkthrough of the generated files (`normalized_trace.json`, `report.json`, `junit.xml`, and `raw/`).

---

## CLI Reference

Invoke via `arche` (if scripts are permitted on `PATH`) or `python -m arche.cli`:

- `arche --version`

### `arche validate <contract_path> [--json]`

Strictly parses the contract YAML (`StrictYamlLoader`), validates the v0.1 schema, and checks that referenced local paths (`capability.entrypoint`, `scenario.fixture_dir`, relative `scenario.mcp_fixture` command/scripts) exist inside the contract directory without symlink escape.

- `--json`: Emit structured JSON validation output (`valid`, `contract_digest`, `capability_name`, `scenario_id`, or `error` + `details`).

### `arche run <contract_path> [options]`

Stages the capability and optional `fixture_dir` into a fresh disposable workspace (`arche_run_*`), executes the host adapter, captures pre/post workspace snapshots, normalizes telemetry into `NormalizedTrace` v0.1, evaluates deterministic assertions, and persists outputs.

- `--adapter {fixture,gemini}`: Host adapter to execute (default: `fixture`).
- `--approval-mode {default,auto_edit,plan}`: Gemini CLI approval mode (valid only with `--adapter gemini`; `--approval-mode yolo` is explicitly disallowed).
- `--output-dir <path>`: Output directory for run artifacts (default: `.arche-runs/<run_id>`). Always writes `raw/`, `normalized_trace.json`, `report.json` (plus `junit.xml` when `junit` is in `--format`).
- `--format <csv>`: Comma-separated subset of `{terminal,json,junit}` (default: `terminal`).
  - If `terminal` is included, renders the terminal report to `stdout`.
  - If only `json` or only `junit` is specified, prints that format to `stdout` (in addition to writing files in `--output-dir`).
  - If `json,junit` is specified without `terminal`, writes both files and prints a concise path summary to `stdout`.
- `--timeout <int>`: Override `scenario.timeout_seconds` with a positive integer.
- `--keep-workspace`: Retain the disposable temporary workspace directory after execution for inspection.

### `arche report <input_path> [--format {terminal,json,junit}] [--out <file_path>]`

Reads and validates an existing `report.json` and renders it to `terminal`, `json`, or `junit` (printing to `stdout` unless `--out <file_path>` is given).

### Exit Codes

| Exit Code | Meaning |
|---|---|
| `0` | Validation succeeded / all assertions `passed` (or `skipped`) / report rendered |
| `1` | Verification `failed` or `inconclusive` |
| `2` | Invalid contract (`ContractError`) or invalid CLI usage (`CliUsageError` / `argparse`) |
| `3` | Adapter execution failure, timeout, runner I/O error, or unreadable/invalid report (`AdapterError`, `RunnerError`, `ReportError`) |

---

## Documentation

- **[Quickstart Guide](docs/quickstart.md)** — Installation, running `examples/deploy-python-service`, inspecting artifacts, and CI usage
- **[Contract Reference (v0.1)](docs/contract-reference.md)** — Complete `StrictYamlLoader` rules, top-level schema, assertions, ordering, budgets, and artifact checks
- **[Trace & Evidence Model](docs/trace-and-evidence-model.md)** — The 11 canonical event types, `NormalizedTrace` v0.1, `stream-json` + OTel `raw_decode` ingestion, ADR-004 correlation, 4-state evidence model, and 5-state evaluator
- **[Gemini CLI & Security](docs/gemini-cli-and-security.md)** — Gemini CLI setup, isolated `GEMINI_CLI_HOME`, Windows `.cmd`/`.exe` shims, experimental status, and threat model
- **[CI Example Workflow](.github/workflows/arche-example.yml)** — GitHub Actions workflow running `ruff`, `pyright`, `pytest`, package build/install smoke, `validate`, and `run`
- **[Changelog](CHANGELOG.md)** — Release notes for `v0.1.0` Public Developer Preview
- **[License](LICENSE)** — MIT License

---

## Scope & Known Limitations (v0.1.0)

Arche `v0.1.0` is a **local-first, deterministic contract verification CLI**. To avoid surprises, note what it does **not** include in this release:

- **Experimental / mock-verified Gemini CLI adapter:** `--adapter gemini` is verified via offline unit and mocked-subprocess tests; live end-to-end `@google/gemini-cli` runs require installing `@google/gemini-cli`, configuring `GEMINI_API_KEY`, and verifying in your target environment.
- **No OS/process/network sandbox:** See [Isolation & Security Limitations](#isolation--security-limitations) below.
- **No LLM-as-judge or hosted services:** Arche evaluates deterministic YAML assertions only—there is no LLM-as-judge grading, hosted dashboard, user accounts, cloud execution, or skill marketplace in `v0.1.0`.
- **Single-host, single-scenario scope:** Each contract targets one capability and one scenario using `fixture` or experimental `gemini` (`arche compare` and multi-case test suites are out of scope for `v0.1.0`).
- **Best-effort secret redaction only:** See [Raw Log Privacy Notice](#raw-log-privacy-notice) below.

---

## Isolation & Security Limitations

> **IMPORTANT:** Arche's disposable `arche_run_*` workspace is **filesystem staging isolation only** — it is **NOT** an OS, process, privilege, or network sandbox.

- Subprocesses launched by `scenario.mcp_fixture` or `gemini` execute with the privileges, filesystem reach, network access, and environment variables of the OS user running `arche`.
- Arche validates contract-relative paths and workspace artifact targets against `..` traversal and symlink escapes, and never invokes `--yolo` or Windows native `icacls` sandboxing (`--sandbox windows-native`).
- **Do not run untrusted capabilities (`SKILL.md`), untrusted contracts, or untrusted `mcp_fixture` scripts directly on your host machine.** Run Arche inside an external container, VM, or ephemeral CI runner when evaluating untrusted code.

---

## Raw Log Privacy Notice

- `<output-dir>/raw/` (including `stream_json.jsonl`, `telemetry.log`, and `stderr.txt`) stores **unsanitized** raw host output and may contain prompts, tool arguments/outputs, workspace paths, or secrets.
- `.arche-runs/` is listed in `.gitignore` and **must remain gitignored**. Never commit `.arche-runs/` or upload `raw/` folders as CI artifacts.
- `normalized_trace.json`, `report.json`, `junit.xml`, and terminal reports apply shared best-effort regex and sensitive-key secret redaction (`src/arche/redaction.py`), withhold user prompt content, and strip ANSI/control characters, but best-effort redaction cannot guarantee zero secret leakage for novel token formats.

---

## License

Arche is released under the [MIT License](LICENSE). See [CHANGELOG.md](CHANGELOG.md) for `v0.1.0` release notes and known limitations.
