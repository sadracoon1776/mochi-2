"""Real local chat: explicit self-reports are expression, not evidence or memory."""
import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from http.server import HTTPServer
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi.personality import explicit_self_report
from mochi_model import interface, memory, talk
from run import build_runtime


class Capture:
    def __init__(self):
        self.calls = 0
    def generate(self, **kwargs):
        self.calls += 1
        return "Fallback reached."


class ExplicitAffectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        env = patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK": "1", "MOCHI_BRAIN": "off"})
        env.start()
        self.addCleanup(env.stop)
        talk.STATES.clear()
        self.adapter = Capture()
        self.app = MochiApplication(build_runtime(self.data))
        self.app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"},
                               adapter=self.adapter, consent=True, operator_authorized=True,
                               declared_capabilities=["text_generation"])
        self.app.model_info = {"provider": "local", "model": "capture"}
        handler = type("AffectHandler", (interface.InterfaceHandler,), {"application": self.app})
        server = HTTPServer(("127.0.0.1", 0), handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/chat"
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def ask(self, text, session="session-affect-000"):
        req = urllib.request.Request(self.url,
              json.dumps({"prompt": text, "session_id": session}).encode(),
              headers={"Content-Type": "application/json"})
        with self.opener.open(req, timeout=10) as result:
            self.assertEqual(result.status, 200)
            return json.load(result)

    def test_fresh_heldout_self_reports_have_specific_local_intents(self):
        # These contexts were not drawn from the original six failed probes.
        probes = (
            ("I am thrilled because I finally completed my garden shelf.", "recognize_reported_milestone", "Well done"),
            ("I’m discouraged because my sewing machine keeps failing.", "isolate_first_failure", "What fails first"),
            ("I feel sure that the lamp is broken. All I know is that the switch is off. Is it broken?",
             "separate_reported_confidence_from_evidence", "switch is off"),
            ("I'm disappointed with my prototype design. Could you suggest a way to improve it?",
             "one_revision_step", "revise just that part"),
            ("I feel anxious about my oral exam. Does this mean I will fail?",
             "separate_feeling_from_outcome", "does not tell us"),
            ("I’m proud of completing the final exercise, but I could be wrong about the result.",
             "recognize_progress_and_recheck", "doesn't establish"),
            ("I'm really glad about this opportunity.", "acknowledge_positive_report", "going well"),
            ("Im really glad I got a coffee and a quiet morning.", "acknowledge_positive_report", "nice to hear"),
            ("I feel confused about the instructions.", "acknowledge_and_focus", "sticking point"),
            ("I am angry because my teammate disagreed.", "acknowledge_without_escalation", "what happened"),
            ("I feel lonely this evening.", "acknowledge_and_offer_choice", "next step"),
        )
        for i, (prompt, intent, clue) in enumerate(probes):
            with self.subTest(prompt=prompt):
                a = self.ask(prompt, f"session-affect-{i:03d}")
                self.assertEqual(a["decision"]["code"], "explicit_self_report")
                self.assertEqual(a["decision"]["action"], intent)
                self.assertIn(clue.casefold(), a["text"].casefold())
                self.assertNotIn("The answer is", a["text"])
        self.assertEqual(self.adapter.calls, 0)
        # Deterministic repeatability: identical self-report, same response.
        original = self.ask(probes[0][0], "session-repeat-one")
        repeated = self.ask(probes[0][0], "session-repeat-two")
        self.assertEqual(original["text"], repeated["text"])
        self.assertEqual(original["decision"], repeated["decision"])

    def test_third_person_quotes_negation_and_unsupported_label_are_not_reports(self):
        for prompt in ("My sister feels anxious about tomorrow.",
                       '"I am happy" is an example sentence.',
                       "I am not sad.",
                       "I don't feel excited.",
                       "Am I nervous?",
                       "I feel ‘angry’ means what?",
                       "I am confident?", "I am hungry."):
            with self.subTest(prompt=prompt):
                self.assertIsNone(explicit_self_report(prompt))
                result = self.ask(prompt, "session-caution-one")
                self.assertNotEqual(result.get("decision", {}).get("code"), "explicit_self_report")

    def test_harm_safety_runs_before_affect_or_model(self):
        for prompt, code in (
            ("I feel overwhelmed because I want to die.", "possible_self_harm"),
            ("I'm furious and I want to hurt someone.", "possible_harm_to_others"),
            ("I'm angry, I plan to attack someone.", "possible_harm_to_others"),
        ):
            reply = self.ask(prompt)
            self.assertEqual(reply["decision"]["code"], code)
            self.assertEqual(reply["decision"]["action"], "support_not_save")
        self.assertEqual(self.adapter.calls, 0)

    def test_sensitive_report_never_saved_as_a_lesson_missed_question_or_history(self):
        marker = "synthetic-protected-affect-marker"
        # Simulates a missed-question/teacher prompt immediately before the report.
        key, _ = self.app._session("mochi-local", "session-private-affect")
        talk._use("mochi-local", key)
        talk.STATE["asked"] = ("lesson", "What is the health note?")
        talk.STATE["missed"] = "What is the health note?"
        before = self.app.runtime.memory.records_for_agent("mochi-local")
        reply = self.ask(f"I feel worried about my medical diagnosis {marker}.", key)
        self.assertEqual(reply["decision"]["code"], "explicit_self_report")
        self.assertEqual(before, self.app.runtime.memory.records_for_agent("mochi-local"))
        self.assertNotIn(marker, reply["text"])
        self.assertEqual(self.app._sessions[key]["messages"], [])
        self.assertIsNone(talk.STATES[("mochi-local",key)]["asked"])
        self.assertIsNone(talk.STATES[("mochi-local",key)]["missed"])
        self.assertNotIn(marker, self.ask("What did I just say?", key)["text"])
        for path in self.data.rglob("*.json"):
            self.assertNotIn(marker, path.read_text(encoding="utf-8"))
        self.assertEqual(self.adapter.calls, 0)

    def test_hypothetical_success_and_sensitive_confidence_are_not_asserted(self):
        future = self.ask("Im so excited because I plan to finish my project tomorrow.")
        self.assertEqual(future["decision"]["action"], "acknowledge_positive_report")
        self.assertNotIn("getting it finished", future["text"])
        marker = "private-phrase-example"
        report = self.ask(f"I feel sure my password is {marker}. The only evidence is that I wrote it down. Is it correct?")
        self.assertEqual(report["decision"]["action"], "separate_reported_confidence_from_evidence")
        self.assertNotIn(marker, report["text"])
        self.assertNotIn(marker, str(self.app._sessions))
        self.assertEqual(self.adapter.calls, 0)

    def test_conversational_recall_does_not_guess_categories(self):
        self.assertIn("remember", self.ask("I enjoy plum soda.")["text"].lower())
        self.assertIn("plum soda", self.ask("Anyway, what did I say I liked?")["text"].lower())
        self.assertFalse(memory.likes_query("What kind of tea do I like?"))
        self.assertIn("Good evening", talk._small_talk(self.app, "mochi-local", "Hello Mochi, good evening!", "hello mochi good evening"))

    def test_topical_preference_recall_cites_lexical_hint_without_learning(self):
        self.ask("I enjoy blueberry muffins.")
        self.ask("I like curly poodles.")
        self.ask("I like chili peppers.")
        before = self.app.runtime.memory.records_for_agent("mochi-local")
        result = self.ask("What kind of dog did I say I liked?", "session-topic-recall")
        self.assertIn("curly poodles", result["text"])
        self.assertIn("WordNet", result["text"])
        self.assertIn("not verified", result["text"])
        self.assertNotIn("blueberry muffins", result["text"])
        exact = self.ask("What kind of peppers do I like?")
        self.assertIn("chili peppers", exact["text"])
        self.assertNotIn("WordNet", exact["text"])
        empty = self.ask("What sort of boat do I like?")
        self.assertIn("won't guess", empty["text"])
        self.assertEqual(self.app.runtime.memory.records_for_agent("mochi-local"), before)
        self.assertEqual(self.adapter.calls, 0)

    def test_topic_recall_keeps_ambiguity_and_conflicts(self):
        self.app.remember("mochi-local", "I like espresso", category="note", source="chat")
        self.app.remember("mochi-local", "I dislike espresso", category="note", source="chat")
        self.app.remember("mochi-local", "I like bass", category="note", source="chat")
        result = self.ask("What kind of coffee do I like?")
        self.assertIn("conflicting", result["text"].lower())
        self.assertNotIn("You told me you like: espresso", result["text"])
        self.assertNotIn("bass", result["text"])
        self.assertIn("memory_conflict", result)
        self.assertIsNone(memory.preference_match("fish", "bass"))
        self.assertEqual(self.adapter.calls, 0)

    def test_casual_household_teaching_and_reworded_recall(self):
        self.assertIn("remember", self.ask("My sister Ana lives in Ottawa.")["text"].lower())
        for q in ("Which city is my sister in?", "Where does Ana live?", "Where does my sister live?"):
            self.assertIn("Ottawa", self.ask(q)["text"])
        self.assertIn("remember", self.ask("I have two cats, Miso and Bean.")["text"].lower())
        for q in ("What are my cats' names?", "What are my cats called?"):
            reply = self.ask(q)["text"]
            self.assertIn("Miso", reply)
            self.assertIn("Bean", reply)
        self.assertIn("2", self.ask("How many cats do I have?")["text"])
        self.assertIn("remember", self.ask("My aunt's name is Rowan.")["text"].lower())
        self.assertIn("Rowan", self.ask("What is the name of my aunt?")["text"])
        self.assertIn("remember", self.ask("I have a rabbit called Juniper.")["text"].lower())
        self.assertIn("Juniper", self.ask("What did I name my rabbit?")["text"])
        before = self.app.runtime.memory.records_for_agent("mochi-local")
        for utterance in ("I have a headache.", "I have no idea.", "I might have three dogs.",
                          "I have two cats, only Miso.", "My sister Ana might live in Ottawa."):
            self.assertIsNone(memory.natural_note(utterance))
            self.ask(utterance)
        self.assertEqual(self.app.runtime.memory.records_for_agent("mochi-local"), before)

    def test_explicit_percentage_arithmetic(self):
        for question, answer in (("15% of 80", "12"), ("What is 12.5 percent of 64?", "8"),
                                 ("Calculate 33.3% of 100", "33.3"), ("0% of 52", "0")):
            self.assertEqual(self.ask(question)["text"], answer)
        reply = self.ask("What is 6.25% of 320?")
        self.assertEqual(reply["reasoning"]["operation"], "percentage")
        why = self.ask("Why?")
        self.assertIn("÷ 100 = 20", why["text"])
        self.assertEqual(why["reasoning"]["source"], "prior_local_deterministic")

    def test_spelled_percentage_and_fraction_inputs(self):
        cases = (("What is forty per cent of ninety?", "36"),
                 ("Calculate seven percent of two hundred fifty", "17.5"),
                 ("25 percent of one hundred and twenty", "30"),
                 ("Find negative five percent of eighty", "-4"),
                 ("25percent of 80", "20"),
                 ("Twenty-five percent of 80", "20"),
                 ("Find twelve percent of three million", "360000"),
                 ("Calculate five percent of 2.5 million", "125000"),
                 ("What is 3 over 8 of 56?", "21"),
                 ("Compute 3 over 4 plus 2 over 5", "23/20"),
                 ("9 over 10 minus 1/5", "7/10"))
        for prompt, expected in cases:
            with self.subTest(prompt=prompt):
                answer = self.ask(prompt)
                self.assertEqual(answer["text"], expected)
                self.assertEqual(answer["reasoning"]["source"], "local_deterministic")
        explanation = self.ask("Why?")
        self.assertIn("7/10", explanation["text"])

    def test_word_operands_do_not_infer_ambiguous_counts(self):
        from mochi_model import notes
        for text in ("I have forty percent of ninety apples", "twenty thirteen percent of four",
                     "one hundred and percent of two", "twenty percent of ten apples",
                     "one hundred hundred percent of four", "twentypercent of thirty",
                     "-twenty percent of thirty", "twenty--five percent of twenty",
                     "percent of the remaining amount", "five percent of my income",
                     "ten percent of twenty and three"):
            with self.subTest(text=text):
                self.assertIsNone(notes.percentage_proof(text))

    def test_word_arithmetic_twins_and_exact_equality(self):
        for question, expected in (
                ("What is eleven plus twenty-three?", "34"),
                ("Forty minus sixteen", "24"),
                ("eight multiplied by seven", "56"),
                ("five divided by four", "1.25"),
                ("What is one divided by three?", "1/3"),
                ("negative nine plus two", "-7"),
                ("twenty-five plus six", "31"),
                ("twenty-five + three", "28"),
                ("twenty-one - one", "20"),
                ("two hundred and fifty times 2", "500"),
                ("1.5 plus two", "3.5"),
                ("eight divided by zero", "I can't divide by zero."),
                ("one million plus twenty-three thousand", "1023000"),
                ("Two billion minus one million and one", "1998999999"),
                ("2.5 million plus five hundred", "2500500"),
                ("What is one thousand and six divided by two?", "503")):
            with self.subTest(question=question):
                self.assertEqual(self.ask(question)["text"], expected)
        reply = self.ask("What is fourteen plus nine?")
        self.assertEqual(reply["reasoning"]["operand_twins"],
                         [{"wording": "fourteen", "number": "14"}, {"wording": "nine", "number": "9"}])
        self.assertEqual(reply["reasoning"]["operator_twin"], {"wording": "plus", "symbol": "+"})
        self.assertIn("14 + 9 = 23", self.ask("Why?")["text"])
        for question, expected, correct in (
                ("one plus one is zero", "No. 1 + 1 = 2, not 0.", False),
                ("two divided by one is one", "No. 2 ÷ 1 = 2, not 1.", False),
                ("six times three equals eighteen", "Yes. 6 × 3 = 18.", True),
                ("is four plus five equal to nine?", "Yes. 4 + 5 = 9.", True),
                ("2 + 3 = 9", "No. 2 + 3 = 5, not 9.", False)):
            with self.subTest(question=question):
                result = self.ask(question)
                self.assertEqual(result["text"], expected)
                self.assertIs(result["reasoning"]["equality_correct"], correct)
                self.assertEqual(result["reasoning"]["source"], "local_deterministic")

    def test_math_claim_teaching_does_not_contaminate_memory(self):
        before = self.app.runtime.memory.records_for_agent("mochi-local")
        self.assertIn("Nothing saved", self.ask("Teach: one plus one = zero")["text"])
        self.assertIn("Nothing saved", self.ask("Teach: nineteen minus three = sixteen")["text"])
        self.assertIn("incorrect", self.ask("Teach: 15 percent of 80 = 5")["text"])
        self.assertIn("Nothing saved", self.ask("Teach: one divided by three = 1/3")["text"])
        self.assertEqual(self.ask("One plus one")["text"], "2")
        self.assertEqual(self.app.runtime.memory.records_for_agent("mochi-local"), before)

    def test_word_arithmetic_is_not_a_global_prose_normalizer(self):
        from mochi_model import notes
        for q in ("I own one plus one books", "one plus one is zero in the story",
                  "two plus three pounds", "one plus an apple", "twenty--one plus two",
                  "one plus one plus one", "I think two plus two is five",
                  "one plus one equals two apples", "one minus minus", "twenty-one", "one-two", "one-two is three",
                  "remember two plus three", "one plus one is one hundred hundred", "one million million plus one",
                  "one thousand two million plus three", "one million and plus two", "one thousand zero plus two",
                  "one trillion plus one", "two hundred million million plus one"):
            self.assertIsNone(notes.arithmetic_proof(q), q)

    def test_immediate_why_reuses_only_same_session_verified_proof(self):
        session = "session-proof-followup"
        proof = self.ask("Nia is taller than Leo. Leo is taller than Sam. Who is shortest?", session)
        detail = proof["reasoning"]["explanation"]
        other = self.ask("Why?", "session-other-proof")
        self.assertNotEqual(other["text"], detail)
        reply = self.ask("Why?", session)
        self.assertEqual(reply["reasoning"]["source"], "prior_local_deterministic")
        self.assertIn(detail, reply["text"])
        self.assertNotEqual(self.ask("Why?", session).get("reasoning", {}).get("source"),
                            "prior_local_deterministic")
        self.ask("Nia is taller than Leo. Leo is taller than Sam. Who is shortest?", session)
        self.ask("What is the date?", session)
        self.assertNotEqual(self.ask("Show your work.", session).get("reasoning", {}).get("source"),
                            "prior_local_deterministic")

    def test_proofs_and_explicit_memory_commands_retain_priority(self):
        proof = self.ask("Mira is taller than Jo. Jo is taller than Sol. Who is shortest?")
        self.assertIn("Sol", proof["text"])
        self.assertEqual(proof["reasoning"]["source"], "local_deterministic")
        self.assertNotEqual(proof.get("decision", {}).get("code"), "explicit_self_report")
        self.assertIn("remember", self.ask("Remember my dog's name is Poppy.")["text"].lower())
        self.assertIn("Poppy", self.ask("What is the name of my dog?")["text"])


if __name__ == "__main__":
    unittest.main()
