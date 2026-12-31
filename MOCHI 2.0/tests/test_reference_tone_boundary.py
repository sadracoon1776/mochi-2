"""Reference mentions are not personal emotional-state reports."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mochi import temporary_state
from mochi.temporary_state import TemporaryState


class ReferenceToneBoundary(unittest.TestCase):
    def test_reference_only_is_read_only_and_preserves_prior_state(self):
        with tempfile.TemporaryDirectory() as root:
            now = [0.]
            state = TemporaryState(SimpleNamespace(path=Path(root) / "memory.json"),
                                   clock=lambda: now[0])
            original = state.observe("a", "I'm worried about tomorrow.")
            self.assertEqual(original, {"anxiety": .5})
            before = state.path.read_bytes()
            now[0] = 600
            words = ("frustration", "confused", "angry", "worried", "grief", "excited", "afraid", "anxious")
            questions = [f"{prefix}{word}{suffix}" for word in words for prefix,suffix in (
                ("Define ", "."), ("What does the word ", " mean?"),
                ("What is the meaning of ", "?"), ("What does ", " mean?"))]
            questions += [f"Translate {left}I am {word}{right} into Latin." for word in words
                          for left,right in (('"','"'), ("“","”"), ("'","'"), ("‘","’"))]
            questions += ["Define anger and frustration.", "Please translate “my dog died” to English."]
            with patch.object(temporary_state, "atomic_json_write", wraps=temporary_state.atomic_json_write) as write:
                for question in questions:
                    self.assertEqual(state.observe("a", question), {"anxiety": .25}, question)
                    self.assertEqual(state.observe("b", question), {}, question)
                self.assertEqual(write.call_count, 0)
            self.assertEqual(state.path.read_bytes(), before)

    def test_personal_and_mixed_reports_preserve_sensitivity(self):
        examples = (
            ("I'm angry about the meeting.", "anger"),
            ("I'm worried about tomorrow.", "anxiety"),
            ("Ugh, this is still broken.", "frustration"),
            ("My dog died this morning.", "grief"),
            ("What does grief mean? I'm afraid.", "anxiety"),
            ('Translate "hello" into Latin, and I am angry.', "anger"),
            ("Define worry; I'm anxious about the exam.", "anxiety"),
            ('Translate "hello" into Latin and I am worried', "anxiety"),
            ("The patient is anxious about tomorrow.", "anxiety"),
            ('In the story, Sarah said "I am afraid."', "anxiety"),
        )
        with tempfile.TemporaryDirectory() as root:
            state = TemporaryState(SimpleNamespace(path=Path(root) / "memory.json"),
                                   clock=lambda: 0)
            for i,(message, cue) in enumerate(examples):
                self.assertEqual(state.observe(str(i), message).get(cue), .5, message)

    def test_native_unknown_reference_does_not_ask_about_users_feelings(self):
        from mochi_model import brain, server, talk
        from run import build_runtime
        with tempfile.TemporaryDirectory() as root, patch.dict("os.environ", {
            "MOCHI_BRAIN":"off", "MOCHI_OFFLINE_LOCK":"1", "MOCHI_ALLOW_LOCAL_OLLAMA":"0",
        }), patch.object(server, "build_runtime", lambda: build_runtime(Path(root))), patch.object(
            brain, "_call", side_effect=AssertionError("native route used a provider")
        ):
            talk.STATES.clear()
            self.addCleanup(talk.STATES.clear)
            app = server.build_application()
            response = talk.respond(app, server.AGENT_ID, 'Translate "I am angry" into Latin.',
                                    session_id="reference-test")
            self.assertNotIn("how you are feeling", response["text"])
            self.assertEqual(response["decision"]["code"], "information_gap")
            self.assertEqual(app.temporary_state.read(server.AGENT_ID), {})
            reply=talk.respond(app, server.AGENT_ID, "I'm worried about tomorrow.", session_id="reference-test")
            self.assertEqual(reply["decision"]["code"], "explicit_self_report")
            self.assertIn("worried", reply["text"])
