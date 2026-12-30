# Dependency-aware logistical planning

MOCHI's existing task planner and DAG scheduler can now be used in ordinary local chat. This is a deterministic scheduling heuristic, not a learned logistics model or a route optimizer. It does not invoke tools, place orders, drive vehicles, spend money, or make external commitments. It keeps the existing owner-scoped workspace and records the operator's observations as evidence; only an existing independent-review workflow can verify model-backed results.

## Example

1. `Plan: Meal prep = Set table; Check pantry; Prepare food; Serve`
2. `Dependencies in Meal prep: 3 <- 2; 4 <- 1,3` declares step 3 needs 2, and 4 needs both 1 and 3. You may update the listed prerequisites (or use `2 <- none`) only while every step is pending in the draft. Circular, duplicate, self or unknown step links are rejected before writing.
3. `Ready steps in Meal prep` shows ready, running, blocked and waiting work, including the prerequisite numbers. The longest remaining downstream chain, measured in **step count**, ranks ready work first; the stable numbered plan order breaks ties. It does not estimate time, distance, cost, resources, urgency or probability.
4. `Start step 2 in Meal prep` records that the owner has begun that ready task. `Done 2 in Meal prep: confirmed pantry inventory` records the owner's observed outcome. Starting/finishing does not run any action. Steps with model execution history still require existing valid independent verification.
5. `Blocked 3 in Meal prep: missing ingredient` records a reason for an in-progress task. Other ready work remains available. `Retry step 3 in Meal prep: ingredient obtained and checked` is an explicit authorized review returning the blocked task to pending, not an automatic retry. `Revise step 3 in Meal prep: new title` may change a pending task, but not its prerequisites or an executed model-backed task's scope. Start it again when ready.
6. `Pause plan Meal prep` prevents new starts and completion updates in the dependency-controlled plan; `Resume plan Meal prep` preserves all statuses. `Next step`, `Show plans`, the greeting and handoff use the same graph readiness rules.

Simple checklist plans still accept the older `Done N` shorthand without dependency or evidence requirements. Explicit dependency plans freeze graph structure and step numbering once work begins or the plan is paused. Completed tasks cannot reopen; create a new plan for altered work. Corrupt older graph states (e.g. a completed dependent with unfinished prerequisites) are rejected for scheduling rather than silently treated as satisfied. Operator-approved failure reviews are also required for explicitly orchestrated blocks even when no dependencies were declared.

All processing is local. The schedule is based on the current saved plan, not monitored real-world progress.

## Task verification to owner memory and chat

The existing local owner panel exposes completed task reviews through
`Task reviews` (task IDs and recorded status), `Task review PLAN:STEP` (current
review evidence check), `Task remember PLAN:STEP HASH` (explicit exact reference
save), and `Task recall PLAN:STEP` (resolve that saved reference again).
The review must pass the existing `load_verified_task` checks, bind the
latest execution to the current task definition, and match the latest review
history. Basic operator-reported task completion remains distinct from
independent result verification.

Memory stores only a hidden owner-approved reference (task, review, execution,
scope and review digest), never model output or reviewed claim/evidence text.
Normal reasoning/recall does not treat that reference as a fact. The chat
panel revalidates source evidence and an exact digest for every reference save
or recall; a failed, unknown, changed or inaccessible task cannot become a
verified memory. A new verification requires a new explicit save. No access
to another agent's workspace, new authority, skill approval, network call,
or model training follows from the command. Strict consent requires a separate
authorized host flow; the chat panel cannot bypass it.
