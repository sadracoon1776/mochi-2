import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mochi.personality import TemperamentProfile, AffectRegulator
from mochi.temporary_state import TemporaryState


class TemperamentTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.profile = TemperamentProfile(self.root / "temperament.json")

    def test_proposed_defaults_and_explicit_save(self):
        initial = self.profile.read()
        self.assertEqual(list(initial["traits"].values()), [95,95,90,100,85,95,90,90,100,90,85])
        self.assertEqual(list(initial["emotional"].values()), [80,85,95,90,90,65,95])
        self.assertEqual(initial["source"], "owner_proposed_defaults")
        changed = self.profile.defaults()
        changed["traits"]["curiosity"] = 30
        self.profile.save(changed)
        self.assertEqual(TemperamentProfile(self.profile.path).read()["traits"]["curiosity"], 30)
        self.assertEqual(self.profile.guidance("another-agent"), "")
        self.assertIn("curiosity=30", self.profile.guidance("mochi-local"))
        changed["traits"]["curiosity"] = True
        with self.assertRaises(ValueError):
            self.profile.save(changed)
        self.assertEqual(self.profile.read()["traits"]["curiosity"], 30)

    def test_invalid_file_reports_fallback_without_overwrite(self):
        self.profile.path.write_text("invalid")
        self.assertEqual(self.profile.read()["source"], "invalid_saved_profile_using_defaults")
        self.assertEqual(self.profile.path.read_text(), "invalid")

    def test_cues_weight_and_decay_without_suppressing_grief(self):
        clock = [0.0]
        values = self.profile.defaults()
        values["emotional"].update(sensitivity=40, persistence=0)
        self.profile.save(values)
        state = TemporaryState(SimpleNamespace(path=self.root / "memory.json"),
                               clock=lambda: clock[0], parameters=self.profile.parameters_for)
        self.assertEqual(state.observe("mochi-local", "I'm curious.")["curiosity"], .25)
        self.assertEqual(state.observe("someone-else", "I'm curious.")["curiosity"], .5)
        clock[0] = 60
        self.assertAlmostEqual(state.read("mochi-local")["curiosity"], .125)
        values["emotional"]["sensitivity"] = 0
        self.profile.save(values)
        self.assertEqual(state.observe("mochi-local", "my friend died")["grief"], .5)
        self.assertIn("Serious context overrides playfulness", self.profile.guidance("mochi-local", serious=True))

    def test_guardrails_remain_independent(self):
        context = {name: False for name in AffectRegulator.REQUIRED_SIGNALS}
        context["conflict_present"] = True
        response = AffectRegulator().regulate(context)
        self.assertFalse(response["permissions_changed"])
        self.assertFalse(response["reasoning_policy_changed"])
        self.assertFalse(response["identity_changed"])
