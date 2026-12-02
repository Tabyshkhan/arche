# Arche — Development Kickoff Pack

**Prepared:** 1 December 2026  
**Company:** Stone Circuit  
**Product:** Arche  
**Status:** Pre-implementation; Phase 0 audit pending

This pack consolidates the decisions already made and turns them into an execution plan. It is not evidence that a repository, environment, or product implementation has been created. The first action is a read-only audit of the actual Windows machine and Antigravity account.

## Existing decisions to preserve

- Arche is Stone Circuit's selected first product.
- Product category: Agent Capability Engineering Platform.
- Working definition: developer infrastructure to create, test, benchmark, version, and release reliable reusable AI-agent capabilities.
- Initial wedge: cross-host capability testing and release quality—not a marketplace.
- Evaluation dimensions: task outcome, process, style, and efficiency.
- MVP direction: Python runner, YAML/JSON specs, one initial host adapter, trace capture and normalization, deterministic assertions, optional model-based grading, GitHub Actions, and local reports. Hosted dashboard comes later.
- Initial product work is local-first, bootstrapped, and narrow. Do not build a large cloud platform, train a model, or create a marketplace.
- Antigravity is the development environment. It is not automatically the agent host that Arche will test.
- The host adapter remains a research decision. Gemini CLI is a promising candidate for a proof-of-feasibility, not a locked choice.
- No remote Git push, publication, release, or credential exposure without explicit user approval.

## Important new finding

The competitive landscape has moved. NVIDIA SkillEvaluator and Alibaba skill-up already overlap with large parts of the original concept: skills validation, live evaluation, multi-engine testing, reports, and CI. Arche must not ship as another thin wrapper around YAML plus a skill test command. Phase 1 is a real differentiation and go/no-go gate.

## Contents

- `PRODUCT_BRIEF.md` — product framing, preserved decisions, risks, and open questions.
- `ROADMAP.md` — phases, deliverables, dependencies, exit criteria, and indicative cadence.
- `ANTIGRAVITY_WORKFLOW.md` — current Antigravity research and working conventions.
- `PHASE0_AUDIT_PROMPT.md` — paste into the Antigravity App to inspect the actual machine safely.
- `RESEARCH/ANTIGRAVITY_CURRENT_STATE.md` — dated product/model/plan findings and source links.
- `RESEARCH/ECOSYSTEM_LANDSCAPE.md` — competitor and standards landscape with implications.
- `DECISIONS/0001-product-direction.md` — current product decision and what remains provisional.

## How to use this pack

1. Open the `PHASE0_AUDIT_PROMPT.md` file.
2. Open Antigravity App and run the read-only audit in a clean conversation.
3. Return the full report (redact usernames, repo URLs, and any sensitive metadata).
4. Decide which tools need installation based on actual results. Do not install Docker or multiple AI-agent runtimes just because they appear in the roadmap.
5. Complete Phase 1 research and the architecture/specification gates before creating the application codebase.
