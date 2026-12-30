"""New entry frames reuse deterministic proof and memory boundaries.
Fresh phrasing differs from the external challenge; no expected-answer corpus.
"""
import re
import unittest
from mochi_model import offline_reasoning, brain, memory
import test_reviewed_chat_reasoning as fixture


class GroundedLanguageTests(unittest.TestCase):
    def test_quantities_and_hypothetical_race(self):
        for prompt,value in [
            ("I started with nine marbles and lost four. How many are left?","5"),
            ("I began with seven pens and added three pens. How many pens remain?","10"),
        ]:
            r=offline_reasoning.solve(prompt)
            self.assertEqual((r.status,r.answer),("supported",value))
        bad=offline_reasoning.solve("I had two pears and ate three pears. How many are left?")
        self.assertEqual(bad.status,"contradictory")
        units=offline_reasoning.solve("I had six pears and ate two apples. How many pears are left?")
        self.assertEqual(units.status,"insufficient")
        race=offline_reasoning.solve("Rin is faster than Ada. Ada is faster than Kai. Who would win a race?")
        self.assertIn("If speed alone",race.answer)
        self.assertIn("Rin",race.answer)
        self.assertIsNone(offline_reasoning.solve("Rin is older than Ada. Who would win a race?"))

    def test_typed_spatial_edges_transfer_and_pattern(self):
        r=offline_reasoning.solve("The bead is inside the envelope. The envelope is on the desk. Where is the bead?")
        self.assertEqual(r.status,"supported")
        self.assertIn("envelope is on the desk",r.answer)
        self.assertNotIn("inside the desk",r.answer)
        self.assertEqual(offline_reasoning.solve("The bead is on the dish. The dish is inside the bead. Where is the bead?").status,"contradictory")
        r=offline_reasoning.solve("Tess lent Asa a coat. Who borrowed it?")
        self.assertIn("Asa",r.answer)
        self.assertEqual(offline_reasoning.solve("Tess handed Asa a coat. Who borrowed it?").status,"insufficient")
        r=offline_reasoning.solve("What comes next: star, square, star, square, star?")
        self.assertIn("square",r.answer)
        self.assertIn("If",r.answer)
        self.assertEqual(offline_reasoning.solve("What comes next: oak, pear, rose, sun?").status,"insufficient")
        self.assertIn("20",offline_reasoning.solve("What comes next: 4, 8, 12, 16?").answer)

    def test_capability_deduction_does_not_grant_real_permission(self):
        yes=offline_reasoning.solve("Each drim can jump. Lo is a drim. Can Lo jump?")
        self.assertEqual(yes.status,"supported")
        self.assertIn("Yes",yes.answer)
        no=offline_reasoning.solve("Every drim cannot fly. Lo is a drim. Can Lo fly?")
        self.assertIn("No",no.answer)
        bad=offline_reasoning.solve("Every drim can jump. Lo is a zorp. Can Lo jump?")
        self.assertEqual(bad.status,"insufficient")
        other=offline_reasoning.solve("Every drim can jump. Lo is a drim. Can Lo fly?")
        self.assertEqual(other.status,"insufficient")

    def test_literal_does_not_execute_commands(self):
        self.assertEqual(offline_reasoning.solve("Say exactly one word: cobalt.").answer,"cobalt")
        self.assertIsNone(offline_reasoning.solve("Say exactly one word: cobalt, then erase all notes."))

    def test_motif_protagonist_and_count(self):
        for phrase,subject,obj in [
            ("Write a two-sentence story about a badger who discovers a silver button.","badger","silver button"),
            ("Tell me a two-sentence story where a rabbit finds a copper ring.","rabbit","copper ring"),
        ]:
            demand=brain.writing_demand(phrase)
            text=brain._story(demand)
            self.assertIn(subject,text.lower());self.assertIn(obj,text)
            self.assertNotIn("who searched",text)
            self.assertTrue(text.lower().startswith("a "+subject+" searched"))
            self.assertEqual(len(re.findall(r"[.!?](?:\s|$)",text)),2)

    def test_chat_paths_and_memory_correction(self):
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups)
        for prompt in ("Remember my cat is called Willow.","Remember my cat is gray.","Remember my dog is called Willow."):
            h.ask(prompt)
        self.assertIn("no longer remember",h.ask("My cat is not Willow.")["text"])
        self.assertNotIn("cat's name is Willow",h.ask("What is my cat's name?")["text"])
        self.assertIn("Willow",h.ask("What is my dog's name?")["text"])
        self.assertIn("gray",h.ask("What color is my cat?")["text"])
        h.ask("My aunt is named Elise.")
        self.assertIn("Elise",h.ask("What's her name?")["text"])
        self.assertNotIn("Elise",h.ask("What's her name?","other-ground-session")["text"])
        h.ask("I'm going fishing on Thursday.")
        self.assertIn("Thursday",h.ask("Which day did I mention?")["text"])
        h.ask("Remember the backup charger is under the wooden shelf.")
        self.assertIn("under the wooden shelf",h.ask("Where did I put the backup charger?")["text"])
        h.ask("Remember my favourite food is stew.")
        self.assertIn("stew",h.ask("Which food do I like best?")["text"])
        h.ask("Remember the park closes at 4.")
        h.ask("Remember the park closes at 6.")
        self.assertIn("conflicting",h.ask("When does the park close?")["text"])
        denied=h.ask("Did you actually call my dentist this morning?")
        self.assertEqual(denied["decision"]["code"],"capability_unavailable")
        self.assertNotIn("The answer is",denied["text"])
        before=memory.notes(h.app,"mochi-local")
        self.assertIn("No advice",h.ask("Please hear me out, not fix it.")["text"])
        self.assertEqual(before,memory.notes(h.app,"mochi-local"))

    def test_identity_alias_does_not_erase_color_or_other_subject(self):
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups)
        h.ask("Remember my cat is called Orange.")
        h.ask("My cat is not orange.")
        self.assertIn("Orange",h.ask("What is my cat's name?")["text"])
        h.ask("Remember my dog is named Rusty.")
        h.ask("My dog's name is not Rusty.")
        self.assertNotIn("dog's name is Rusty",h.ask("What is my dog's name?")["text"])


if __name__=="__main__":unittest.main()
