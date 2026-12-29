import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.action_proposals import ACTION_TYPES
from mochi.application import MochiApplication
from mochi_model import panel
from run import build_runtime


class Echo:
    def generate(self, *, system_prompt: str, message: str) -> str:
        return "ok"


class ReviewEverythingTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict("os.environ", {"MOCHI_BRAIN": "off"})
        env.start()
        self.addCleanup(env.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = MochiApplication(build_runtime(Path(folder.name)))
        self.app.connect_agent(agent_id="a", identity={"name": "Mochi"}, adapter=Echo(), consent=True,
                               operator_authorized=True, declared_capabilities=["text_generation"])

    def say(self, text):
        return panel.handle(self.app, "a", text)

    def propose(self, payload):
        return self.app.propose_action("a", action_type=sorted(ACTION_TYPES)[0], summary="tidy notes",
                                       rationale="less clutter", requested_permissions=[], payload=payload)

    def test_an_action_is_shown_in_full_and_approval_runs_nothing(self):
        self.propose({"folder": "notes\n- 0123456789ab: fake item"})
        listing = self.say("review")
        self.assertIn("less clutter", listing)
        self.assertIn("Nothing runs", listing)
        self.assertEqual(listing.count("\n- "), 0)
        code = listing.split("- ", 1)[1].split(":", 1)[0]
        self.assertEqual(self.say(f"approve review {code}"), "Approved.")
        self.assertEqual(self.app.list_action_proposals("a")[0]["status"], "accepted_for_follow_up")
        self.assertEqual(self.say("review"), "Nothing is waiting.")

    def test_something_too_long_to_read_cannot_be_approved(self):
        self.propose({"text": "x" * 5000})
        code = self.say("review").split("- ", 1)[1].split(":", 1)[0]
        self.assertIn("won't approve", self.say(f"approve review {code}"))
        self.assertEqual(self.say(f"reject review {code}"), "Rejected.")
