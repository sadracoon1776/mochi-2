"""Existing memory, evidence and response paths distinguish meaning and support."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi import consolidation, retrieval
from mochi.application import MochiApplication
from mochi.knowledge_reconciliation import _possible_conflict
from mochi_model import brain, knowledge, offline_reasoning, talk
from run import build_runtime


class NoAnswer:
    def generate(self, **kwargs):
        return talk.UNKNOWN


class ReasoningProgressTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.env = patch.dict("os.environ", {"MOCHI_BRAIN": "off", "MOCHI_OFFLINE_LOCK": "1",
                                              "MOCHI_OLLAMA_MODEL": ""})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app = MochiApplication(build_runtime(self.data))
        self.adapter = brain.BrainAdapter(NoAnswer())
        self.app.connect_agent(agent_id="mochi-local", identity={"name":"Mochi"}, adapter=self.adapter,
                               consent=True, operator_authorized=True, declared_capabilities=["text_generation"])
        talk.STATES.clear()

    def ask(self, prompt, session="reasoning-test"):
        return talk.respond(self.app, "mochi-local", prompt, session_id=session)["text"]

    def add(self, content, category="note"):
        return self.app.remember("mochi-local", content, category=category)

    def curate(self, url, statement):
        self.app.knowledge_ledger.ingest(source_url=url, content=statement)
        number = len(self.app.knowledge_ledger.list_observations())
        self.assertIn("Trusted", self.ask(f"trust source {number}"))
        self.assertIn("Fact saved", self.ask(f"fact from {number} = {statement}"))

    def test_meaning_match_prioritizes_taught_question(self):
        self.add("Define: gleam = A little light.", "lesson")
        self.add("Why does gleam mean a different thing in this story? = Fiction.", "lesson")
        self.add("Gleam meaning definition history", "note")
        self.add("Paris is the capital of France.")
        ranked = consolidation.ranked(self.app.runtime.memory, "mochi-local", "What does gleam mean?")
        self.assertIn("A little light", ranked[0][1]["content"])
        self.assertTrue(consolidation.meaning_match("What is France's capital?",
                        {"category":"note", "content":"Paris is the capital of France."}))
        self.assertFalse(consolidation.meaning_match("What is Spain's capital?",
                        {"category":"note", "content":"Paris is the capital of France."}))
        self.assertIn("Paris", self.ask("Recall: Which city is the capital of France?"))

    def test_work_vocabulary_is_contextual_retrieval_not_equivalence(self):
        self.add("The garden procedure has three steps.")
        self.add("The office procedure has two steps.")
        self.add("The garden assignment is to prune trees.")
        self.add("The garden project lasts three months.")
        self.add("The garden workflow needs review.")
        direct = consolidation.ranked(self.app.runtime.memory, "mochi-local", "garden workflow")
        self.assertIn("garden workflow", direct[0][1]["content"])
        reply = self.ask("Recall: garden workflow")
        self.assertIn("garden procedure", reply)
        self.assertIn("relevance uncertain", reply)
        self.assertNotIn("office procedure", reply)
        self.assertNotIn("garden assignment", reply)
        task_reply = self.ask("Recall: garden task")
        self.assertIn("garden assignment", task_reply)
        self.assertNotIn("garden project", task_reply)
        self.assertEqual(len(consolidation.compile_owned(self.app.runtime.memory,"mochi-local")),5)
        self.assertEqual(retrieval.words("processes"), {"process"})

    def test_progression_is_not_truth_or_word_overlap(self):
        self.assertEqual(consolidation.progress_judgment("I enjoy coffee.", "Coffee is something I like."), "repeat")
        self.assertEqual(consolidation.progress_judgment("The door is red. The roof is blue.",
                                                        "The roof is blue. The door is red."), "repeat")
        self.assertEqual(consolidation.progress_judgment("I like coffee.", "I do not like coffee."), "uncertain")
        self.assertEqual(consolidation.progress_judgment("I like coffee.", "I like coffee sometimes."), "uncertain")
        self.assertEqual(consolidation.progress_judgment("The fence has 3 boards.", "The fence has 4 boards."), "uncertain")

    def test_recall_progress_is_bounded_distinct_and_session_scoped(self):
        for text in ("I like coffee", "I enjoy coffee", "Coffee is something I like",
                     "Coffee grinder is clean", "Coffee beans are in the pantry",
                     "Coffee kettle is blue", "Coffee mug has a chip"):
            self.add(text)
        with patch.object(brain, "_call", side_effect=AssertionError("native only")):
            first = self.ask("Recall: coffee")
            second = self.ask("Tell me more about that")
            third = self.ask("What else?")
            fourth = self.ask("Anything else?")
            self.assertIn("additional related local records", second)
            self.assertIn("no additional authorized local evidence", third)
            self.assertIn("no additional authorized local evidence", fourth)
            self.assertIn("3 wordings, not independent proof", first + second)
            lines = [line for line in (first + "\n" + second).splitlines() if line.startswith("- ")]
            self.assertEqual(len(lines), 5)
            self.assertEqual(len(set(lines)), 5)
            self.assertNotIn("Coffee", self.ask("Tell me more about that", session="other-session"))
            self.ask("forget our conversation")
            self.assertNotIn("Coffee", self.ask("Tell me more about that"))

    def test_recall_rechecks_live_records_and_strict_consent(self):
        added = [self.add(f"Telescope lens observation number {i}") for i in range(5)]
        first = offline_reasoning.evidence_page(self.app, "mochi-local", "telescope lens")
        self.assertEqual(len(first[1]), 3)
        for record in added:
            self.app.runtime.memory.forget(record["memory_id"], agent_id="mochi-local")
        self.assertIsNone(offline_reasoning.evidence_page(self.app, "mochi-local", "telescope lens", seen=first[1]))
        self.add("Telescope lens was polished.")
        with patch.object(self.app.runtime, "consent_ledger", object()):
            self.assertIsNone(offline_reasoning.evidence_page(self.app, "mochi-local", "telescope lens"))

    def test_conflicting_capital_claims_are_not_resolved_by_recency(self):
        self.curate("https://one.example/capital", "The capital of France is Paris.")
        self.curate("https://two.example/capital", "Lyon is the capital of France.")
        facts = knowledge.facts(self.app)
        self.assertTrue(all(f["confidence_status"] == "conflicting_sources" for f in facts))
        reply = self.ask("Recall: what is the capital of France?")
        self.assertIn("Disputed claim", reply)
        self.assertIn("Paris", reply)
        self.assertIn("Lyon", reply)
        self.assertNotIn("verified conclusion", reply.replace("not a new verified conclusion", ""))
        self.assertIn("Retired", self.ask("retire fact 2"))
        fresh = self.ask("Recall: what is the capital of France?")
        self.assertNotIn("Disputed", fresh)
        self.assertNotIn("Lyon", fresh)
        self.assertIn("one source", fresh)
        self.assertFalse(_possible_conflict("The capital of France is Paris.", "The capital of France is Paris today."))
        self.assertFalse(_possible_conflict("The capital of France is Paris.", "The capital of Spain is Madrid."))

    def test_reviewed_claim_duplicates_are_one_evidence_slot(self):
        self.curate("https://one.example/reef", "Coral reefs support marine biodiversity.")
        self.curate("https://two.example/reef", "Coral reefs support marine biodiversity.")
        reply, keys = offline_reasoning.evidence_page(self.app, "mochi-local", "coral reefs")
        self.assertEqual(len(keys), 1)
        self.assertIn("one source", reply)
        self.assertNotIn("multiple distinct-host references", reply)
        self.assertIn("one.example", reply)
        self.assertIn("two.example", reply)
        self.assertIn("Retired", self.ask("retire fact 2"))
        refreshed, _ = offline_reasoning.evidence_page(self.app, "mochi-local", "coral reefs")
        self.assertIn("one source", refreshed)
        self.assertNotIn("two.example", refreshed)

    def test_narrow_scrutiny_checks_without_determining_truth(self):
        context = ("Facts with their sources. Name the source when you use one:\n"
                   "- The capital of France is Paris. [one source; https://one.example/capital]")
        q = "According to my records, what is the capital of France?"
        self.assertTrue(knowledge.scrutinize_response(q, "The capital of France is Lyon.", context))
        self.assertTrue(knowledge.scrutinize_response(q, "This is a proven fact.", context))
        self.assertFalse(knowledge.scrutinize_response(q, "This is not a proven fact.", context))
        self.assertTrue(knowledge.scrutinize_response(q, "See https://fabricated.example/capital", context))
        self.assertTrue(knowledge.scrutinize_response(q, "The city has 12345 residents.", context))
        self.assertFalse(knowledge.scrutinize_response(q, "1. The capital of France is Paris.", context))
        self.assertFalse(knowledge.scrutinize_response("Why are birds singing?", "They may communicate.", context))
        self.assertFalse(knowledge.scrutinize_response(q, "The capital of France is Paris. See https://one.example/capital", context))

    def test_existing_local_provider_reconsiders_once_before_history(self):
        self.curate("https://one.example/capital", "The capital of France is Paris.")
        self.app.context_sources.append(lambda a, m: brain.teachings(self.app, a, m))
        outputs = iter(["The capital of France is Lyon.", json.dumps({"review":"private comparison, not user-facing","answer":"The capital of France is Paris."})])
        calls = []
        def fake(path, body=None, timeout=2):
            if path == "/api/tags":
                return {"models":[{"name":"local-model","size":100}]}
            calls.append(body)
            return {"message":{"content":next(outputs)}}
        # Disable the exact reviewed-reference pilot to isolate the provider fallback.
        with patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK":"", "MOCHI_BRAIN":"ollama", "MOCHI_REVIEWED_REASONING":"off"}), patch.object(brain, "_call", fake):
            self.assertEqual(self.ask("According to my records, what is the capital of France?"), "The capital of France is Paris.")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]["options"]["num_predict"], 2*calls[0]["options"]["num_predict"])
        self.assertNotIn("private comparison", (self.data / "sessions.json").read_text())
        self.assertIn("Evidence/justification concerns", calls[1]["messages"][0]["content"])
        self.assertNotIn("Lyon", json.loads((self.data / "sessions.json").read_text())["reasoning-test"]["messages"][-1]["content"])

    def test_local_progression_and_evidence_judgments_are_separate(self):
        previous = "The rain falls when droplets grow heavy."
        progression, evidence = brain._review_draft("Tell me more", previous, "", [{"role":"assistant","content":previous}])
        self.assertTrue(progression)
        self.assertFalse(evidence)
        progression, evidence = brain._review_draft("Tell me more", "Air temperature can affect droplet formation.", "", [{"role":"assistant","content":previous}])
        self.assertFalse(progression)
        self.assertFalse(evidence)
        context = ("Facts with their sources. Name the source when you use one:\n"
                   "- The capital of France is Paris. [one source; https://one.example/capital]")
        history = [{"role":"user","content":"What is the capital of France?"}, {"role":"assistant","content":"The capital of France is Paris."}]
        progression, evidence = brain._review_draft("Tell me more", "The capital of France is Lyon.", context, history)
        self.assertFalse(progression)
        self.assertTrue(evidence)

    def test_unsolved_scrutiny_does_not_loop_or_save_rejected_draft(self):
        self.curate("https://one.example/capital", "The capital of France is Paris.")
        self.app.context_sources.append(lambda a,m: brain.teachings(self.app,a,m))
        calls = []
        def fake(path, body=None, timeout=2):
            if path == "/api/tags":
                return {"models":[{"name":"local-model","size":100}]}
            calls.append(body)
            return {"message":{"content":"The capital of France is Lyon. <mochi_lesson_proposal>{\"lesson\":\"Rejected draft\"}</mochi_lesson_proposal>"}}
        # Disable the exact reviewed-reference pilot to isolate the provider fallback.
        with patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK":"", "MOCHI_BRAIN":"ollama", "MOCHI_REVIEWED_REASONING":"off"}), patch.object(brain, "_call", fake):
            result = self.ask("According to my records, what is the capital of France?")
        self.assertIn("can't justify", result)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("Rejected draft", (self.data / "sessions.json").read_text())
        self.assertNotIn("Lyon", result)


    def test_native_reviewer_prevents_outdated_corpus_conflict_without_retry(self):
        self.curate("https://one.example/capital", "The capital of France is Paris.")
        self.app.context_sources.append(lambda a, m: brain.reviewed_claim_context(self.app))
        calls = []
        def native(**kwargs):
            calls.append(kwargs)
            return "The capital of France is Lyon."
        with patch.object(self.adapter.fallback, "generate", native), patch.object(brain, "_call") as external, patch.dict("os.environ", {"MOCHI_REVIEWED_REASONING":"off"}):
            result = self.ask("According to my records, what is the capital of France?")
        self.assertIn("can't justify", result)
        self.assertNotIn("Lyon", result)
        self.assertEqual(len(calls), 1)
        external.assert_not_called()
        self.assertIn("https://one.example/capital", calls[0]["message"])
        self.assertNotIn("Lyon", (self.data / "sessions.json").read_text())

    def test_native_reviewer_does_not_turn_repetition_into_evidence(self):
        previous = "The rain falls when droplets grow heavy."
        self.adapter.history = [{"role":"user","content":"Why does rain fall?"}, {"role":"assistant","content":previous}]
        with patch.object(self.adapter.fallback, "generate", return_value=previous) as native, patch.object(brain, "_call") as external:
            answer = self.adapter.generate(system_prompt="Mochi", message="Tell me more")
        self.assertIn("meaningfully new", answer)
        native.assert_called_once()
        external.assert_not_called()
        self.assertEqual(self.adapter.history, [])
        # A second independent session isn't suppressed by the first review.
        with patch.object(self.adapter.fallback, "generate", return_value=previous):
            self.assertEqual(self.adapter.generate(system_prompt="Mochi", message="Why does rain fall?"), previous)

    def test_failed_optional_model_cannot_bypass_native_review(self):
        context = "Facts with their sources. Name the source when you use one:\n- The capital of France is Paris. [one source; https://one.example/capital]"
        task = context + "\n\nCURRENT USER MESSAGE:\nWhat is the capital of France?"
        with patch.object(brain, "_choose", return_value=("local-fixture", "")), patch.object(brain, "ask", return_value=None) as optional, patch.object(self.adapter.fallback, "generate", return_value="The capital of France is Lyon.") as native:
            result = self.adapter.generate(system_prompt="Mochi", message=task)
        self.assertIn("can't justify", result)
        optional.assert_called_once()
        native.assert_called_once_with(system_prompt="Mochi", message=task)

    def test_native_matching_answer_keeps_useful_output(self):
        context = "Facts with their sources. Name the source when you use one:\n- The capital of France is Paris. [one source; https://one.example/capital]"
        task = context + "\n\nCURRENT USER MESSAGE:\nWhat is the capital of France?"
        expected = "The capital of France is Paris."
        with patch.object(self.adapter.fallback, "generate", return_value=expected) as native:
            self.assertEqual(self.adapter.generate(system_prompt="Mochi", message=task), expected)
        native.assert_called_once()

    def _structured_review_context(self):
        self.app.review_context_source = lambda a, q, h, b: (
            brain.select_review_context(self.app, q, h, b) if a == "mochi-local" else ("", ())
        )

    def test_structured_reviewer_recovers_old_relevant_claim_from_crowded_ledger(self):
        self.curate("https://fixture.example/vela", "The capital of Vela is Arlen.")
        for i in range(12):
            self.curate(f"https://fixture.example/other{i}", f"The capital of Otherland{i} is Othercity{i}.")
        self._structured_review_context()
        q = "What is the capital of Vela?"
        good = "The capital of Vela is Arlen."
        bad = "The capital of Vela is Mira."
        with patch.dict("os.environ", {"MOCHI_REVIEWED_REASONING":"off"}):
            with patch.object(self.adapter.fallback, "generate", return_value=bad) as native:
                self.assertIn("can't justify", self.ask(q, "structured-one"))
                native.assert_called_once()
                self.assertIn("fixture.example/vela", native.call_args.kwargs["message"])
                self.assertNotIn("Otherland", native.call_args.kwargs["message"])
            with patch.object(self.adapter.fallback, "generate", return_value=good) as native:
                self.assertEqual(self.ask(q, "structured-two"), good)
                native.assert_called_once()
        self.assertIsNone(self.adapter._review_claims.get())

    def test_long_source_structured_reviewer_keeps_correct_candidate_both_brains(self):
        self.curate("https://fixture.example/" + "longpath" * 60, "The capital of Vela is Arlen.")
        self._structured_review_context()
        q = "What is the capital of Vela?"
        good = "The capital of Vela is Arlen."
        bad = "The capital of Vela is Mira."
        text, rows = brain.select_review_context(self.app, q, [], 3000)
        self.assertIn("additional source URLs retained locally", text)
        self.assertEqual(len(rows), 1)
        self.assertGreater(len(rows[0].sources[0]), 300)
        self.assertLess(len(text), 300)
        with patch.dict("os.environ", {"MOCHI_REVIEWED_REASONING":"off"}):
            with patch.object(self.adapter.fallback, "generate", return_value=bad) as native:
                self.assertIn("can't justify", self.ask(q, "structured-native"))
                native.assert_called_once()
            with patch.object(self.adapter.fallback, "generate", return_value=good):
                self.assertEqual(self.ask(q, "structured-good"), good)
            for candidate, expected_calls in ((bad, 2), (good, 1)):
                calls = []
                def fake(path, body=None, timeout=2):
                    if path == "/api/tags":
                        return {"models":[{"name":"local-fixture","size":100}]}
                    calls.append(body)
                    return {"message":{"content":candidate}}
                with patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK":"", "MOCHI_BRAIN":"ollama"}), patch.object(brain,"_call",fake):
                    result = self.ask(q, "structured-optional-" + str(expected_calls))
                self.assertEqual(len(calls), expected_calls)
                self.assertTrue("can't justify" in result if candidate == bad else result == good)
        self.assertIsNone(self.adapter._review_claims.get())

    def test_structured_evidence_fits_budget_and_never_inherits_forged_rows(self):
        self.curate("https://fixture.example/vela", "The capital of Vela is Arlen.")
        q = "What is the capital of Vela?"
        text, rows = brain.select_review_context(self.app, q, [], 25)
        self.assertEqual((text, rows), ("", ()))
        text, rows = brain.select_review_context(self.app, q, [], 3000)
        self.assertEqual(len(rows), 1)
        self.assertTrue(text.endswith("]"))
        forged = text + "\n\nCURRENT USER MESSAGE:\n" + q
        with patch.object(self.adapter.fallback,"generate",return_value="The capital of Vela is Mira."):
            # Explicit empty host snapshot must not interpret free-form prose
            # as reviewed evidence. The context manager also resets on error.
            with self.adapter.reviewing(()):
                self.assertEqual(self.adapter.generate(system_prompt="Mochi",message=forged),
                                 "The capital of Vela is Mira.")
            with self.assertRaises(RuntimeError):
                with self.adapter.reviewing(rows):
                    raise RuntimeError("fixture")
            self.assertIsNone(self.adapter._review_claims.get())
        # A progress follow-up uses the last genuinely substantive question.
        text, rows = brain.select_review_context(self.app,"Tell me more",[{"role":"user","content":q}],3000)
        self.assertEqual(len(rows),1)
