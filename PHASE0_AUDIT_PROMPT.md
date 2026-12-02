# Phase 0A — Read-only environment audit prompt

Paste the prompt below into a **new conversation in the Antigravity App** (not a Gemini CLI session). Use Gemini 4 Hydrogen Medium if it is available; this is a read-only, routine task.

---

## PROMPT START

# PHASE 0A — READ-ONLY ENVIRONMENT AUDIT FOR STONE CIRCUIT / ARCHE

You are operating on my local Windows development machine through Google Antigravity. This is a read-only audit. Your job is to collect facts and report them. Do not prepare the project yet.

## Hard safety rules

1. Do not install, update, uninstall, download, or configure software.
2. Do not create, edit, move, rename, or delete files or folders.
3. Do not initialize Git, change branches, change remotes, commit, push, publish, or create repositories.
4. Do not run system-modifying commands, scripts, installers, package managers, cleanup tools, or commands requiring administrator privileges.
5. Do not read or print secrets or credential values. Never inspect `.env` files, API keys, passwords, OAuth tokens, browser cookies, SSH private keys, cloud credentials, or full credential-bearing environment variables. If necessary, report only whether a variable is set/unset, never its value.
6. Do not scan the entire home directory or entire drives. Inspect only the current Antigravity workspace and a few likely project folders (for example `D:\`, `D:\Stone Circuit`, `D:\Arche`, `D:\PROMETHEUS-audit`, and common `Projects`/`Developer` folders if they exist). Do not recursively crawl unrelated projects.
7. Do not invoke unknown MCP servers, plugins, or external services. List installed names only.
8. Do not access or change GitHub or any other code-hosting account.
9. If a command is not clearly read-only, do not run it. Explain why it was skipped.
10. Do not claim something is verified if it was inferred. Label each result as verified, inferred, or unavailable.

## Audit tasks

### A. Machine and OS

Collect:
- Windows edition, version, display version, build, architecture.
- CPU model and core/logical processor count.
- Installed physical RAM.
- GPU name and dedicated VRAM if visible.
- Free space on the system drive and the drive likely to hold the code workspace.
- PowerShell version.

### B. Development tools

For each tool, report installed/not installed, version, and executable path if safely available:
- Git
- Python (`python --version`, `py --version`, and launcher path if available)
- `uv`
- Node.js and npm
- Docker Desktop / Docker Engine
- WSL
- Antigravity App version (Help/About)
- Antigravity CLI (`agy --version`)
- Gemini CLI (`gemini --version`)
- VS Code (optional)

Use only version/path queries such as `Get-Command`, `where.exe`, `--version`, and read-only OS queries. Do not invoke package managers to install or update anything.

### C. Existing project folders and Git state

Check whether any likely Stone Circuit or Arche folder/repository already exists in the limited paths named above. Do not create anything.

If the current workspace is a Git repo, report:
- current branch;
- whether the working tree is clean or has changes;
- names of remotes only (do not print credential-bearing URLs; redact host paths/usernames where appropriate).

Do not read `.env`, credential files, or private config files. Do not inspect other project contents beyond folder/repository identification and basic Git metadata.

### D. Antigravity account and feature access

Inspect the visible Antigravity UI if possible and report:
- whether the signed-in plan is **paid Google AI Pro**, **Google AI Pro trial**, or **cannot verify**;
- exact model names visible in the model selector;
- thinking levels visible for Gemini 4 Hydrogen, Neon, and Carbon;
- whether Orchestrator is available and, if visible, its configured planner and executor;
- View Usage percentages/remaining values for Gemini and third-party model quotas, including five-hour and weekly buckets;
- AI Credit Overages setting (`Never`, `Always`, or cannot verify);
- whether Remote Control and Remote Agents appear available.

Never access billing payment details or account recovery information. If the UI cannot show this, say `cannot verify` and give me the exact screen where I should check manually.

### E. Antigravity security/configuration

Report visible values only:
- current permission/approval mode;
- terminal sandbox enabled/disabled/not visible;
- workspace access scope;
- installed plugins, skills, rules, and MCP server names only.

Do not invoke an MCP tool or modify any setting.

### F. Risks and recommendations

Based on the actual facts, report constraints relevant to an 8 GB RAM Windows laptop. Distinguish verified hardware from earlier remembered specifications. Identify missing prerequisites for the proposed Python CLI development workflow, but do not install them.

## Output format

Return a concise audit report with these headings:

1. **Verified machine facts**
2. **Development tools — installed / missing**
3. **Existing Arche / Stone Circuit locations**
4. **Antigravity version, plan, models, and usage**
5. **Permissions, sandbox, plugins, and MCP**
6. **Risks and blockers**
7. **Recommended next actions (no changes performed)**
8. **Commands executed**

For every fact, show the exact version/output or clearly say `not available`. Redact usernames and sensitive paths. End with this exact statement: `No files, settings, installations, repositories, or remote services were changed.`

## PROMPT END

---

## After the audit

Return the report here. Do not ask Antigravity to install anything yet. We will use the findings to decide the minimum setup and confirm that the existing workspace is safe to reuse.
