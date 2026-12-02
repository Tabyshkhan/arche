# Google Antigravity — Current State Research

**Checked:** 1 December 2026  
**Primary sources:** official Antigravity documentation and Google release notes.  
**Caution:** plan availability, staged rollouts, and model quotas can vary by account and region; local UI is authoritative for this user.

## Versions

- Antigravity App latest published entry: **v2.37.0**, 30 November 2026.
- Antigravity CLI latest published entry: **v1.5.16**, 24 November 2026.
- Google states releases roll out gradually and may take several days to reach all users. This means the user's local install may legitimately be on an earlier version.

Sources:
- [Antigravity changelog](https://antigravity.google/docs/changelog)

## Interfaces and execution locations

Antigravity currently has the standalone App, CLI (`agy`), IDE integrations/extensions, and an SDK for building custom agents/hooks. The CLI should be treated as a separate surface from Gemini CLI (`gemini`).

The App is the primary surface recommended for the project because it combines project view, integrated terminal, change review, artifacts, browser capabilities, and subagent monitoring. CLI is valuable for reproducible task commands and terminal-first operation. IDE integrations exist for several environments; do not install every option.

### Remote Control vs Remote Agents

- **Remote Control:** runs on the user's workstation; browser/phone can monitor and approve; local files/toolchains remain accessible; workstation must stay powered on and connected.
- **Remote Agents:** Google-managed isolated environment; continues while laptop sleeps/offline; only available to eligible personal Google AI Pro/Ultra accounts and rolling out; cannot see local uncommitted files unless attached to a remote project.

Do not confuse these modes or assume Remote Agents is visible to the user.

## Models

Official model docs on the checked date list:
- Gemini 4 Hydrogen.
- Gemini 4 Neon.
- Gemini 4 Carbon.
- Orchestrator (planner/executor routing, not a standalone model).
- Third-party Claude models, with paid-tier availability noted.
- Legacy/transition models may remain visible briefly.

### Practical distinctions

- **Hydrogen:** available on all plans; fast executor suitable for smaller code edits, routine tests, and well-bounded implementation.
- **Neon:** frontier balanced reasoning; available with paid Google AI Pro/Ultra and eligible-device trial exceptions. Supports Low/Medium/High/Extra; Extra maps to `xhigh` on the CLI. Docs report up to 512K context.
- **Carbon:** deeper reasoning; included in paid Pro/Ultra and eligible-device trial exceptions within shared Gemini quota. Use for difficult architecture/security reviews where its extra cost is justified.
- **Orchestrator:** uses a planner model to explore, plan, and review plus an executor model to search/edit/build/test. On paid Pro/Ultra, the user can customize planner/executor; documented default is Neon planner + Hydrogen executor.
- **Claude Sonnet 5.5 / Opus 5.5:** paid-tier third-party options in current docs; exact access must be verified in the user's selector.
- **Argon:** current model documentation says Gemini 4 Argon is leaving on 30 November 2026; do not plan around it on 1 December, even if a stale/rolling UI still displays it.

### Thinking levels

Most adjustable models offer Low, Medium, and High; Hydrogen and Neon also offer Extra (`xhigh` in CLI). Use Medium by default; escalate only for tasks whose risk/complexity justifies it.

## Google AI Pro quotas and credits

Official Antigravity documentation distinguishes paid Google AI Pro from free/promotional Pro trials:

- Paid Pro: high/generous quota refreshed every five hours until a separate weekly limit is reached; higher weekly limit; paid-tier model access.
- Standard Pro trial: lower quota and more limited models; exceptions may apply to eligible premium-device trials.
- Free/Google AI Plus: weekly refresh and access to Hydrogen, subject to current capacity.

Limits are dynamic and work-based, so Google does not promise a stable number of prompts. A complex task consumes more quota than a simple task. There is no BYOK/bring-your-own-endpoint option for extra Antigravity rate limits in the current plan docs.

Paid Pro/Ultra can use purchased AI credits after baseline quotas are exhausted. The setting `AI Credit Overages = Never` prevents automatic credit use. This is the recommended setting for this bootstrapped project.

The account plan and model menu cannot be verified by this research session. The user must inspect Settings/Models/View Usage in their local App. Record plan label, visible models, and both five-hour and weekly remaining quotas.

## Coding agents and orchestration

Current feature docs describe:
- Orchestrator planner/executor handoff.
- Subagents operating in separate clean contexts in parallel, with monitoring/approval in App and `/agents` in CLI.
- Dynamic workflows (`/run-workflow`) that generate a short Python orchestration script for multi-phase agent routines; user approves and can reuse it.
- `/swarm` for parallel work across worktrees; use only when components can be developed independently.
- `/teamwork` and `/boost` require a paid plan according to the slash-command docs.
- Browser subagent can navigate pages, inspect console/network errors, screenshot, and verify UI changes; availability depends on App version and personal account.

Use subagents for independent research, test audits, docs review, and security review. Do not run concurrent agents editing the same files. An 8 GB laptop is not an appropriate starting point for large parallel local agent workloads.

## Terminal, permissions, and sandbox

- App defaults to running commands inside an isolated Terminal sandbox and asks for permission for commands outside it; Auto mode evaluates outside-sandbox commands for risk.
- CLI terminal sandbox is off by default unless configured or `--sandbox` is used; Auto mode enables it.
- CLI Auto mode may read outside the workspace under rules; keep `request-review` during early project setup until the permission model is understood.
- Never use dangerous skip-permission modes.
- Trust MCP servers deliberately and keep project access narrow.

## Skills, rules, MCP, plugins

- **Skills:** reusable procedural knowledge in folders with `SKILL.md`.
- **Rules:** persistent project-wide coding standards and architectural constraints.
- **MCP servers:** connect developer tools, databases, and APIs.
- **Plugins:** bundles can include skills, agents, rules, MCP servers, and hooks.
- **Hooks:** can run local scripts at lifecycle points; add only when a specific need and safety policy are clear.

Do not build a complex Antigravity customization stack in Phase 0. Start with one small Arche Rules file after technical specifications are agreed. Add Skills after workflows repeat. Add MCP only when a concrete integration is needed.

## Proposed settings for Arche

- Use Antigravity App Software Engineering layout.
- Use Orchestrator (Neon planner + Hydrogen executor) for multi-step but routine implementation if visible on the account.
- Use Hydrogen Medium for the read-only audit.
- Use Neon High for architecture/design and hard debugging.
- Use Carbon only for genuinely difficult decisions or independent security review.
- Set AI Credit Overages to Never.
- Keep approval prompts and sandboxing on.
- Use Remote Control only when the local workstation is online; Remote Agents only for clean, explicitly attached repo work.

## Official links

- [Antigravity home](https://antigravity.google/)
- [Pricing](https://antigravity.google/pricing)
- [Documentation](https://antigravity.google/docs/)
- [Models](https://antigravity.google/docs/models)
- [Plans and quotas](https://antigravity.google/docs/plans)
- [Changelog](https://antigravity.google/docs/changelog)
- [Features](https://antigravity.google/docs/features)
- [CLI overview](https://antigravity.google/docs/cli-overview)
- [Remote Agents](https://antigravity.google/docs/remote-agents)
