"""Run matched synthetic review selection against a fresh disposable archive.

Run --initialize once in a new fixture directory, then reuse the same fixture
read-only with --runtime pointing at each revision's MOCHI 2.0 directory.
No owner data, providers, model calls, or learned facts are used.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--runtime", type=Path, default=Path(__file__).resolve().parents[1])
parser.add_argument("--fixture", type=Path, required=True)
parser.add_argument("--initialize", action="store_true")
parser.add_argument("--rounds", type=int, default=20)
args = parser.parse_args()
if not 1 <= args.rounds <= 100:
    parser.error("rounds must be between 1 and 100")
if args.initialize and args.fixture.exists() and any(args.fixture.iterdir()):
    parser.error("initialize requires an empty disposable directory")
if not args.initialize and not (args.fixture / ".synthetic-review-fixture").is_file():
    parser.error("initialize a disposable synthetic fixture first")
sys.path.insert(0, str(args.runtime.resolve()))
from mochi.application import MochiApplication
from mochi_model import brain
from run import build_runtime

app = MochiApplication(build_runtime(args.fixture))
conf = app.knowledge_confidence
def admit(statement, slug, content=None):
    observation = app.knowledge_ledger.ingest(
        source_url=f"https://{slug}.fixture.example/report", content=content or statement
    )["observation"]
    app.review_evidence(observation["observation_id"], "accept_for_reference",
                        reason="Synthetic benchmark", operator_authorized=True)
    proposal = app.create_learning_proposal(observation["observation_id"], statement,
                        rationale="Synthetic benchmark", operator_authorized=True)
    app.decide_learning_proposal(proposal["proposal_id"], "approve_for_manual_use",
                                  reason="Synthetic benchmark", operator_authorized=True)
    app.admit_learning_proposal(proposal["proposal_id"], operator_authorized=True)

if args.initialize:
    admit("The cobalt workshop valve is open.", "open")
    admit("The cobalt workshop valve is closed.", "closed")
    admit("The cobalt workshop valve is open.", "copy")
    admit("The amber orchard gate is locked.", "gate")
    for i in range(72):
        admit(f"The museum ceramic exhibit number {i} is catalogued.", f"museum-{i}")
    (args.fixture / ".synthetic-review-fixture").write_text("Synthetic fixture only.\n", encoding="utf-8")
    print(json.dumps({"initialized": 76}))
    raise SystemExit(0)

def archive():
    return {str(p.relative_to(args.fixture)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in args.fixture.rglob("*") if p.is_file()}

queries = [
    ("According to my reviewed sources, describe the cobalt workshop valve.", 3000),
    ("According to my reviewed sources, describe the amber orchard gate.", 3000),
    ("What do the museum ceramic exhibits contain?", 3000),
    ("How do rainbows form?", 3000),
]
before = archive()
def workload():
    return [brain.select_review_context(app, question, [], budget)
            for question, budget in queries]

with patch.object(brain, "ask", side_effect=AssertionError("No model calls")):
    with patch.object(conf, "_assess_claim", wraps=conf._assess_claim) as assessed, \
         patch.object(conf, "_evidence", wraps=conf._evidence) as validated:
        counts = []
        for question, budget in queries:
            assessed.reset_mock()
            validated.reset_mock()
            brain.select_review_context(app, question, [], budget)
            counts.append({"target_assessments": assessed.call_count, "provenance_checks": validated.call_count})
    warm = workload()
    wall = time.perf_counter_ns()
    cpu = time.process_time_ns()
    results = [workload() for _ in range(args.rounds)]
    cpu_ms = (time.process_time_ns() - cpu) / 1e6
    wall_ms = (time.perf_counter_ns() - wall) / 1e6
assert all(rows == warm for rows in results), "Output drift"
after = archive()
assert before == after, "Archive bytes changed"
print(json.dumps({
    "claims": len(conf.reconciliation.list_claims()), "queries": args.rounds * len(queries),
    "counts_per_round": counts, "wall_ms": round(wall_ms, 3), "cpu_ms": round(cpu_ms, 3),
    "output_sha256": hashlib.sha256(json.dumps(results, ensure_ascii=False).encode()).hexdigest(),
    "archive_files": len(before), "archive_unchanged": before == after, "provider_calls": 0,
}, indent=2))
