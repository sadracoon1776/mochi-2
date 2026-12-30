"""Only an unambiguous parser-confirmed colon may be proposed automatically."""
import ast
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.core import LessonLedger
from mochi.rehab_pipeline import RehabilitationPipeline
from mochi.rehab_workspace import RehabilitationWorkspace
from mochi.rehabilitation import RehabilitationManager


class LocalColonSuggestionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manager = RehabilitationManager(self.root / "cases.json")
        self.lab = RehabilitationWorkspace(self.root / "labs")
        self.lessons = LessonLedger(self.root / "lessons.json")
        self.pipeline = RehabilitationPipeline(self.manager, self.lab, self.lessons)
        self.cid = self.manager.open_case("fixture", source="synthetic")["case_id"]
        self.manager.transition(self.cid, "rehabilitation", operator_authorized=True, evidence="Fixture review.")

    def stage(self, name, raw):
        folder = self.root / name
        folder.mkdir()
        (folder / "bug.py").write_bytes(raw)
        (folder / "unrelated.py").write_text("value = 1\n", encoding="utf-8")
        wid = self.pipeline.stage(folder, self.cid, operator_authorized=True)["workspace"]["workspace_id"]
        return wid, folder

    def test_one_byte_suggestion_preserves_source_and_restart(self):
        for n, (raw, fixed) in enumerate((
            (b"def f()\n    return 1\n", b"def f():\n    return 1\n"),
            (b"async def f()\r\n    return 1\r\n", b"async def f():\r\n    return 1\r\n"),
            (b"class Thing\n    pass\n", b"class Thing:\n    pass\n"),
        )):
            wid, source = self.stage(f"test{n}", raw)
            with self.assertRaisesRegex(ValueError, "Lab inspect"):
                self.pipeline.suggest_missing_colon(wid, "bug.py", operator_authorized=True)
            self.pipeline.inspect(wid, operator_authorized=True)
            with self.assertRaises(PermissionError):
                self.pipeline.suggest_missing_colon(wid, "bug.py", operator_authorized=False)
            result = self.pipeline.suggest_missing_colon(wid, "bug.py", operator_authorized=True)
            edit = result["workspace_repair"]
            self.assertEqual(edit["status"], "proposed")
            self.assertEqual(result["generation_provenance"]["generator_id"], "local_missing_header_colon_v1")
            self.assertEqual(result["generation_provenance"]["change"], "insert_one_ascii_colon")
            # New instances represent a fresh process reading persisted state.
            restarted = RehabilitationWorkspace(self.lab.root)
            manifest, folder = restarted._load(wid)
            self.assertEqual((source / "bug.py").read_bytes(), raw)
            self.assertEqual((folder / "original" / "bug.py").read_bytes(), raw)
            self.assertEqual((folder / "candidate" / "bug.py").read_bytes(), fixed)
            self.assertEqual(len(fixed), len(raw) + 1)
            ast.parse(fixed.decode())
            self.assertIsNone(manifest["validation"])
            self.assertEqual(manifest["repairs"][0]["status"], "proposed")
            with patch("mochi.rehab_workspace._bounded_process") as run:
                with self.assertRaises(PermissionError):
                    self.pipeline.validate(wid, operator_authorized=True)
                run.assert_not_called()
            with self.assertRaises(PermissionError):
                self.pipeline.reintegrate(wid, operator_authorized=True, evidence="Not yet tested.")
            self.assertEqual(self.lessons.list(), [])
            self.assertTrue(self.manager.verify_audit()["valid"])
            with self.assertRaisesRegex(ValueError, "already has"):
                self.pipeline.suggest_missing_colon(wid, "bug.py", operator_authorized=True)

    def test_unsupported_or_unrelated_path_never_changes_candidate(self):
        inputs = [
            b"if True\n    pass\n", b"def f(\n    pass\n", b"def f() # comment\n    pass\n",
            b"def f()\n    pass\ndef g()\n    pass\n", b"def f(\n    x\n)\n    pass\n",
            b"def f()\n", b"def f():\n    pass\n",
        ]
        for n, raw in enumerate(inputs):
            with self.subTest(raw=raw):
                wid, _ = self.stage(f"unsupported{n}", raw)
                self.pipeline.inspect(wid, operator_authorized=True)
                manifest, folder = self.lab._load(wid)
                before = (folder / "workspace.json").read_bytes()
                for path in ["bug.py", "unrelated.py", "../bug.py", "absent.py"]:
                    with self.assertRaises((ValueError, KeyError)):
                        self.pipeline.suggest_missing_colon(wid, path, operator_authorized=True)
                self.assertEqual((folder / "workspace.json").read_bytes(), before)
                self.assertEqual((folder / "candidate" / "bug.py").read_bytes(), raw)

    def test_validation_lock_prevents_suggestion(self):
        wid, _ = self.stage("locked", b"def f()\n    pass\n")
        self.pipeline.inspect(wid, operator_authorized=True)
        _, folder = self.lab._load(wid)
        (folder / "validation.lock").write_text("fixture")
        with self.assertRaisesRegex(PermissionError, "locked"):
            self.pipeline.suggest_missing_colon(wid, "bug.py", operator_authorized=True)
        self.assertEqual(self.lab._load(wid)[0]["repairs"], [])

    def test_unrelated_existing_repair_is_not_superseded(self):
        wid, _ = self.stage("untouched", b"def f()\n    pass\n")
        self.pipeline.inspect(wid, operator_authorized=True)
        previous = self.pipeline.propose_repair(wid, "unrelated.py", "value = 2\n",
                                               description="Independent fixture edit", operator_authorized=True)
        self.pipeline.suggest_missing_colon(wid, "bug.py", operator_authorized=True)
        manifest, folder = self.lab._load(wid)
        self.assertEqual(manifest["repairs"][0], previous["workspace_repair"])
        self.assertEqual(manifest["repairs"][1]["status"], "proposed")
        self.assertEqual((folder / "candidate" / "unrelated.py").read_text(), "value = 2\n")
