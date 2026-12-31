"""The repair budget is derived from the exact verified ledger snapshot."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from mochi.rehabilitation import RehabilitationManager

class RehabSnapshotBinding(unittest.TestCase):
    def test_one_verified_read_preserves_status_and_original_bytes(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"rehab.json"
            manager=RehabilitationManager(path)
            case=manager.open_case("fixture-agent",source="synthetic")
            cid=case["case_id"]
            baseline=manager.repair_attempt_status(cid)
            before=path.read_bytes()
            first=manager._load()
            corrupt=copy.deepcopy(first)
            corrupt["events"].append({"case_id":cid,"kind":"validation_recorded",
                        "details":{"passed":False,"candidate_sha256":"f"*64}})
            with patch.object(manager,"_load",side_effect=[first,corrupt]) as loads:
                self.assertEqual(manager.repair_attempt_status(cid),baseline)
                self.assertEqual(loads.call_count,1)
            self.assertEqual(path.read_bytes(),before)
            with patch.object(manager,"_load",return_value=corrupt):
                with self.assertRaisesRegex(ValueError,"audit integrity"):
                    manager.repair_attempt_status(cid)
            self.assertTrue(manager.verify_audit()["valid"])
