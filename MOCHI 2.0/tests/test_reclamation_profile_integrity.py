"""Graft profiles are references only and cannot survive altered source bytes."""
import hashlib
import unittest
import test_rehab_workflow as fixture

class ReclamationProfileIntegrity(unittest.TestCase):
    def test_post_validation_drift_blocks_profile_and_exchange(self):
        lab=fixture.IterativeRehabTests()
        lab.setUp()
        self.addCleanup(lab.doCleanups)
        profile=lab._prepare_disposable_profile()
        _,folder=lab.lab._load(lab.wid)
        candidate=folder/"candidate"/"agent.py"
        original=folder/"original"/"agent.py"
        valid=candidate.read_bytes()
        original_bytes=original.read_bytes()
        ledger=lab.pipeline.manager.path.read_bytes()
        candidate.write_text("value = 99\n")
        with self.assertRaises((ValueError,PermissionError)):
            lab.pipeline.collective_profile(lab.wid,operator_authorized=True)
        with self.assertRaises((ValueError,PermissionError)):
            lab.pipeline.request_code_exchange(lab.wid,"agent.py",
                expected_sha256=hashlib.sha256(valid).hexdigest(),
                reason="synthetic stale profile",operator_authorized=True)
        self.assertEqual(lab.pipeline.manager.path.read_bytes(),ledger)
        self.assertEqual(original.read_bytes(),original_bytes)
        candidate.write_bytes(valid)
        self.assertEqual(lab.pipeline.collective_profile(lab.wid,operator_authorized=True),profile)
        self.assertEqual(profile["granted_capabilities"],[])
        self.assertIs(profile["runtime_connected"],False)
