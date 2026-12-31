"""Owner-reported named-relative work: live panel/chat, no inference of identity."""
import unittest
import test_reviewed_chat_reasoning as fixture


class OwnerOccupationTests(unittest.TestCase):
    def setUp(self):
        h = fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.h = h

    def ask(self, text):
        return self.h.ask(text)["text"]

    def notes(self):
        return [r for r in self.h.app.runtime.memory.records_for_agent("mochi-local")
                if r.get("category") == "note"]

    def test_saved_report_recall_restart_and_duplicate(self):
        self.ask("My aunt Tessa works as a cabinet maker.")
        self.ask("My uncle Remy is employed as an electrician.")
        self.assertEqual(len(self.notes()), 2)
        self.ask("My aunt Tessa is employed as a cabinet maker.")
        self.assertEqual(len(self.notes()), 2)
        before = self.notes()
        self.h.start_app()
        for question, expected, excluded in [
                ("What does my aunt Tessa do for work?", "cabinet maker", "electrician"),
                ("Could you remind me what my uncle's occupation is?", "electrician", "cabinet maker"),
                ("What is Tessa's job?", "cabinet maker", "electrician"),
                ("What's my uncle Remy's job?", "electrician", "cabinet maker")]:
            answer = self.ask(question)
            self.assertIn(expected, answer)
            self.assertNotIn(excluded, answer)
            self.assertIn("told me", answer)
        self.assertEqual(self.notes(), before)
        self.assertEqual(self.h.adapter.calls, 0)

    def test_ambiguity_and_scope(self):
        self.ask("My cousin Ari works as an illustrator.")
        self.ask("My cousin Sol works as a carpenter.")
        self.ask("My sister Ari works as a surveyor.")
        self.assertIn("Which", self.ask("What does my cousin do for work?"))
        self.assertIn("Which", self.ask("What is Ari's occupation?"))
        self.assertIn("illustrator", self.ask("What does my cousin Ari do for work?"))
        self.assertIn("surveyor", self.ask("What is my sister Ari's job?"))
        self.assertIn("don't have", self.ask("What does my brother Ari do for work?"))
        self.assertNotIn("illustrator", self.ask("What was my cousin Ari's job?"))
        self.assertEqual(len(self.notes()), 3)

    def test_multiple_reports_and_no_unwarranted_temporal_guess(self):
        self.ask("My brother Jules works as a mechanic.")
        self.ask("My brother Jules works as an upholsterer.")
        answer = self.ask("What's my brother Jules's job?")
        self.assertIn("mechanic", answer)
        self.assertIn("upholsterer", answer)
        self.assertIn("current", answer)
        self.assertEqual(len(self.notes()), 2)

    def test_no_automatic_capture_and_existing_consent(self):
        for text in ("My cousin Tessa worked as a tailor.",
                     "My aunt Tessa might work as a tailor.",
                     "My aunt Tessa works as a tailor on weekends.",
                     "My aunt Tessa works as a tailor and a baker.",
                     "If my aunt Tessa works as a tailor, would she help?",
                     "Your aunt Tessa works as a tailor.",
                     "My aunt Tessa works as a tailor?",
                     "My aunt Tessa works as a tailor in a story."):
            self.ask(text)
        self.assertEqual(self.notes(), [])
        self.assertIn("Save it?", self.ask("My aunt Tessa works as a therapist."))
        self.assertEqual(self.notes(), [])
        self.ask("no")
        self.assertEqual(self.notes(), [])
        self.h.app.runtime.memory.remember("My aunt Tessa works as a machinist.", category="note",
                                           source="fixture", agent_id="foreign")
        self.assertNotIn("machinist", self.ask("What does my aunt Tessa do for work?"))
        self.assertEqual(self.notes(), [])


if __name__ == "__main__":
    unittest.main()
