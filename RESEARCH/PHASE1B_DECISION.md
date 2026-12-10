# Phase 1B Decision Memo

**Date:** 4 December 2026  
**Decision:** **PROCEED WITH NARROWED WEDGE** (conditional on a live Gemini CLI smoke run once a scoped test key & CLI binary are provisioned).

---

## 1. Is Gemini CLI Suitable as the First Host?

**Yes — with explicit engineering mitigations verified in source:**
- **Strengths:** Native `-p --output-format stream-json` (`tool_use`, `tool_result`, `result.stats`), local `--telemetry-outfile` (OTel spans/logs/metrics without needing a collector), first-class `activate_skill` tool calls, and Docker sandboxing.
- **Required Mitigations:**
  1. Combine `stream-json` (for `tool_id` call/result pairing) with `--telemetry-outfile` (for `decision`, `tool_type`, `mcp_server_name`, `approval_mode`, and detailed token counts), using a streaming `JSONDecoder.raw_decode` parser for multi-line JSON objects.
  2. Explicitly configure workspace trust (`trustedFolders.ts`) so `.gemini/skills/` is not silently skipped.
  3. Configure scoped non-interactive approval inside a disposable/Docker sandbox for `activate_skill` (`activate-skill.ts`).
  4. Set `GEMINI_TELEMETRY_LOG_PROMPTS=false` by default and avoid Windows native `icacls` sandboxing.

**Remaining Unknown:** Live non-deterministic LLM variance across repeated Gemini CLI runs could not be measured in Phase 1B or Phase 1B.1 because `gemini` is not installed on this machine, Docker/Podman/WSL are absent (on a `7.42 GB` RAM / `0.84 GB` free Windows 11 Home host), and no `GEMINI_API_KEY` or cached Gemini CLI auth session is configured. See [GEMINI_LIVE_SMOKE_TEST.md](GEMINI_LIVE_SMOKE_TEST.md) for the exact pre-flight findings and user approval/auth steps required to run the 3-trial live smoke test.

---

## 2. Is the Proposed Wedge Technically Feasible?

**Yes.** Our Phase 1B experiment proved that a lightweight Python 3.13 contract evaluator can deterministically verify activation, required/prohibited tools, argument schemas, intra-turn ordering (`A before B`), error recovery, artifact JSON schemas, and tool/token budgets over Gemini CLI's `stream-json` + OTel formats with zero LLM-judge cost.

---

## 3. What Existing Tools Already Cover vs. What Remains Differentiated

| Already Covered Well by Competitors | Genuinely Differentiated for Arche |
|---|---|
| Static `SKILL.md` linting, security scanning (Bandit/Semgrep/Gitleaks/SkillSpector), and 7-harness loader checks (**NVIDIA SkillEvaluator Tier 1**) | **Declarative process & artifact contracts** (tool ordering, argument schemas, prohibited tools, artifact schema validation) without writing custom `grader.py`/shell scripts for every case |
| Multi-engine YAML runner (`claude_code`, `codex`, `opencode`), LLM-as-judge, HTML/JUnit reports, GitHub Action (**Alibaba `skill-up`**) | **Native Gemini CLI adapter** correlating `stream-json` + multi-line OTel telemetry + workspace filesystem snapshots |
| Paired "Skill Lift" statistical Harbor benchmarking (**NVIDIA SkillEvaluator Tier 3**) | **Explicit epistemic trace model** (`observed`, `absent`, `redacted`, `unknown`) + capability/spec/artifact provenance digests |

---

## 4. Direction Recommendation

**Proceed with a narrowed, contract-first MVP** (do **not** build static skill security scanning, LLM judges, multi-host adapters, or dashboards in v0.1).

**Recommended immediate next step (Phase 1C / Pre-Phase 2):** Run one live 3-trial smoke test with an actual `gemini` binary and a scoped test API key in a Docker/disposable workspace to measure live LLM variance and confirm `trustedFolders` + `--approval-mode` behavior end-to-end before locking `PRODUCT_SPEC.md`.
