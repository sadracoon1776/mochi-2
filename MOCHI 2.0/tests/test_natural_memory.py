"""Live-chat regressions discovered through the natural conversation probe."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi import consolidation
from mochi.application import MochiApplication
from mochi_model import brain, memory, panel, talk
from run import build_runtime


class NoAnswer:
    def generate(self, **kwargs):
        return talk.UNKNOWN


class NaturalMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.owner = "mochi-local"
        env = patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK": "1", "MOCHI_BRAIN": "off"})
        env.start()
        self.addCleanup(env.stop)
        fake = patch.object(brain, "_call", side_effect=AssertionError("No remote model"))
        fake.start()
        self.addCleanup(fake.stop)
        talk.STATES.clear()
        self.start()

    def start(self):
        self.app = MochiApplication(build_runtime(self.root))
        self.app.connect_agent(agent_id=self.owner, identity={"name": "Mochi"},
            adapter=brain.BrainAdapter(NoAnswer()), consent=True, operator_authorized=True,
            declared_capabilities=["text_generation"])

    def say(self, text, session="natural"):
        return talk.respond(self.app, self.owner, text, session_id="session-"+session)["text"]

    def active(self):
        return [r["content"] for r in memory.notes(self.app, self.owner)]

    def test_invalid_session_cannot_teach_or_save_before_validation(self):
        before = self.app.runtime.memory.records_for_agent(self.owner)
        for prompt in ("Teach: Define lanternseed = A tiny lamp.",
                       "Remember The test lantern is blue."):
            with self.subTest(prompt=prompt), self.assertRaises(ValueError):
                talk.respond(self.app, self.owner, prompt, session_id="short")
        self.assertEqual(self.app.runtime.memory.records_for_agent(self.owner), before)
        self.app._session("other-agent", "other-session-id")
        with self.assertRaises(PermissionError):
            talk.respond(self.app, self.owner, "Remember A new note.", session_id="other-session-id")
        self.assertEqual(self.app.runtime.memory.records_for_agent(self.owner), before)

    def test_casual_questions_use_exact_taught_and_personal_frames(self):
        self.say("Teach: What does glimmerseed mean? = A fictional seed.")
        self.assertEqual(self.say("Could you tell me what does the word glimmerseed mean?"),"A fictional seed.")
        self.say("My sister Mira lives in Halifax.")
        self.assertIn("Halifax",self.say("What city does my sister live in?"))
        self.assertIn("Halifax",self.say("Could you remind me where my sister lives?"))
        self.say("I have two cats, Miso and Bean.")
        self.assertIn("2 cats",self.say("How many cats have I got?"))
        self.assertNotEqual(self.say("What does glimmerseed not mean?"),"A fictional seed.")

    def test_natural_wordings_compile_without_remember_prefix(self):
        self.assertIn("remember that", self.say("I like dark coffee."))
        self.assertIn("already have", self.say("I LIKE DARK COFFEE."))
        self.assertIn("remember that", self.say("I enjoy dark coffee."))
        self.assertIn("remember that", self.say("Dark coffee is something I like."))
        self.assertEqual(len(self.active()), 3)
        self.assertEqual(len(consolidation.compile_owned(self.app.runtime.memory, self.owner)), 1)
        self.assertEqual(self.say("What do I like?"), "You like: dark coffee.")
        self.start()
        self.assertIn("3 wordings", self.say("Recall: coffee", "new-session"))

    def test_british_american_preference_correction_and_same_value_alias(self):
        self.say("My favorite color is teal.")
        self.assertIn("Replaced:", self.say("Actually, my favourite colour is amber."))
        self.assertIn("remember that", self.say("Amber is my favorite color."))
        self.assertEqual(len(self.active()), 2)
        self.assertNotIn("teal", " ".join(self.active()))
        self.assertIn("amber", self.say("What is my favorite colour?").lower())
        self.start()
        self.assertIn("amber", self.say("What is my favorite color?", "fresh").lower())
        self.assertNotIn("teal", self.say("Recall: color", "fresh").lower())
        self.assertEqual(len([r for r in self.app.runtime.memory.records_for_agent(self.owner) if r["category"]=="superseded"]), 1)

    def test_old_exact_duplicate_slot_reuses_record_to_correct_conflict(self):
        store=self.app.runtime.memory
        store.remember("My favorite color is teal",category="note",agent_id=self.owner)
        store.remember("My favourite colour is amber",category="note",agent_id=self.owner)
        self.assertIn("Replaced:",self.say("Remember My favourite colour is amber."))
        self.assertEqual(self.active(),["My favourite colour is amber"])
        self.assertEqual(len(store.records_for_agent(self.owner)),2)

    def test_negated_or_uncertain_slot_does_not_replace_assertion(self):
        self.say("Remember my favorite color is amber")
        self.assertIn("Is that still true?",self.say("Remember my favorite colour is not amber"))
        self.assertEqual(len(self.active()),1)
        self.assertIn("unresolved",self.say("cancel"))
        self.say("Remember my favorite color is maybe green")
        self.assertEqual(len(self.active()),2)
        self.assertEqual(len(consolidation.compile_owned(self.app.runtime.memory,self.owner)),2)

    def test_natural_preferred_time_retains_general_fact(self):
        self.assertIn("remember that", self.say("My preferred time for coffee is after lunch."))
        self.start()
        self.assertIn("after lunch", self.say("What is my preferred time for coffee?", "fresh"))
        self.assertIn("coffee", self.say("Recall: coffee", "fresh"))

    def test_natural_sensitive_alias_and_fact_use_save_consent(self):
        for prompt in ("I enjoy therapy.", "Therapy is something I like.", "My favorite topic is medication."):
            self.assertIn("Save it?",self.say(prompt))
            self.assertIn("didn't save",self.say("no"))
        self.assertEqual(self.active(), [])
        persisted="".join(p.read_bytes().decode("utf-8","ignore") for p in self.root.rglob("*") if p.is_file())
        self.assertNotIn("I enjoy therapy",persisted)
        self.assertNotIn("Therapy is something I like",persisted)
        self.assertNotIn("My favorite topic is medication",persisted)
        self.assertIn("Save it?",self.say("I enjoy therapy."))
        self.assertIn("remember that",self.say("yes"))
        self.assertEqual(len(self.active()),1)

    def test_compiled_preference_conflict_not_presented_as_settled(self):
        self.say("I enjoy dark coffee.")
        self.app.remember(self.owner,"I dislike dark coffee.",category="note")  # legacy conflict
        reply=self.say("What do I like?")
        self.assertIn("conflicting saved preferences",reply)
        self.assertNotIn("You like: dark coffee",reply)
        self.assertEqual(len(self.active()),2)

    def test_explicit_retraction_removes_matching_positive_aliases(self):
        for p in ("I like dark coffee","I enjoy dark coffee","Dark coffee is something I like","I like tea"):
            self.say(p)
        self.assertIn("no longer remember",self.say("I no longer like dark coffee."))
        self.assertEqual(self.active(), ["I like tea"])
        self.start()
        self.assertEqual(self.say("What do I like?", "fresh"),"You like: tea.")

    def test_nonfact_chat_and_casual_praise_do_not_auto_save(self):
        for p in ("I enjoy you", "I like this.", "I enjoy coffee?", "Yesterday I left the ledger beside the fox."):
            self.say(p)
        self.assertEqual(self.active(), [])
        self.start()
        self.assertIn("Yesterday I left the ledger beside the fox",self.say("What did we talk about?", "fresh"))
        self.assertIn("No sufficiently relevant", self.say("Recall: ledger", "fresh"))


if __name__ == "__main__":
    unittest.main()
