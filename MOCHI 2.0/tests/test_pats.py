import unittest
from types import SimpleNamespace

from mochi_model import pats


class PatTests(unittest.TestCase):
    def test_friendly_pats_are_noted_and_other_taps_are_not(self):
        app = SimpleNamespace(context_sources=[])
        self.assertEqual(pats.handle(app, "a", "Did I pat you?"), "Not since I started.")
        self.assertFalse(pats.record(app, "a", "upper-chest"))
        self.assertFalse(hasattr(app, "pats"))
        self.assertTrue(pats.record(app, "a", "head"))
        pats.record(app, "a", "head")
        self.assertEqual(pats.handle(app, "a", "did I pat you?"), "Yes: my head 2 times since I started.")
        self.assertIn("my head 2 times", app.context_sources[0]("a", "hi")[0])
        self.assertEqual(app.context_sources[0]("someone else", "hi"), [])
