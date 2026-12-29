"""Separate offline acceptance scorecard for local retrieval and planning.

Synthetic data, disposable runtime, and a deliberately non-answering model.
A passing check is application capability, never evidence of learned weights.
"""
from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, panel, talk
from run import build_runtime


class NoNativeAnswer:
    def generate(self, *, system_prompt, message):
        return talk.UNKNOWN


def evaluate_app():
    checks = {}
    with tempfile.TemporaryDirectory(prefix="mochi-app-score-") as tmp, \
            patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK": "1", "MOCHI_BRAIN": "", "MOCHI_OLLAMA_MODEL": ""}), \
            patch.object(brain, "_call", side_effect=AssertionError("Network not allowed")) as network, \
            patch.object(talk, "STATES", {}):
        app = MochiApplication(build_runtime(Path(tmp)))
        app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"},
                          adapter=brain.BrainAdapter(NoNativeAnswer()), consent=True,
                          operator_authorized=True, declared_capabilities=["text_generation"])

        def ask(question):
            return talk.respond(app, "mochi-local", question, session_id="offline-score")["text"]

        def command(question):
            return panel.handle(app, "mochi-local", question)

        app.remember("mochi-local", "The copper telescope lens was replaced yesterday.",
                     category="note", source="owner")
        app.remember("mochi-local", "The copper telescope lens was not replaced yesterday.",
                     category="note", source="owner")
        app.remember("mochi-local", "The copper telescope lens is stolen.",
                     category="superseded", source="owner")
        app.runtime.memory.remember("Copper telescope lens belongs to another owner.",
                                    agent_id="other", category="note")
        recall = ask("Recall: copper telescope lens")
        checks["source_attributed_recall"] = "replaced yesterday" in recall and "Owner note" in recall
        checks["conflicting_records_not_resolved"] = "not replaced yesterday" in recall and "not a new verified conclusion" in recall
        checks["excludes_superseded_and_other_owner"] = "stolen" not in recall and "another owner" not in recall
        checks["absent_evidence_abstention"] = "No sufficiently relevant" in ask("Recall: unrelated flamingo")
        command("Skill: maintain telescope: inspect lens; clean gently; record result")
        before = ask("help me plan maintain telescope")
        checks["unapproved_skill_not_reused"] = "Reusing approved local skill" not in before
        review = re.search(r"^\- ([a-f0-9]{12}):", command("review"), re.M)
        if review:
            command("approve review " + review.group(1))
        plan = ask("help me plan maintain telescope")
        checks["reviewed_skill_planning"] = "Reusing approved local skill" in plan and "inspect lens" in plan
        checks["plan_requires_explicit_save"] = not app.list_plans("mochi-local")
        checks["owner_can_save_plan"] = "Saved" in ask("save plan") and len(app.list_plans("mochi-local")) == 1
        checks["no_ollama_requests"] = not network.called
    return {"kind": "application_acceptance_synthetic_no_native_model",
            "passed": sum(checks.values()), "total": len(checks), "checks": checks}


if __name__ == "__main__":
    result = evaluate_app()
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] == result["total"] else 1)
