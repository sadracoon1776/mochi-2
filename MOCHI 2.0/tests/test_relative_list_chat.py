"""Integration gate: new proofs must reach Mochi's single outward chat path."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, offline_reasoning, talk
from run import build_runtime


class NoModel:
    def generate(self, **kwargs):
        raise AssertionError("Supported/insufficient local list proof must not invoke a provider")


class RelativeListChatTests(unittest.TestCase):
    def test_local_chat_proofs_and_no_memory_promotion(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(
            "os.environ", {"MOCHI_BRAIN": "off", "MOCHI_OFFLINE_LOCK": "1", "MOCHI_OLLAMA_MODEL": ""}
        ):
            app = MochiApplication(build_runtime(Path(td)))
            app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"},
                              adapter=brain.BrainAdapter(NoModel()), consent=True,
                              operator_authorized=True, declared_capabilities=["text_generation"])
            talk.STATES.clear()
            self.addCleanup(talk.STATES.clear)
            before = app.runtime.memory.records_for_agent("mochi-local")
            rows = [
                ("The ordered list is: maple, opal, quartz. Which item immediately precedes opal?", "maple", "supported"),
                ("A list contains red fox, blue jay, slate. Which item directly follows blue jay?", "slate", "supported"),
                ("The ordered list is: cedar, birch, fir. Which entry is at position 3?", "fir", "supported"),
                ("The ordered list is: jade, tin, jade, amber. Which item directly follows jade?", None, "insufficient"),
                ("A list contains pearl, silver, gold. Which item immediately precedes pearl?", None, "insufficient"),
                ("The ordered list is: amber, jade, ivory. Which item directly follows missing-label?", None, "insufficient"),
            ]
            for i, (prompt, answer, expected_status) in enumerate(rows):
                with self.subTest(prompt=prompt):
                    proof = offline_reasoning.solve(prompt)
                    self.assertIsNotNone(proof)
                    self.assertEqual(proof.status, expected_status)
                    response = talk.respond(app, "mochi-local", prompt, session_id=f"relative-list-{i}")
                    self.assertEqual(response["text"], answer if answer is not None else proof.render())
                    self.assertEqual(response["reasoning"]["source"], "local_deterministic")
                    self.assertEqual(response["reasoning"]["operation"], "sequence")
                    self.assertEqual(response["reasoning"]["status"], expected_status)
                    self.assertEqual(response["reasoning"]["evidence"], list(proof.evidence))
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"), before)
