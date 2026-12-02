# Arche — Product Brief (Working Direction)

**Status:** Direction selected; market differentiation not yet validated  
**Date:** 1 December 2026

## 1. Product definition

Arche is a developer platform for engineering the quality and release readiness of reusable AI-agent capabilities.

A capability can include instructions, tools, scripts, input/output contracts, required permissions, and expected artifacts. The platform should help a developer answer:

> Given a capability, a target agent host, and a task scenario, can I establish with repeatable evidence that the capability is activated appropriately, behaves correctly, respects its constraints, and stays within operational budgets?

The product should eventually cover capability authoring, evaluation, benchmarking, compatibility, versioning, regression tracking, and release engineering. Those are long-term directions, not a commitment to implement all of them in v0.1.

## 2. The problem we are trying to solve

A capability definition is not proof of runtime behavior. It may:

- fail to activate when appropriate, or activate when it should not;
- select the wrong tool or pass malformed/incorrect arguments;
- take an unacceptable execution path or get stuck in loops;
- create an incorrect, incomplete, or invalid artifact;
- violate a required output style or process rule;
- become slower or more expensive after a model, host, prompt, tool, or capability update;
- behave differently across agent hosts or environments;
- provide insufficient telemetry to determine what happened.

Arche's job is to capture evidence, evaluate declared expectations, report uncertainty, and detect regression. It should never claim to know what a host's trace does not expose.

## 3. Evaluation dimensions

1. **Outcome:** Did the task finish correctly? Are expected artifacts present, valid, and semantically acceptable?
2. **Process:** Were required/prohibited tools used correctly? Were arguments, ordering, retries, permissions, and process constraints respected?
3. **Style:** Did the result follow required formats, conventions, and behavioral constraints?
4. **Efficiency:** What were wall-clock time, tool-call count, retry count, token usage, and other observable costs?

Deterministic checks should be the baseline. Model-based grading is optional, versioned, and explicitly identified in reports. A judge score must not be presented as ground truth.

## 4. MVP direction already selected

- Python-based local test runner.
- YAML/JSON suite and case definitions.
- One initial agent-host integration.
- Raw trace and output capture with normalized, versioned events.
- Deterministic assertions.
- Optional model-based grading after the deterministic path is stable.
- Local terminal and machine-readable reports.
- GitHub Actions workflow and configurable CI exit behavior.
- Hosted dashboard deferred until there is evidence that users need it.

Proposed execution pipeline:

`test spec -> validate -> prepare isolated fixture -> invoke host adapter -> capture raw events/output/artifacts -> normalize trace -> evaluate assertions -> emit report -> CI exit code`

## 5. Important product correction: differentiation is not yet proven

The original feature list is not a unique position. As of 1 December 2026:

- NVIDIA SkillEvaluator offers quality/security validation, harness checks, deduplication, live agent evaluation, reports, and CI templates.
- Alibaba skill-up offers declarative YAML cases, multiple agent engines, rule/script/agent-judge grading, reports, and CI.
- Broader evaluation/observability systems such as Promptfoo, LangSmith, and Langfuse cover overlapping agent/prompt testing, traces, datasets, and evaluations.

Arche should continue only if research shows a specific problem these tools do not adequately solve for the developers we can reach. Plausible hypotheses to test—not claims—include:

- a capability bundle that unifies Agent Skills, MCP tool contracts, scripts/dependencies, permissions, and output artifacts;
- reproducible, isolated execution and a stronger capability-level contract model;
- trace normalization and compatibility matrices across hosts, with explicit unknown/missing telemetry states;
- artifact/version provenance, reproducible regression baselines, and release evidence that travels with a capability;
- deeper process/argument/artifact assertions instead of focusing mainly on skill text quality or generic agent answer quality.

These may already be covered in part by existing tools. Compare actual implementations before selecting one.

## 6. First host: keep the decision open

Gemini CLI is a good first proof-of-feasibility candidate because it supports the Agent Skills format and can emit local OpenTelemetry telemetry including tool-call attributes and token usage. But it still needs validation for:

- reliable non-interactive invocation in local and CI environments;
- deterministic skill discovery/activation under test conditions;
- accessible raw traces and stable fields;
- repeatable authentication without storing secrets in test files;
- support for safe, isolated workspaces;
- user/customer demand compared with Claude Code, Codex, OpenCode, and other hosts.

Antigravity App/CLI is not the adapter choice merely because we use it to build Arche.

## 7. Non-goals for the initial MVP

- No skill marketplace.
- No proprietary foundation model.
- No hosted multi-tenant SaaS or complex dashboard.
- No multi-host support until one adapter proves the interface.
- No untrusted code execution on the developer's normal machine.
- No unsupported claim of universal cross-platform compatibility.
- No complex agent observability stack if local files and a small runner solve the MVP.

## 8. Core success criteria to validate

Product success is not “the CLI runs.” It is evidence that a developer can:

- define meaningful, reusable capability tests without custom evaluator code for every case;
- reproduce a failing behavior and understand why it failed;
- detect a planted regression after a capability/host/model update;
- use a CI gate without excessive setup or unreliable false positives;
- trust the report enough to change a release decision;
- return and use the tool again on another capability or release.

We must measure these with real developers, not infer demand from stars or a polished demo.
