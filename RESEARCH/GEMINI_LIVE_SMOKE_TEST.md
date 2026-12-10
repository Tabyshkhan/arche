# Gemini CLI Live Smoke Test — Pre-Flight & Blocker Report (Phase 1B.1)

**Date:** 4 December 2026  
**Status:** **STOPPED AT PRE-FLIGHT (Requires User Approval for Installation + User Authentication)**

> [!IMPORTANT]
> Per Phase 1B.1 constraints (*do not install Gemini CLI without explicit user approval; do not authenticate or create credentials without user participation*), no packages were installed and no live trials were executed. This document records the verified environment, authentication/cost, and Windows sandbox assessments, followed by the exact plan awaiting approval.

---

## 1. Environment & Installation Assessment (Verified)

| Check | Observed Value | Status |
|---|---|---|
| **OS** | Microsoft Windows 11 Home Single Language (`10.0.26300`) | Verified |
| **Memory** | `0.84 GB free / 7.42 GB total` | Verified (tight for Docker Desktop) |
| **Disk Space** | `C:` `79.92 GB` free; `D:` `104.16 GB` free | Verified (sufficient) |
| **Node.js & npm** | `node v26.14.0`, `npm 11.21.3` (`<tools>/nodejs/`) | Verified (meets `Node.js 20.0.0+` req) |
| **Gemini CLI (`gemini`)** | **NOT FOUND** | **Blocker 1** |
| **Docker / Podman / WSL** | `docker: NOT FOUND`, `podman: NOT FOUND`, `wsl: not installed` | Verified (no container runtime) |
| **Mocked MCP Fixture** | `0` leftover `arche_p1b_*` temp dirs (cleaned up after Phase 1B) | Verified (reconstructible in `%TEMP%`) |

### Minimum Installation Plan (Awaiting User Approval)
- **Install:** `npm install -g @google/gemini-cli` (no new Node.js install needed; `node v26.14.0` and `npm 11.21.3` are already present).
- **Verify:** `gemini --version`

---

## 2. Authentication & Cost Assessment (Verified from Official Docs)

Source: `google-gemini/gemini-cli` [`docs/get-started/authentication.mdx`](https://github.com/google-gemini/gemini-cli/blob/main/docs/get-started/authentication.mdx) and [`docs/resources/quota-and-pricing.md`](https://github.com/google-gemini/gemini-cli/blob/main/docs/resources/quota-and-pricing.md).

| Question | Verified Answer |
|---|---|
| **Interactive personal Google account supported?** | **Yes** ("Sign in with Google" for Individual free tier, Google AI Pro, and Google AI Ultra). **Google AI Plus is explicitly NOT supported.** |
| **Can cached Google auth be reused in headless mode?** | Official docs state *"Your credentials will be cached locally for future sessions"* for interactive sign-in, but the **recommended/documented headless path** is `GEMINI_API_KEY` or Vertex AI service account. Reuse of cached OAuth tokens in `-p` headless mode on Windows should be treated as **unverified** until tested live. |
| **Does account type affect quotas/pricing?** | **Yes:** Individual free = 1,000 req/day; Google AI Pro = 1,500 req/day; Google AI Ultra = 2,000 req/day; Free-tier `GEMINI_API_KEY` = **250 req/day (Flash model only)**; Pay-as-you-go = billed per token. |
| **Is an API key required for the headless test?** | **Recommended** (`GEMINI_API_KEY` from Google AI Studio Free Tier avoids interactive OAuth ambiguity in headless mode). |
| **Can 3 trials run without paid overages?** | **Yes** — using an unpaid/free-tier AI Studio `GEMINI_API_KEY` (250 req/day cap, no billing enabled) or a fixed-tier Google AI Pro/Individual account without pay-as-you-go billing. |
| **Current credential state on machine** | `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `GOOGLE_APPLICATION_CREDENTIALS`, `GOOGLE_CLOUD_PROJECT` are all **UNSET**; `~/.gemini/` contains only `antigravity` and `config` (**Blocker 2**). |

---

## 3. Sandbox & Permission Assessment (Windows)

Source: [`docs/cli/sandbox.md`](https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/sandbox.md) and [`packages/core/src/sandbox/windows/WindowsSandboxManager.ts`](https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/sandbox/windows/WindowsSandboxManager.ts).

1. **Container sandboxing (`docker` / `podman`):** Unavailable on this machine (neither installed; `0.84 GB` free RAM of `7.42 GB` total makes installing Docker Desktop/WSL2 impractical for a lightweight smoke test).
2. **Windows Native Sandbox (`windows-native`):** Uses `GeminiSandbox.exe` (Restricted Tokens, Job Objects) and `icacls` Low Mandatory Level. Per `docs/cli/sandbox.md`, `icacls` Low integrity level changes **persist on the filesystem** after the session ends unless manually reset.
3. **Minimum Safe Execution Configuration for the 3-Trial Mocked Smoke Test (No YOLO Mode):**
   - Run inside a fresh, disposable `%TEMP%\arche_smoke_<id>` workspace (deleted after capture).
   - Register **only** the local mocked stdio MCP server (`mock_mcp.py` — zero network calls, zero real cloud/deployment commands).
   - Restrict tools via explicit policy / allowlist (allow only `activate_skill` and the mocked MCP tools; **do not** use `--yolo`, do **not** allow arbitrary shell execution, and do **not** modify global security settings).
   - Set `GEMINI_TELEMETRY_ENABLED=true`, `GEMINI_TELEMETRY_TRACES_ENABLED=true`, `GEMINI_TELEMETRY_LOG_PROMPTS=false`, and `GEMINI_TELEMETRY_OUTFILE=<tmp>\telemetry.log`.

---

## 4. Exact Next Actions Required from User

To unblock the 3-trial live smoke test:
1. **Approve installation** of Gemini CLI:
   ```powershell
   npm install -g @google/gemini-cli
   ```
2. **Choose & perform authentication** (without pasting secrets into chat):
   - **Recommended:** Create a free-tier Google AI Studio key (no billing/overages) and set `$env:GEMINI_API_KEY` in the PowerShell session before running, **or**
   - Run `gemini` interactively once to complete **Sign in with Google** (if testing whether cached OAuth works headlessly).
3. Confirm whether to proceed with the disposable `%TEMP%` workspace + restricted mocked-MCP policy (or `windows-native` sandbox inside `%TEMP%`).
