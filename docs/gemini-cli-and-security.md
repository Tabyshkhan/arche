# Gemini CLI Adapter & Security Model (v0.1)

## 1. Current Status of `GeminiCliAdapter`

- **Single-host v0.1 scope:** Arche v0.1 ships two adapters: `fixture` (`FixtureAdapter`) and `gemini` (`GeminiCliAdapter`).
- **Experimental / mock-verified status:** As of v0.1.0, `GeminiCliAdapter` is verified through automated unit and mocked-subprocess tests (covering binary/shim resolution, isolated `GEMINI_CLI_HOME`, workspace policy/MCP injection, environment flags, timeout process-tree termination, and `stream-json` + OTel parsing). Live end-to-end 3-trial Gemini CLI smoke verification requires `@google/gemini-cli` and valid API credentials and was not run in the offline baseline environment.

---

## 2. Prerequisites & Environment Setup

1. **Install Gemini CLI (`@google/gemini-cli`):**
   Ensure `gemini` is installed and available on `PATH`.
   Verify with:
   ```powershell
   where.exe gemini
   ```
   (or `which gemini` on Linux/macOS).

2. **Configure authentication:**
   Provide `GEMINI_API_KEY` (or your configured Gemini CLI authentication in the environment) before running Arche:
   ```powershell
   $env:GEMINI_API_KEY = "your-api-key"
   ```
   Arche inherits `os.environ` when spawning `gemini`, and **never** logs or serializes `GEMINI_API_KEY` or environment maps into `normalized_trace.json`, `report.json`, `junit.xml`, or error messages.

3. **Run a contract with `--adapter gemini`:**
   ```powershell
   python -m arche.cli run examples/deploy-python-service/contract.yaml `
     --adapter gemini `
     --approval-mode auto_edit `
     --format terminal,json,junit `
     --output-dir .arche-runs/gemini-smoke
   ```
   If `gemini` is not installed on `PATH`, Arche fails cleanly without a Python traceback and exits with code `3`.

---

## 3. How `GeminiCliAdapter` Invokes Gemini CLI (`src/arche/adapters/gemini_cli.py`)

### Subprocess Command & Telemetry Flags

`GeminiCliAdapter` launches `gemini` inside the disposable workspace (`cwd = workspace_root`) with:

```text
gemini -p "<scenario.prompt>" --output-format stream-json --telemetry-outfile <output_dir>/raw/telemetry.log [--approval-mode <mode>]
```

And forces privacy-safe telemetry environment variables:
- `GEMINI_CLI_HOME=<isolated temporary directory>`
- `GEMINI_TELEMETRY_ENABLED=true`
- `GEMINI_TELEMETRY_TRACES_ENABLED=true`
- `GEMINI_TELEMETRY_OUTFILE=<output_dir>/raw/telemetry.log`
- `GEMINI_TELEMETRY_LOG_PROMPTS=false` (mandatory default so user prompts are withheld from OTel telemetry)

### Isolated `GEMINI_CLI_HOME` & Workspace Trust

To avoid mutating your real `~/.gemini/` configuration while ensuring workspace skills are discovered:
- Each run creates an isolated `GEMINI_CLI_HOME` temporary directory (`arche_gemini_home_*`), cleaned up in `finally`.
- Arche writes `<isolated_home>/.gemini/trustedFolders.json` mapping `<workspace_root>` to `"TRUST_FOLDER"` so Gemini CLI loads `<workspace_root>/.gemini/skills/`.
- Arche writes `<workspace_root>/.gemini/policies/arche-scope.toml` allowing `activate_skill` (and `mcpName = "arche_fixture"` when `scenario.mcp_fixture` is configured).
- When `scenario.mcp_fixture` is configured, Arche validates `command` and `args` containment within `contract_dir` and merges `mcpServers.arche_fixture` (`trust: true`) into `<workspace_root>/.gemini/settings.json`.

### Allowed Approval Modes & Explicit Exclusions

- **`--approval-mode`:** Only `default`, `auto_edit`, and `plan` are permitted (`ALLOWED_APPROVAL_MODES = ("default", "auto_edit", "plan")`). Passing `--approval-mode` with `--adapter fixture` fails CLI validation (exit `2`).
- **`--yolo` is explicitly disallowed:** Passing `--approval-mode yolo` is rejected at CLI argument parsing (exit `2`) and in `GeminiCliAdapter.__init__`. Arche never passes `--yolo`.
- **`--sandbox windows-native` is never invoked:** Windows `icacls`-based native sandboxing is explicitly excluded from Arche v0.1 due to reliability and environment-permission risks.

### Windows `.cmd` / `.exe` / `.ps1` Shim Handling

On Windows (`os.name == "nt"`), npm often installs an extensionless POSIX shell shim `gemini` alongside `gemini.cmd` or `gemini.ps1`:
- If `shutil.which("gemini")` returns an extensionless file or `.ps1`, `GeminiCliAdapter._resolve_binary()` probes `PATHEXT` preferring `.exe` > `.cmd` > `.bat` > `.com` to avoid `[WinError 193] %1 is not a valid Win32 application`.
- `.cmd` and `.bat` wrappers are invoked via `["cmd.exe", "/c", resolved_path, ...]`.
- Process-group isolation uses `CREATE_NEW_PROCESS_GROUP` on Windows (with `taskkill /T /F /PID <pid>` on timeout) and `start_new_session=True` on POSIX (with `SIGTERM` → `SIGKILL` over the process group on timeout) so child MCP servers are not orphaned.

---

## 4. Threat Model & Isolation Limitations

> **WARNING: Arche's disposable workspace is NOT a security sandbox.**

### What Arche Isolates (and What It Does Not)

1. **Filesystem staging only:** `arche run` creates a temporary directory (`arche_run_*` via `tempfile.mkdtemp`), copies `capability.entrypoint` into `.gemini/skills/<name>/` and `scenario.fixture_dir` into the workspace, validates contract paths against `..` traversal and external symlinks, and deletes the directory in `finally` (unless `--keep-workspace` is passed).
2. **No OS, process, or network sandboxing:** Subprocesses spawned by `mcp_fixture` or `gemini` run as **your OS user** with full access to:
   - Your user filesystem outside the temporary directory
   - Local network and outbound internet interfaces
   - Environment variables inherited by the parent process
3. **Untrusted capabilities and `mcp_fixture` scripts:** A malicious `SKILL.md` (via prompt injection), `mock_mcp.py`, or arbitrary `mcp_fixture.command` executes code directly on your host machine. **Do not run untrusted capabilities, contracts, or `mcp_fixture` scripts with Arche unless you run Arche itself inside an external container, VM, or ephemeral CI runner.**

### Raw Log Privacy & Best-Effort Redaction

- `<output-dir>/raw/` (`stream_json.jsonl`, `telemetry.log`, `stderr.txt`) stores **unsanitized** host outputs, which can contain prompts, tool outputs, workspace contents, or secrets.
- `.arche-runs/` is listed in `.gitignore` and **must stay gitignored**. Do not upload `raw/` directories as public CI artifacts.
- `normalized_trace.json`, `report.json`, `junit.xml`, and terminal reports apply best-effort regex and sensitive-key redaction (`src/arche/redaction.py`) and omit user prompts, but regex redaction cannot guarantee zero leakage for novel or unpatterned secrets.
