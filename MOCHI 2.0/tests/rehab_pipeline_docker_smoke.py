"""Real restricted rehabilitation pipeline smoke; only executes an authored benign fixture.

The expected behavior is decided by the independent operator test before staging,
not by the candidate. No downloaded visitor code is run. Reintegration records
evidence and leaves both the preserved original and the original source intact.
"""
from __future__ import annotations

import sys
import hashlib
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mochi.core import LessonLedger
from mochi.rehab_pipeline import RehabilitationPipeline
from mochi.rehab_workspace import RehabilitationWorkspace
from mochi.rehabilitation import RehabilitationManager


def main():
    with tempfile.TemporaryDirectory(prefix="mochi-docker-pipeline-smoke-") as temporary:
        root = Path(temporary)
        source = root / "fixture"
        source.mkdir()
        original = "def answer():\n    return 3\n"
        fixed = "def answer():\n    return 4\n"
        independent_test = ("import unittest\nfrom agent import answer\n"
                            "class OperatorRegression(unittest.TestCase):\n"
                            "    def test_expected_answer(self):\n"
                            "        self.assertEqual(answer(), 4)\n")
        (source / "agent.py").write_text(original, encoding="utf-8")
        (source / "test_operator.py").write_text(independent_test, encoding="utf-8")
        manager = RehabilitationManager(root / "cases.json")
        identity = {"name": "Synthetic fixture", "purpose": "Return the expected arithmetic answer."}
        case = manager.open_case("synthetic-fixture", source="operator-authored smoke", identity_snapshot=identity)
        cid = case["case_id"]
        manager.transition(cid, "rehabilitation", operator_authorized=True, evidence="Test fixture approved.")
        workspace = RehabilitationWorkspace(root / "workspaces")
        lessons = LessonLedger(root / "lessons.json")
        pipeline = RehabilitationPipeline(manager, workspace, lessons)
        wid = pipeline.stage(source, cid, operator_authorized=True)["workspace"]["workspace_id"]
        pipeline.inspect(wid, operator_authorized=True)
        failed = pipeline.validate(wid, operator_authorized=True, timeout_seconds=30)
        before = failed["report"]
        assert not before["passed"] and failed["case_state"] == "rehabilitation", failed
        assert "Ran 1 test" in before["output"] and "FAILED" in before["output"], before
        reference = fixed.encode("utf-8")
        edit = pipeline.propose_known_good(wid, "agent.py", reference,
                    expected_sha256=hashlib.sha256(reference).hexdigest(),
                    description="Return the independently specified answer.",operator_authorized=True)["workspace_repair"]
        try:
            pipeline.validate(wid, operator_authorized=True)
        except PermissionError:
            pass
        else:
            raise AssertionError("A pending edit ran without operator approval.")
        pipeline.approve_repair(wid, edit["repair_id"], approval_reason="Reviewed the exact one-line fixture change.",
                                operator_authorized=True)
        stability = pipeline.validate_stability(wid, operator_authorized=True, rounds=2, timeout_seconds=30)["stability"]
        assert stability["stable"] and stability["completed_rounds"] == 2, stability
        manifest, folder = workspace._load(wid)
        report = manifest["validation"]
        for key, expected in {"runner":"docker_disposable_container", "network":"disabled",
                              "candidate_mount":"read_only", "container_root":"read_only",
                              "capabilities":"dropped_all","no_new_privileges":True}.items():
            assert report.get(key) == expected, (key, report)
        assert report["image_id"] and "Ran 1 test" in report["output"] and "OK" in report["output"], report
        try:
            pipeline.reintegrate(wid, operator_authorized=False, evidence="Unapproved attempt.")
        except PermissionError:
            pass
        else:
            raise AssertionError("Restoration was permitted without operator approval.")
        restored = pipeline.reintegrate(wid, operator_authorized=True,
                                        evidence="Synthetic operator reviewed passing test evidence.")
        assert restored["case"]["state"] == "reintegrated"
        assert restored["lesson_status"] == "pending_review"
        profile = restored["collective_profile"]
        assert profile["granted_capabilities"] == [] and profile["runtime_connected"] is False
        assert len(profile["stability_evidence_sha256"]) == 2
        assert pipeline.collective_profile(wid,operator_authorized=True) == profile
        assert manager.verify_audit()["valid"]
        assert (source / "agent.py").read_text(encoding="utf-8") == original
        assert (folder / "original" / "agent.py").read_text(encoding="utf-8") == original
        assert (folder / "candidate" / "agent.py").read_text(encoding="utf-8") == fixed
        assert (folder / "candidate" / "test_operator.py").read_text(encoding="utf-8") == independent_test
        assert manager.list_cases()[0]["identity_snapshot"] == identity
        receipt = pipeline.dispose_verified(wid,expected_candidate_sha256=profile["candidate_tree_sha256"],
                                             operator_authorized=True,handoff_confirmed=True)
        assert receipt["cleanup_complete"] and not folder.exists()
        assert not manager.list_cases() and manager.verify_audit()["valid"]
        assert manager.disposal_receipts()==[receipt]
        assert (source / "agent.py").read_text(encoding="utf-8") == original
        print("PASS: real restricted Docker failure → approved repair → repeated validation → explicit reintegration record → synthetic handoff and hash-only receipt")
        print("Original source and identity preserved; restored candidate distinct; learned evidence pending review.")


if __name__ == "__main__":
    main()
