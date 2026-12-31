"""Household recall and deliberate correction through the actual local chat entry."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mochi import consolidation
from mochi.application import MochiApplication
from mochi_model import brain, local_clock, memory, notes, panel, talk
from run import build_runtime


class NoAnswer:
    def generate(self, **kwargs):
        return talk.UNKNOWN


class HouseholdLearningTests(unittest.TestCase):
    owner = "mochi-local"

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        offline = patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK": "1", "MOCHI_BRAIN": "off"})
        offline.start()
        self.addCleanup(offline.stop)
        provider = patch.object(brain, "_call", side_effect=AssertionError("No external provider"))
        provider.start()
        self.addCleanup(provider.stop)
        talk.STATES.clear()
        self.start()

    def start(self):
        self.app = MochiApplication(build_runtime(self.root))
        for owner in (self.owner, "other"):
            self.app.connect_agent(agent_id=owner, identity={"name": owner},
                adapter=brain.BrainAdapter(NoAnswer()), consent=True, operator_authorized=True,
                declared_capabilities=["text_generation"])

    def say(self, message, owner=None):
        return talk.respond(self.app, owner or self.owner, message, session_id="session-test-learning-" + (owner or self.owner))["text"]

    def test_reteaching_recognized_aliases_retires_all_conflicts_and_forget_erases_history(self):
        self.say("Teach: Define glim = A small light")
        self.assertEqual(self.say("What does glim mean?"), "A small light")
        self.say("Teach: What does glim mean = A small light")
        self.assertEqual(len(memory.lessons(self.app, self.owner)), 2)
        self.say("Teach: Define glim = Another owner's answer", owner="other")
        self.assertIn("Before, the answer was: A small light", self.say("Teach: What is the definition of glim = A bright lamp"))
        self.start()
        self.assertEqual(self.say("Define glim?"), "A bright lamp")
        self.assertEqual(len(memory.lessons(self.app, self.owner)), 1)
        self.assertEqual(self.say("Define glim?", owner="other"), "Another owner's answer")
        self.assertEqual(len([r for r in self.app.runtime.memory.records_for_agent(self.owner)
                              if r["category"] == "superseded"]), 2)
        self.assertIn("forgot", self.say("Forget lesson: What does glim mean?"))
        self.assertEqual(self.app.runtime.memory.records_for_agent(self.owner), [])
        self.assertEqual(self.say("Define glim?", owner="other"), "Another owner's answer")

    def test_browser_panel_defers_to_explicitly_taught_definition(self):
        self.assertIn("offline English dictionary", panel.handle(self.app, self.owner, "Define glim?"))
        self.say("Teach: Define glim = A small light")
        self.say("Teach: What is the definition of glim = A bright lamp")
        self.assertIsNone(panel.handle(self.app, self.owner, "Define glim?"))
        self.assertEqual(self.say("Define glim?"), "A bright lamp")
        self.assertIn("offline English dictionary", panel.handle(self.app, "other", "Define glim?"))
        self.say("Forget lesson: What does glim mean?")
        self.assertIn("offline English dictionary", panel.handle(self.app, self.owner, "Define glim?"))

    def test_cross_check_teachings_is_read_only_and_attributed(self):
        self.say("Teach: Define glim = A small light")
        before = self.app.runtime.memory.records_for_agent(self.owner)
        reply = self.say("Check lesson: What does glim mean? = A bright lamp")
        self.assertIn("You taught: A small light", reply)
        self.assertIn("review needed", reply)
        self.assertIn("not automatically a contradiction", reply)
        self.assertIn("same normalized wording", self.say("Check lesson: Define glim = A small light"))
        self.assertEqual(before, self.app.runtime.memory.records_for_agent(self.owner))
        self.assertIn("Local Academy reference", self.say("Check lesson: What is DataOps? = A pipeline"))
        self.assertNotIn("A small light", self.say("Check lesson: Define glim = A bright lamp", owner="other"))

    def test_teaching_review_routes_through_actual_panel_and_rechecks_on_recall(self):
        from mochi_model import academy
        question = "What is DataOps?"
        reference = academy.direct_question(question)
        self.assertIsNotNone(reference)
        reply = self.say("Teach: " + question + " = A fictional lunar garden")
        self.assertIn("learned", reply)
        self.assertIn("review needed", reply)
        self.assertIn("not verified fact", reply)
        self.assertIsNone(panel.handle(self.app, self.owner, question))
        self.start()
        reply = self.say(question)
        self.assertIn("You taught me: A fictional lunar garden", reply)
        self.assertIn("review needed", reply)
        actual, _, _ = reference.partition("\n[Local Academy reference:")
        corrected = self.say("Teach: " + question + " = " + actual)
        self.assertIn("updated", corrected)
        self.assertIn("Exact Academy wording matches", corrected)
        self.assertIn("not independent proof", self.say(question))
        self.assertEqual(len(memory.lessons(self.app, self.owner)), 1)

    def test_teaching_review_includes_only_related_owner_notes(self):
        self.say("Remember I store my gloves on the shelf")
        self.say("Remember I store my mittens in the drawer")
        self.say("Remember I store my gloves in the garage", owner="other")
        question = "Where do I keep my gloves?"
        reply = self.say("Teach: " + question + " = In the box")
        self.assertIn("on the shelf", reply)
        self.assertNotIn("garage", reply)
        self.assertNotIn("mittens", reply)
        self.assertIn("Check their meaning", reply)
        before = self.app.runtime.memory.records_for_agent(self.owner)
        checked = self.say("Check lesson: " + question + " = In the box")
        self.assertIn("Related owner note", checked)
        self.assertIn("on the shelf", checked)
        self.assertEqual(before, self.app.runtime.memory.records_for_agent(self.owner))

    def test_legacy_conflicting_lessons_not_silently_resolved(self):
        for content in ("Define glim = first", "What does glim mean = second"):
            self.app.remember(self.owner, content, category="lesson", source="legacy")
        self.assertIn("conflicting saved answers", self.say("Define glim?"))
        self.assertIn("first", self.say("What did I teach you?"))
        self.assertIn("second", self.say("What did I teach you?"))
        self.assertIn("updated", self.say("Teach: Define glim = first"))
        self.assertEqual(self.say("What does glim mean?"), "first")

    def test_similar_question_is_not_an_equivalent_answer(self):
        self.say("Teach: What color is the north gate latch = Red")
        self.assertEqual(self.say("What is the colour of the north gate latch?"), "Red")
        self.assertIsNone(notes.handle(self.app, self.owner, "What color is the south gate latch?"))
        self.assertIsNone(notes.handle(self.app, self.owner, "What color is not the north gate latch?"))
        self.assertNotEqual(self.say("What color is the south gate latch?"), "Red")

    def test_storage_association_deliberate_and_no_guess(self):
        self.say("Remember I store my glasses on the bedside table")
        self.assertIn("bedside table", self.say("Where do I keep my glasses?"))
        self.assertIn("bedside table", self.say("Where are my glasses stored?"))
        self.assertTrue(consolidation.meaning_match("Where do I keep my glasses?",
                            memory.notes(self.app, self.owner)[0]))
        self.say("Remember I keep my glasses in the drawer")
        both = self.say("Where do I keep my glasses?")
        self.assertIn("more than one", both)
        self.assertIn("bedside table", both)
        self.assertIn("drawer", both)
        self.assertNotIn("bedside table", self.say("Where do I keep my glasses?", owner="other"))

    def test_named_weekend_routine_remembers_exact_period_and_can_correct_it(self):
        reply = self.say("My weekend routine is to visit the pond.")
        self.assertIn("remember", reply.lower())
        self.say("My weekday routine is to check the weekend forecast.")
        self.start()
        result = self.say("What do you know about my weekend routine?")
        self.assertIn("visit the pond", result)
        self.assertNotIn("forecast", result)
        self.assertIn("forecast", self.say("What do you remember about my weekday routine?"))
        self.say("Actually, my weekend routine is to visit the library.")
        result = self.say("Tell me about my weekend routine")
        self.assertIn("visit the library", result)
        self.assertNotIn("visit the pond", result)
        self.assertIsNone(memory.natural_note("My weekend routine is not hiking."))
        self.assertIsNone(memory.routines(self.app, self.owner, "What did I do last weekend?"))
        self.assertIn("authorized", memory.routines(self.app, "other", "What do you know about my weekend routine?"))
        # A legacy unresolved competing description stays visible as a conflict.
        self.app.remember(self.owner, "My weekend routine is maybe hiking", category="note", source="legacy")
        result = self.say("What do you know about my weekend routine?")
        self.assertIn("maybe hiking", result)
        self.assertIn("differing saved descriptions", result)

    def test_habitual_storage_wording_never_claims_current_location(self):
        self.say("Remember I keep my sketchbook on the window seat.")
        self.start()
        self.assertIn("window seat", self.say("Where is my sketchbook usually stored?"))
        self.assertIn("window seat", self.say("Where do I normally keep my sketchbook?"))
        # An explicit live-location question can recall the reported habit,
        # but must identify it as a saved note, not a current observation.
        current = memory.stored_location(self.app, self.owner, "Where is my sketchbook now?")
        self.assertIn("Your saved note says", current)
        self.assertIn("window seat", current)
        self.assertIn("can't verify", current)
        for question in ("Where is my sketchbook currently stored?",
                         "Where is my sketchbook not stored?", "Where is my sketchbook sometimes stored?"):
            with self.subTest(question=question):
                self.assertIsNone(memory.stored_location(self.app, self.owner, question))
        self.say("Remember I keep my sketchbook in the drawer.")
        result = self.say("Where is my sketchbook usually stored?")
        self.assertIn("more than one", result)
        self.assertIn("window seat", result)
        self.assertIn("drawer", result)
        self.assertIn("authorized", memory.stored_location(self.app, "other", "Where is my sketchbook usually stored?"))

    def test_pastime_recall_distinguishes_likes_from_hobbies_and_conflicts(self):
        self.say("I like woodcarving.")
        self.say("I like coffee.")
        self.start()
        result = self.say("Which pastime do I enjoy?")
        self.assertIn("woodcarving", result)
        self.assertIn("not confirmed pastimes", result)
        self.assertIn("I like coffee", result)  # original preference, not categorized as a hobby
        self.assertIsNone(memory.pastimes(self.app, self.owner, "Which profession do I enjoy?"))
        self.assertIsNone(memory.natural_note("My hobbies are not hiking."))
        self.assertIn("authorized", memory.pastimes(self.app, "other", "Which pastime do I enjoy?"))
        self.app.remember(self.owner, "I dislike woodcarving", category="note", source="legacy")
        result = self.say("Which pastime do I enjoy?")
        self.assertIn("conflicting saved preferences about woodcarving", result)
        self.assertNotIn("- I like woodcarving", result)
        self.say("My hobby is painting.")
        result = self.say("What is my hobby?")
        self.assertIn("My hobby is painting", result)
        self.assertIn("your original wording", result)

    def test_explicit_routines_no_casual_chat_inference(self):
        for _ in range(3):
            self.say("I drank coffee after lunch")
        self.say("I normally have tea in the evening")
        self.say("My morning routine is stretching")
        self.say("I usually go running", owner="other")
        all_routines = self.say("What are my habits?")
        self.assertIn("not observed habits", all_routines)
        self.assertIn("stretching", all_routines)
        self.assertIn("have tea", all_routines)
        self.assertNotIn("coffee", all_routines)
        self.assertNotIn("running", all_routines)
        self.assertNotIn("stretching", self.say("What do I usually do in the evening?"))
        self.assertIn("have tea", self.say("Show my routines: tea"))
        self.assertNotIn("stretching", self.say("Show my routines: tea"))
        self.start()
        self.assertIn("stretching", self.say("What are my routines in the morning?"))
        with patch.object(self.app.runtime, "consent_ledger", object()):
            self.assertIn("authorized", memory.routines(self.app, self.owner, "Show routines"))

    def test_date_span_inclusive_local_boundary_and_hidden_corrections(self):
        clock = local_clock.clock_for(self.app)
        clock.configure("UTC-05:00")
        with patch("mochi.core.utc_now", return_value="2026-12-30T02:30:00+00:00"):
            self.say("Remember tea project")
        with patch("mochi.core.utc_now", return_value="2026-12-31T04:30:00+00:00"):
            self.say("Remember tea pot")
        with patch("mochi.core.utc_now", return_value="2026-12-31T06:30:00+00:00"):
            self.say("Remember tea leaves")
            self.say("Remember private guest tea", owner="other")
        reply = self.say("Recall between 2026-12-29 and 2026-12-30: tea")
        self.assertIn("tea project", reply)
        self.assertIn("tea pot", reply)
        self.assertNotIn("tea leaves", reply)
        self.assertNotIn("private guest", reply)
        self.assertIn("saved 2026-12-29", reply)
        self.assertIn("dates refer to saving", reply)
        self.assertIn("ordered date range", self.say("Recall between 2026-12-30 and 2026-12-29"))
        original_local = local_clock.LocalClock.local
        fixed = datetime(2026, 12, 30, 15, tzinfo=timezone.utc)
        with patch.object(local_clock.LocalClock, "local",
                          lambda clock, instant=None: original_local(clock, instant or fixed)):
            recent = self.say("Recall last 2 days: tea")
        self.assertIn("2026-12-29 through 2026-12-30", recent)

    def test_explicit_teaching_clears_equivalent_unanswered_questions(self):
        talk._missed(self.app, self.owner, "What is the definition of glim?")
        talk._missed(self.app, self.owner, "What does glim mean?")
        talk._missed(self.app, self.owner, "Different question?")
        self.say("Teach: Define glim = A lamp")
        self.assertEqual(talk._missed(self.app, self.owner), ["Different question?"])
        self.assertEqual(self.say("What does glim mean?"), "A lamp")

    def test_sensitive_pending_question_requires_confirmation_even_if_answer_is_ordinary(self):
        self.say("What is my diagnosis?")
        self.assertEqual(talk._missed(self.app, self.owner), [])
        self.assertIn("Save it?", self.say("The answer is four"))
        self.assertIn("didn't save", self.say("No"))
        self.assertEqual(memory.lessons(self.app, self.owner), [])

    def test_curiosity_queue_is_owner_scoped_and_skips_sensitive_questions(self):
        legacy = self.root / "unknown.json"
        legacy.write_text('["unattributed old question"]', encoding="utf-8")
        talk._missed(self.app, self.owner, "household unknown")
        talk._missed(self.app, "other", "guest unknown")
        talk._missed(self.app, self.owner, "what is my password")
        self.assertEqual(talk._missed(self.app, self.owner), ["household unknown"])
        self.assertEqual(talk._missed(self.app, "other"), ["guest unknown"])
        self.assertIn("household unknown", self.say("Ask me"))
        self.assertNotIn("guest unknown", self.say("What don't you know?"))
        self.start()
        self.assertEqual(talk._missed(self.app, self.owner), ["household unknown"])
        self.assertTrue(legacy.is_file())


if __name__ == "__main__":
    unittest.main()
