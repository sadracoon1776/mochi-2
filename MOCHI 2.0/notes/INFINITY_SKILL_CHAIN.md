# Infinity Chess execution loop — approved skill chain

Base: Lab `69fc4c709a9162e9a87cab7a8852c965eb90016b`,
tree `17d8e377c1f9e166e158ea3286f276b19d0a1484`. Stage separately until
the preceding exact candidate completes all applicable hosted gates.

This slice connects the existing owner-approved skill registry and
dependency scheduler to a bounded read-only execution plan. The input
goal explicitly names two to four approved procedures. Each must resolve
to one current, supported version and the existing list-only operations.
A maximum of 16 steps run in topological order. The typed list remains
the same logical data across formatting operations; the final format
is displayed. Every step independently checks content preservation,
stable case-insensitive ordering, exact deduplication, reversal or
formatting as appropriate. The existing transform is attempted first;
a wrong or failed pure transform can run one typed alternate.
Permission failure is not retryable. An invalid alternate stops all
dependent steps and withholds the final result.

Receipts are current-turn data, not hidden reasoning or a persistent
task log. Completed steps remain in the ephemeral plan during recovery,
without repeating prior work. Approval and source support are rechecked
before each step and again before publication. Existing manual task,
skill review, provider budgets, identity, memory, and operator authorization
are unchanged. No tool, arbitrary code, filesystem mutation, model, network,
or automatic durable learning is available from this chain.

## Test evidence

Nine chain tests cover actual panel-first HTTP execution, correct outputs
from six separately authored list examples, two real approved procedures,
no session/owner-data writes, foreign/strict and protected content, retired
and mid-task-revoked approvals, independent verification, and injected
failure at each of five dependency positions. All five single-fault
fixtures recovered the result with one alternate and no duplicated
completed step. All five double-fault fixtures withheld the result and
stopped before downstream work. These faults are deliberate test fixtures,
not observed production failures.

Focused surrounding suites: nine chain, six original skill, four native
text task, eight first-slice execution, 64 task, nine runtime-export tests
(total 100). An actual canonical browser smoke scenario was added for
approval and chat execution; the environment lacks the Chromium binary,
and prior replacement download returned 403. Hosted browser/platform
gates remain mandatory.

## Next
Connect durable task checkpoints and explicit reviewed skill proposal
receipts using existing governed task and review APIs. Do not let model
output grant permission or automatically retry actions with unknown effects.
