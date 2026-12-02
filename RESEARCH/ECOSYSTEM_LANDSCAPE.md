# Agent Capability Ecosystem — Initial Landscape

**Checked:** 1 December 2026  
**Purpose:** preliminary research, not a completed competitive analysis.

## 1. Standards and primitives

### Agent Skills

The Agent Skills specification defines a skill as a directory with a required `SKILL.md` containing YAML frontmatter; optional assets can include scripts, references, and other resources. The format's progressive-disclosure design makes it portable across compatible hosts, but the standard describes the packaging/instruction format—not proof that a host activates or executes a capability reliably.

Source: [Agent Skills specification](https://github.com/microsoft/skills/blob/main/.github/docs/skills.md)

### MCP

MCP provides protocol structures for tools, including names, input schemas, and tool invocation. It is an interoperability layer, not a complete capability test, sandbox, or release-quality framework by itself.

Source: [MCP documentation](https://modelcontextprotocol.io/docs)

### OpenTelemetry

OpenTelemetry GenAI semantic conventions provide shared concepts for model operations, tool names, usage, and related trace attributes. Conventions evolve, and providers do not emit identical or equally complete traces. Arche should retain raw traces, map known fields to a versioned internal model, and represent missing/unknown data explicitly.

Source: [OpenTelemetry GenAI semantic conventions](https://opentelemetry.io/docs/specs/semconv/gen-ai/)

## 2. Closest competitors and adjacent systems

| Project | Verified overlap | What Arche must investigate |
|---|---|---|
| NVIDIA SkillEvaluator | Agent-skill quality/security, harness checks, deduplication, live agent evaluation with/without skill, synthetic eval datasets, JSON/Markdown/SARIF outputs, GitHub/GitLab CI templates | Strength and limitations of process/argument/artifact contracts, reproducibility, cross-host support, telemetry handling, security boundaries, maturity/support |
| Alibaba skill-up | YAML `eval.yaml`/case format, Qoder/Claude Code/Codex/OpenCode/Qwen Code engines, rule/script/agent-judge grading, local/CI reports incl. JSON/JUnit/HTML, comparison/eval evolution | Isolation model, trace completeness, reliability, schema stability, capability/version/provenance features, user adoption and use cases |
| agent-skill-eval (community) | Agent-skill evaluation with multiple supported CLIs, isolated trials, verifier and measures such as success, cost/time, pass rates, positive/negative triggers | Project maturity, reliability, support, host compatibility, and differentiation beyond evaluation metrics |
| SkillConsole (community) | Skill workbench with versions/test suites/fixtures, agent sessions, tool calls, artifacts, costs, latency, comparisons | Current maintenance, actual technical depth, CI/API support, ecosystem adoption |
| Promptfoo | Prompt/agent evaluation, red teaming, MCP/agent test workflows, CI integration | Whether its general-purpose eval model already covers the target use case better |
| LangSmith | Tracing, dataset-based evaluation, agent testing, monitoring/deployment | Whether teams use it as an adequate substitute for capability-level release QA |
| Langfuse | Open-source LLM observability, datasets/experiments, evaluators/judges, trace-based workflows | Whether capabilities can be represented and tested without custom code, and what users consider missing |
| Host-native SDK evals | OpenAI Agents SDK and others may expose traces and evaluator hooks | How much host-provided testing/trace functionality removes the need for a standalone product |

### NVIDIA SkillEvaluator

This is direct competition, not a distant adjacent tool. Its official documentation describes three tiers: validation/harness check, semantic overlap/deduplication, and live agent evaluation. It provides CI gating and reports. Its official docs label the project community-supported/best effort with no SLA. Its Tier 1 has keyless/static options; Tier 3 requires provider access and a sandbox (Docker by default) and can incur cost.

Sources:
- [NVIDIA SkillEvaluator docs](https://docs.nvidia.com/skills/skillevaluator)
- [CI integration](https://docs.nvidia.com/skills/skillevaluator/ci-integration)
- [GitHub repository](https://github.com/NVIDIA/SkillEvaluator)

### Alibaba skill-up

Also direct competition. The official site documents declarative YAML cases, multiple engines (Qoder CLI, Claude Code, Codex, OpenCode, Qwen Code), rule/script/agent-judge evaluation, JSON/JUnit/HTML output, and CI exit codes. It also describes an evolution workflow that diagnoses failures and repairs/expands eval cases.

Sources:
- [skill-up home](https://alibaba.github.io/skill-up/)
- [CLI reference](https://alibaba.github.io/skill-up/guide/cli-reference)
- [GitHub repository](https://github.com/alibaba/skill-up)

## 3. Candidate first host: Gemini CLI

Gemini CLI is separate from Antigravity CLI (`agy`). The project is an agent runtime that can load Agent Skills. Its telemetry documentation supports local file output and OpenTelemetry-style spans/events with data including tool call names/arguments/results, model identifiers, and token usage. Detailed traces are disabled by default and must be enabled; telemetry may include full prompts and outputs, so treat it as sensitive data.

The public GitHub releases page showed **v0.71.1** as latest on 24 November 2026, with a v0.72.0 preview also listed. Pin a tested version rather than following preview builds.

Sources:
- [Gemini CLI releases](https://github.com/google-gemini/gemini-cli/releases)
- [Agent Skills in Gemini CLI](https://geminicli.com/docs/cli/skills/)
- [Telemetry and OpenTelemetry](https://geminicli.com/docs/cli/telemetry/)

### Why it is promising

- Standard Agent Skills discovery/activation.
- Local telemetry can provide host events useful to assert activation/tool use and efficiency.
- Familiar local CLI workflow can potentially run in CI.

### What must be proven before choosing it

- Non-interactive headless behavior and auth in CI.
- Whether skill activation state is visible reliably (not inferred from a missing tool call).
- Whether traces consistently include enough tool arguments/results and output references.
- Whether run events can be correlated to case IDs and isolated workspaces.
- Whether detailed telemetry can avoid storing secrets or private prompt content.
- Whether its supported host workflow matters to the target Arche user segment.

## 4. Initial Arche differentiation hypotheses

Do not state these as features that competitors lack until a matrix proves it:

1. **Capability bundle contract:** package instructions, tools/MCP server schemas, scripts/dependencies, permissions, and expected artifacts as one testable versioned unit.
2. **Process assertions:** validate which tool, with what arguments, in which sequence, under which permission/network policy—not only final text or overall pass/fail.
3. **Artifact assertions:** validate files, schemas, build outputs, deployment artifacts, and state changes against deterministic contracts.
4. **Evidence provenance:** retain source trace, normalized trace, test spec version, capability digest, host/runtime/model versions, grader version, and artifact digests.
5. **Cross-host compatibility matrix:** compare behavior across host adapters and versions while explicitly representing telemetry gaps.
6. **Reproducible safe execution:** make isolation and policy controls part of the test definition and report, not an afterthought.

Every hypothesis should be compared against actual competitor functionality, not only marketing pages.

## 5. Research experiment plan

Take one representative capability (`deploy-python-service`) and create a scenario suite. Run it through:

- NVIDIA SkillEvaluator (static validation and live eval where set up);
- Alibaba skill-up (one or more supported engines);
- promptfoo or another general agent-eval platform;
- a small custom prototype only if the first tools reveal specific missing capability.

Compare setup time, supported host behavior, trace richness, assertions, repeatability, failure explanations, CI reliability, isolation, and cost. Do not build Arche functionality that an existing open tool already does adequately unless we have a clear user reason to provide a better integrated workflow.

## 6. Product strategy conclusion

The category has active open-source development. The original “YAML-driven skill testing CLI with CI” statement is not enough to justify building a company. Continue with Arche as the working product direction, but treat Phase 1 as a genuine validation gate. A pivot to a narrower capability-contract/MCP-server release quality tool, an execution-evidence/provenance layer, or another specific gap may be warranted if user research supports it.
