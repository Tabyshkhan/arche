# ADR 0001 — Arche Product Direction

- **Status:** Accepted as working direction; differentiation remains unvalidated
- **Date:** 1 December 2026
- **Decision owner:** Stone Circuit product lead

## Context

Stone Circuit selected Arche as its first product. The product category is an Agent Capability Engineering Platform. The initial direction is a developer-focused tool to test and release reusable AI-agent capabilities, with cross-host testing and release quality as the initial wedge rather than a marketplace.

The proposed MVP is a local Python runner with YAML/JSON test definitions, one host adapter, trace capture/normalization, deterministic assertions, optional model grading, GitHub Actions, and local reports.

## Decision

Preserve that direction as the working product hypothesis. Do not start a marketplace, model, dashboard, or large cloud service. Build a narrow local-first engineering tool after the market/technical gap is validated.

## Important qualification

New research identifies direct overlap from NVIDIA SkillEvaluator and Alibaba skill-up. Therefore the MVP feature list is not itself differentiation. Phase 1 must determine an underserved problem and may narrow or change the product wedge before implementation.

## Consequences

- One host adapter at first; Gemini CLI is only a technical candidate.
- The Antigravity coding environment and Arche's runtime host are separate choices.
- Deterministic evaluation is the base; model grading is optional and labeled.
- Raw telemetry is preserved; unknown/absent trace evidence is explicit.
- No hosted dashboard until local workflow and adoption justify it.
- Security/isolation must be addressed before untrusted capability execution.
- No remote pushes, public releases, or credential use without explicit approval.

## Revisit when

- Competitor matrix shows the intended wedge is already sufficiently served.
- Host telemetry is too incomplete or unstable to support the core assertions.
- Developer interviews show the problem is infrequent or users prefer existing tools.
- A narrower use case has stronger evidence of urgency and willingness to adopt/pay.
