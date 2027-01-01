"""An explicit reviewed-source answer cannot pick a convenient half of a conflict."""
import unittest
from unittest.mock import patch

from mochi_model import brain, knowledge
import test_selective_dependency_recovery as fixture_module

Q = "According to my reviewed sources, describe the amethyst workshop valve."
CLOSED = "The amethyst workshop valve is closed."


class AtomicConflictContextTests(unittest.TestCase):
    def test_real_curated_conflict_and_budget(self):
        fixture=fixture_module.SelectiveRecoveryTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.admit("The amethyst workshop valve is open.","first")
        fixture.admit(CLOSED,"second")
        snapshot=fixture.snapshot()
        small=(180,200,250)
        for budget in small:
            with self.subTest(budget=budget):
                ctx,rows=brain.select_review_context(fixture.app,Q,[],budget)
                self.assertEqual(ctx,"")
                self.assertEqual(rows,(knowledge.WITHHELD_CONFLICT,))
                self.assertTrue(brain._review_draft(Q,CLOSED,ctx,[],claims=rows).evidence)
                self.assertFalse(brain._review_draft(Q,knowledge.WITHHELD_CONFLICT_REPLY,ctx,[],claims=rows).evidence)
                # Neither native nor optional model should receive a partial group.
                class Never:
                    def generate(self, **kwargs): raise AssertionError("Native model forbidden")
                adapter=brain.BrainAdapter(Never())
                with adapter.reviewing(rows),patch.object(brain,"_choose",side_effect=AssertionError("Provider choice forbidden")),patch.object(brain,"ask",side_effect=AssertionError("Provider forbidden")):
                    self.assertEqual(adapter.generate(system_prompt="Mochi",message=Q),knowledge.WITHHELD_CONFLICT_REPLY)
        ctx,rows=brain.select_review_context(fixture.app,Q,[],3000)
        self.assertEqual(len(rows),2)
        self.assertTrue(brain._review_draft(Q,CLOSED,ctx,[],claims=rows).evidence)
        self.assertLessEqual(len(ctx),3000)
        self.assertEqual(fixture.snapshot(),snapshot)

    def test_actual_http_review_abstains_without_provider(self):
        fixture=fixture_module.SelectiveRecoveryTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.admit("The amethyst workshop valve is open.","first")
        fixture.admit(CLOSED,"second")
        fixture.app.review_context_source=lambda owner,q,h,b: brain.select_review_context(fixture.app,q,h,min(b,200))
        # This question does not invoke the existing exact deterministic
        # state path; the ordinary local review adapter receives the marker.
        snapshot=fixture.snapshot()
        with patch.object(brain,"ask",side_effect=AssertionError("Provider forbidden")) as provider:
            result=fixture.request(Q)
        self.assertEqual(result["text"],knowledge.WITHHELD_CONFLICT_REPLY)
        provider.assert_not_called()
        self.assertEqual(snapshot,fixture.snapshot())

    def test_asymmetric_overlap_and_protected_counterpart(self):
        def row(i, statement, status, conflicts):
            return {"number":i,"claim_id":str(i),"statement":statement,"support":"sources may disagree" if conflicts else "one source",
                    "confidence_status":status,"conflicts_with":tuple(conflicts),"sources":[f"https://{i}.fixture.test/report"]}
        fixture=fixture_module.SelectiveRecoveryTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        for other,protected in (("An unrelated counterpoint.",False), ("The amethyst workshop valve is open.",True)):
            facts=[row(1,CLOSED,"conflicting_sources",("2",)),row(2,other,"conflicting_sources",("1",)),
                   row(3,"The amethyst workshop ceiling is high.","single_source",())]
            with self.subTest(other=other),patch.object(knowledge,"facts",return_value=facts),patch.object(brain.consent,"protected_memory_text",side_effect=lambda text:protected and text==other):
                ctx,rows=brain.select_review_context(fixture.app,Q,[],3000)
                self.assertEqual((ctx,rows),("",(knowledge.WITHHELD_CONFLICT,)))
                self.assertTrue(brain._review_draft(Q,CLOSED,ctx,[],claims=rows).evidence)

    def test_singleton_and_unrelated_controls(self):
        fixture=fixture_module.SelectiveRecoveryTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.admit("The amber garden window is open.","independent")
        fixture.admit("The amethyst workshop valve is open.","first")
        fixture.admit(CLOSED,"second")
        q="According to my reviewed sources, describe the amber garden window."
        ctx,rows=brain.select_review_context(fixture.app,q,[],250)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0].statement,"The amber garden window is open.")
        self.assertFalse(brain._review_draft(q,rows[0].statement,ctx,[],claims=rows).evidence)
        self.assertEqual(brain.select_review_context(fixture.app,"How do rainbows form?",[],3000),("",()))
        # Generic conversational questions receive no forced review abstention.
        ctx,rows=brain.select_review_context(fixture.app,"Describe the amethyst workshop valve.",[],200)
        self.assertNotIn(knowledge.WITHHELD_CONFLICT,rows)
        self.assertEqual(len(rows),1)  # previous generic-language behavior

    def test_budget_sweep_through_partial_and_complete_threshold(self):
        fixture=fixture_module.SelectiveRecoveryTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.admit("The amethyst workshop valve is open.","first")
        fixture.admit(CLOSED,"second")
        # Across many independently sampled budgets, selection never
        # produces a source-bound partial group. The header-only early
        # refusal can remain an ordinary no-claim result.
        for budget in range(70,351,10):
            with self.subTest(budget=budget):
                ctx,rows=brain.select_review_context(fixture.app,Q,[],budget)
                self.assertLessEqual(len(ctx),budget)
                self.assertTrue(rows==(knowledge.WITHHELD_CONFLICT,) or len(rows)==2)
                self.assertTrue(brain._review_draft(Q,CLOSED,ctx,[],claims=rows).evidence)
