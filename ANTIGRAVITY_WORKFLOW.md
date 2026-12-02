# Antigravity as Arche's Development Environment

**Research snapshot:** 1 December 2026. Antigravity releases are rolled out gradually; verify the version in the local App/CLI before relying on a feature.

## 1. Surfaces and their jobs

- **Antigravity App / IDE:** primary work surface for editing, project context, integrated terminal, change review, browser-assisted work, artifacts, and subagents. Use Software Engineering layout for repository work.
- **Antigravity CLI (`agy`):** repeatable terminal-oriented agent workflows, session resume, slash commands, and scripts; use after confirming it is installed and authenticated.
- **IDE extensions:** available for multiple IDEs, but choose one editor surface rather than installing many. Use the App as the baseline unless there is a clear preference for VS Code or another IDE.
- **Remote Control:** allows a browser/phone to control a session running on the local workstation. The workstation remains powered on and online; agents keep access to its local files/toolchain.
- **Remote Agents:** isolated Google-managed remote environment that can continue while the laptop is asleep/offline. It cannot see local files unless the repository/files are attached to the remote project. Availability rolls out gradually to eligible personal Google AI Pro/Ultra accounts.

## 2. Current published versions

As of 1 December 2026:
- Antigravity App latest changelog entry: **v2.37.0**, dated 30 November 2026.
- Antigravity CLI latest changelog entry: **v1.5.16**, dated 24 November 2026.

The changelog warns that rollouts can take several days. The user's local App and CLI may lag; confirm in Help/About and `agy --version` rather than forcing an update blindly.

## 3. Models and quota: use what the account UI verifies

Current docs list Gemini 4 Hydrogen, Gemini 4 Neon, Gemini 4 Carbon, Orchestrator, and partner models. The model selector and plan pages distinguish paid Google AI Pro from standard promotional/trial Pro:

- **Hydrogen:** available across plans; practical fast executor for routine edits, test generation, and bounded implementation.
- **Neon:** frontier/balanced reasoning model. Paid Google AI Pro and Ultra access; also eligible-device trials in the docs. Use for architecture, difficult debugging, and high-value reviews.
- **Carbon:** deeper reasoning model available on paid Pro/Ultra and eligible device trials within shared Gemini quota. Reserve for genuinely hard architectural or multi-step analysis.
- **Orchestrator:** not a standalone model. A planner explores/plans/reviews while an executor performs searches, edits, builds, and tests. Paid Pro/Ultra supports custom planner/executor configuration; default documented setup is Neon planner + Hydrogen executor.
- **Claude Sonnet 5.5 / Opus 5.5:** listed as paid-tier third-party models; verify the exact account selector before planning to use them.
- **Argon:** the model pages show inconsistent/rolling information, and a current page says Gemini 4 Argon was leaving on 30 November 2026. Do not design workflow around Argon as of 1 December.

Thinking levels: most adjustable models expose Low, Medium, High. Neon and Hydrogen add Extra (`xhigh` in CLI). Do not set every task to Extra.

### Quotas

Paid Google AI Pro: high quota refreshed every five hours until a separate weekly limit is reached, with a higher weekly ceiling than free/Plus/trial. Standard free/promotional Pro trials have lower quotas and a more limited model set. Limits are dynamic/capacity- and task-complexity-dependent; Google does not promise a fixed number of prompts. Paid Pro/Ultra can use purchased AI credits for overages. Set **AI Credit Overages = Never** for a bootstrapped project to avoid automatic extra charges.

### Account verification checklist

In Antigravity, open model selector and Settings > Models / View Usage. Record:
- account tier shown (paid Pro vs trial);
- available models exactly as shown;
- thinking choices for Neon/Hydrogen/Carbon;
- Gemini and partner-model five-hour and weekly remaining quota;
- AI Credit Overages setting.

This chat cannot authenticate to the user's Google account, so entitlements are not verified until the user checks the App UI.

## 4. Feature set relevant to Arche development

- Orchestrator planner/executor handoff.
- Subagents running independent research/build/test tasks in clean contexts.
- Browser subagent for web pages, screenshots, console/network inspection, and visual QA.
- Built-in browser and terminal.
- Git/worktree and change-review tooling.
- `/swarm` for parallel work across worktrees, when the tasks truly can be separated.
- `/teamwork` and `/boost` are paid-plan features in current docs.
- `/run-workflow` can generate a reviewable Python orchestration script for phased multi-agent routines; approve and inspect the script before execution.
- Skills (`SKILL.md`) for repeatable procedures; Rules for persistent project-wide constraints; MCP for external tools/services; Plugins package agents, skills, rules, MCP servers, and hooks.
- Remote Control and Remote Agents have distinct execution locations and trade-offs.

