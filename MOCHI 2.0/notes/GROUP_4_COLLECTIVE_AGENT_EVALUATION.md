# Group 4: Collective Agent Evaluation

## Purpose

MOCHI needs measurable evidence about agent performance without turning identity,
confidence, or self-reported success into trust. The evaluation engine reports
transparent metrics from each agent's owner-scoped workspace.

## Evidence rules

- A completed task contributes to verified outcomes only when
  `load_verified_task` independently validates its passed review, reviewer
  registration/authentication metadata, evidence references, and linked model
  execution where applicable.
- Completed tasks that fail verification are counted separately and never
  promoted into verified successes.
- Blocked tasks remain distinct from verified task failures.
- Provider execution outcomes are reported separately from independently
  verified task outcomes. A provider saying "succeeded" is not proof that its
  task result was correct.
- Agent workspaces are evaluated independently. The collective report
  aggregates counts but does not copy private task content between agents.

## Reported measurements

- Independently verified task count and confidence band.
- Verified claims, criteria, and registered evidence reference counts.
- Distinct reviewers and reviewer outcome concentration.
- Recorded provider execution success/failure/interruption counts and rate.
- Completed-but-unverified and blocked task counts.

There is intentionally no opaque global trust score. A small sample remains
labelled insufficient evidence. Reviewer concentration is a governance signal,
not proof of collusion or misconduct.

## Circuit-breaker advice

The optional circuit-breaker assessment looks for a configurable consecutive
run of failed terminal provider executions (default: three). It can recommend
operator review. It cannot disable an agent, stop an adapter, retry a task,
change model routing, or alter capabilities.

## Explicit limitations

- This first version evaluates one agent's private workspace at a time.
- Cross-agent collusion and correlated-failure detection are explicitly
  unassessed; the engine does not infer intent from similar outcomes.
- Provider execution status records are operational telemetry, not a substitute
  for independent result verification.
- The caller must supply the correct owner-scoped workspace mapping. The engine
  rejects a workspace whose owner identity does not match the requested agent.
- Evaluation is advisory. Any circuit-breaker action remains an operator/host
  decision outside this module.

## Usage

```python
from mochi.agent_evaluation import AgentEvaluationEngine

engine = AgentEvaluationEngine()
report = engine.evaluate_collective({
    "agent-a": agent_a_workspace,
    "agent-b": agent_b_workspace,
})
advice = engine.circuit_breaker_advice("agent-a", agent_a_workspace)
```

The host must obtain each workspace through its existing authorization boundary;
do not expose a caller-controlled mapping that can grant cross-agent access.
