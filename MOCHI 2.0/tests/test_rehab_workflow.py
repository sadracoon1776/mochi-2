"""Rehabilitation must keep its evidence valid during iterative repairs."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.core import LessonLedger
from mochi.rehab_pipeline import RehabilitationPipeline
from mochi.rehab_workspace import RehabilitationWorkspace, _event, _tree_digest
from mochi.rehabilitation import RehabilitationManager


class IterativeRehabTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        source = self.root / "source"
        source.mkdir()
        (source / "agent.py").write_text("value = 1\n", encoding="utf-8")
        manager = RehabilitationManager(self.root / "cases.json")
        self.case = manager.open_case("test-agent", source="test")
        self.cid = self.case["case_id"]
        manager.transition(self.cid, "rehabilitation", operator_authorized=True, evidence="operator review")
        self.lab = RehabilitationWorkspace(self.root / "labs")
        self.pipeline = RehabilitationPipeline(manager, self.lab, LessonLedger(self.root / "lessons.json"))
        self.wid = self.pipeline.stage(source, self.cid, operator_authorized=True)["workspace"]["workspace_id"]

    def test_after_failed_validation_next_repair_invalidates_old_report(self):
        # Record synthetic evidence, not a real run of candidate code.
        manifest, folder = self.lab._load(self.wid)
        result = {"passed": False, "candidate_tree_sha256": _tree_digest(manifest["files"]),
                  "error": "synthetic_failure", "approved_repair_ids": []}
        manifest["validation"] = result
        _event(manifest, "candidate_validation_completed", result)
        self.lab._save(manifest, folder)
        proposed = self.pipeline.propose_repair(self.wid, "agent.py", "value = 2\n",
                                                description="reviewed change", operator_authorized=True)
        self.assertIsNone(self.lab._load(self.wid)[0]["validation"])
        edit = proposed["workspace_repair"]
        self.pipeline.approve_repair(self.wid, edit["repair_id"],
                                     approval_reason="reviewed", operator_authorized=True)
        self.assertIsNone(self.lab._load(self.wid)[0]["validation"])

    def test_unrecorded_files_are_not_silently_ignored_in_candidate(self):
        _, folder = self.lab._load(self.wid)
        (folder / "candidate" / ".env").write_text("test", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unrecorded files"):
            self.lab._load(self.wid)

    def test_empty_smoke_suite_does_not_pass(self):
        import subprocess
        import sys
        from mochi.rehab_workspace import TEST_RUNNER
        with tempfile.TemporaryDirectory() as directory:
            code = TEST_RUNNER.replace("/workspace", directory.replace("\\", "/"))
            result = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True)
            self.assertNotEqual(result.returncode, 0)

    def test_validation_preflight_failure_recovers_case_state(self):
        with patch.object(self.lab, "validate_docker", side_effect=ValueError("preflight")):
            with self.assertRaisesRegex(ValueError, "preflight"):
                self.pipeline.validate(self.wid, operator_authorized=True)
        self.assertEqual(self.pipeline.manager.list_cases()[0]["state"], "rehabilitation")

    def test_oversized_diff_and_noop_do_not_modify_candidate(self):
        for text in ("value = 1\n", "x = '" + "a" * 100_001 + "'\n"):
            with self.assertRaisesRegex(ValueError, "diff limit"):
                self.pipeline.propose_repair(self.wid, "agent.py", text,
                                             description="test", operator_authorized=True)
        manifest, folder = self.lab._load(self.wid)
        self.assertEqual(manifest["repairs"], [])
        self.assertEqual((folder / "candidate" / "agent.py").read_text(encoding="utf-8"), "value = 1\n")


if __name__ == "__main__":
    unittest.main()