Avoid overusing multi-agent features on an 8 GB local machine. For the first months, run one main agent plus at most one independent subagent where useful. Remote Agents may move compute off-device for clean repository work, but are not a substitute for inspecting local Windows/toolchain state.

## 5. Model routing policy

| Work type | Preferred route | Reason |
|---|---|---|
| Read-only inventory, simple docs, small formatting | Hydrogen Low/Medium | Fast, low-stakes |
| Routine implementation, unit tests, bounded bug fix | Hydrogen Medium/High | Executor workload |
| Architecture review, interface design, complex debugging | Neon High | Reasoning depth |
| Multi-step design + execution + review | Orchestrator (Neon planner, Hydrogen executor) | Delegates routine execution without paying top-tier reasoning for each small edit |
| Critical security/architecture audit | Carbon High/Extra if available, then human review | Spend scarce reasoning budget where stakes justify it |
| Independent second opinion | Claude Sonnet/Opus only if shown and useful | Avoid model churn and quota burn |

The model names above are a routing policy, not a claim that every model is visible to this particular account.

## 6. Standard development loop

1. **Human defines task:** context, expected behavior, acceptance criteria, non-goals, permitted files/commands.
2. **Planner proposes:** inspect relevant files, list assumptions and design choices, then propose a small plan.
3. **Human approves scope:** reject unnecessary dependencies, broad refactors, and risky actions.
4. **Executor implements one coherent slice:** no unrelated refactor in the same change.
5. **Tests run:** unit first, integration where relevant, then targeted manual scenario.
6. **Independent review:** subagent or human reviews diff for correctness, security, maintainability, missing tests, and docs.
7. **Human inspects diff:** understand changed files and critical logic.
8. **Record evidence:** exact commands, pass/fail output, test artifacts, known limitations.
9. **Commit locally:** meaningful commit only after checks pass. Push only with explicit approval.

Every task must end with: changed files, rationale, tests run, outputs, risks, and what remains unverified.

## 7. Rules and skills strategy

Create one small Arche project Ruleset after Phase 2. It should encode non-negotiables:
- Python packaging and typing conventions;
- adapter boundary and trace schema compatibility;
- security and secret handling;
- no fake verification claims;
- test-before-complete and change-review expectations;
- no push/publish without explicit approval.

Add focused Skills only once recurring workflows exist, e.g. `architecture-review`, `test-and-report`, `security-review`, `release-check`. Do not build a plugin zoo in Phase 0. Add MCP servers only when a specific workflow requires them; inspect trust, permissions, data access, and side effects first.

## 8. Safety defaults

- Prefer request-review/approval settings for the first weeks.
- Keep App's workspace-scoped file access and terminal sandbox enabled where supported.
- Antigravity CLI terminal sandbox is off by default; use `--sandbox` or configure it explicitly. Auto mode enables the sandbox but may allow more workspace actions, so inspect its rules.
- Do not use dangerous skip-permission flags.
- Never expose API keys, `.env` contents, browser cookies, SSH private keys, or tokens to the agent/report.
- Use disposable test workspaces and synthetic data. Do not run untrusted skills/capabilities on the main machine.
- A temp directory is not a security boundary. Use OS-level/container sandboxing for untrusted code after checking resource requirements.
- With 8 GB RAM, do not begin by installing local model weights, Kubernetes, several containers, or multiple concurrent agent runtimes. Inspect memory/disk first.

## 9. Remote work

- Remote Control: useful when the laptop is open, online, and contains the relevant uncommitted workspace.
- Remote Agents: useful for clean Git-backed repository tasks while away from laptop; remote project has its own environment and cannot touch the local working copy.
- For remote tasks, never attach secrets or private unrelated files. Review diffs before accepting them into local checkout.

## 10. Keep Antigravity distinct from Arche's host adapter

Antigravity App/CLI is our AI coding environment. Arche must test external agent hosts through adapters. Gemini CLI is currently the best first technical probe because it supports Agent Skills and local OTel traces; it is still provisional until CI, activation, and telemetry feasibility are verified.
