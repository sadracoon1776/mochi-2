"""Matched fresh reviewed-context checks, with real curated stores and no models."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, knowledge
from run import build_runtime

Q = "According to my reviewed sources, describe the cobalt workshop valve."
A = "The cobalt workshop valve is open."
B = "The cobalt workshop valve is closed."


def admit(app, statement, slug, content=None):
    observation = app.knowledge_ledger.ingest(
        source_url=f"https://{slug}.fixture.example/report", content=content or statement
    )["observation"]
    app.review_evidence(observation["observation_id"], "accept_for_reference",
                        reason="Synthetic test", operator_authorized=True)
    proposal = app.create_learning_proposal(observation["observation_id"], statement,
                        rationale="Synthetic test", operator_authorized=True)
    app.decide_learning_proposal(proposal["proposal_id"], "approve_for_manual_use",
                                  reason="Synthetic test", operator_authorized=True)
    return app.admit_learning_proposal(proposal["proposal_id"], operator_authorized=True)


def snapshot(app):
    c = app.knowledge_confidence
    return {p: p.read_bytes() for p in (c.ledger.path, c.reviews.path, c.reconciliation.path,
                                         c.reconciliation.proposals.path)}


class SelectiveReviewContextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.app = MochiApplication(build_runtime(Path(cls.tmp.name)))
        cls.valid = admit(cls.app, A, "valve-open")
        cls.conflict = admit(cls.app, B, "valve-closed")
        cls.copy = admit(cls.app, A, "valve-copy")  # same bytes, no extra independent support
        cls.nonmatches = [admit(cls.app, f"The museum's ceramic exhibit number {i} is catalogued.",
                                  f"museum-{i}") for i in range(36)]
        cls.retired = admit(cls.app, "The cobalt workshop valve is painted.", "paint")
        cls.app.decide_knowledge_lifecycle(cls.retired["claim_id"], "retire",
                                          reason="Synthetic test", operator_authorized=True)
        cls.stale = admit(cls.app, "The cobalt workshop valve is polished.", "polish")
        cls.app.knowledge_ledger.ingest(source_url="https://polish.fixture.example/report",
                                        content="Updated, not reviewed.")
        cls.before = snapshot(cls.app)

    def tearDown(self):
        self.assertEqual(snapshot(self.app), self.before)

    def test_selective_assessment_does_not_visit_unrelated_targets(self):
        c = self.app.knowledge_confidence
        with patch.object(c, "_assess_claim", wraps=c._assess_claim) as assess, \
             patch.object(c, "_evidence", wraps=c._evidence) as evidence:
            ctx, rows = brain.select_review_context(self.app, Q, [], 3000)
        self.assertIn(A, ctx)
        self.assertIn(B, ctx)
        self.assertEqual(len(rows), 3)
        self.assertEqual(assess.call_count, 4)  # open, closed, copy, invalidated polish
        seen = {call.args[0]["claim_id"] for call in evidence.call_args_list}
        self.assertNotIn(self.nonmatches[0]["claim_id"], seen)
        self.assertNotIn(self.retired["claim_id"], seen)
        self.assertNotIn("polished", ctx)
        self.assertTrue(all(r.support == "sources may disagree" for r in rows))

    def test_no_relevant_targets_need_zero_claim_assessments(self):
        c = self.app.knowledge_confidence
        with patch.object(c, "_assess_claim", wraps=c._assess_claim) as assess:
            self.assertEqual(brain.select_review_context(self.app, "How do rainbows form?", [], 3000), ("", ()))
        self.assertEqual(assess.call_count, 0)

    def test_selective_rows_equal_full_reference_rows_including_hidden_dependencies(self):
        full = knowledge.facts(self.app)
        with patch.object(self.app.knowledge_confidence, "_evidence",
                          wraps=self.app.knowledge_confidence._evidence) as evidence:
            selected = knowledge.facts(self.app, match=lambda text: text == A)
        self.assertEqual(selected, [r for r in full if r["statement"] == A])
        self.assertEqual(len(selected), 2)
        self.assertIn(self.conflict["claim_id"], {c.args[0]["claim_id"] for c in evidence.call_args_list})
        self.assertTrue(all(self.conflict["claim_id"] in r["conflicts_with"] for r in selected))

    def test_match_all_and_over_32_targets_keeps_original_numbering(self):
        full = knowledge.facts(self.app)
        self.assertGreater(len(full), 32)
        self.assertEqual(knowledge.facts(self.app, match=lambda text: True), full)
        self.assertEqual(knowledge.facts(self.app, match=lambda text: "museum" in text),
                         [r for r in full if "museum" in r["statement"]])

    def test_full_context_output_equivalence_with_budget_and_followup(self):
        full = knowledge.facts(self.app)
        cases = [(Q, [], cap) for cap in (80, 145, 220, 390, 700, 3000)]
        cases += [("Describe the cobalt workshop valve.", [], 180),
                  ("What do the museum ceramic exhibits contain?", [], 3000),
                  ("Tell me more about that", [{"role":"user","content":Q}], 3000),
                  ("What is the colour of a rainbow?", [], 3000)]
        for question, history, budget in cases:
            with self.subTest(question=question, budget=budget):
                with patch.object(knowledge, "facts", return_value=full):
                    expected = brain.select_review_context(self.app, question, history, budget)
                actual = brain.select_review_context(self.app, question, history, budget)
                self.assertEqual(actual, expected)

    def test_non_displayed_protected_counterpart_is_not_ignored(self):
        with patch.object(brain.consent, "protected_memory_text", side_effect=lambda text: text == B):
            self.assertEqual(brain.select_review_context(self.app, Q, [], 3000),
                             ("", (knowledge.WITHHELD_CONFLICT,)))

    def test_archive_revision_during_selection_fails_closed(self):
        conf = self.app.knowledge_confidence
        with patch.object(conf, "archive_fingerprint", side_effect=[("before",), ("after",)]):
            with self.assertRaisesRegex(ValueError, "changed"):
                knowledge.facts(self.app, match=lambda text: text == A)

    def test_source_revision_is_rechecked_in_fresh_lookup_after_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = MochiApplication(build_runtime(Path(tmp)))
            admit(app, A, "first")
            self.assertIn(A, brain.select_review_context(app, Q, [], 3000)[0])
            app.knowledge_ledger.ingest(source_url="https://first.fixture.example/report",
                                         content="Unreviewed revision.")
            restarted = MochiApplication(build_runtime(Path(tmp)))
            before = snapshot(restarted)
            self.assertEqual(brain.select_review_context(restarted, Q, [], 3000), ("", ()))
            self.assertEqual(snapshot(restarted), before)


if __name__ == "__main__":
    unittest.main()
