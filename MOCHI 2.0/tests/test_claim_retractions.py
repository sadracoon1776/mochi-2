"""Live HTTP regression tests for retraction, restart and evidence boundaries."""
import unittest
import test_reviewed_chat_reasoning as fixture
from mochi import claim_exchange
from mochi_model import claim_review


class ClaimRetractionTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.owner="mochi-local"

    def ask(self,text,session="reviewed-route-a"):
        return self.h.ask(text,session)

    def test_two_lies_neither_restore_a_prior_lie_nor_create_a_fact(self):
        memory=self.h.app.runtime.memory.records_for_agent(self.owner)
        fingerprint=self.h.app.knowledge_confidence.archive_fingerprint()
        a=self.ask("Bananas are orange.")
        self.assertEqual(a["claim_review"]["active_unverified"],["orange"])
        b=self.ask("I was lying, bananas are actually yellow.")
        self.assertEqual(b["claim_review"]["withdrawn"],["orange"])
        self.assertEqual(b["claim_review"]["active_unverified"],["yellow"])
        c=self.ask("I was lying a second time.")
        self.assertEqual(c["claim_review"]["withdrawn"],["orange","yellow"])
        self.assertEqual(c["claim_review"]["active_unverified"],[])
        self.assertEqual(c["claim_review"]["reference_status"],"information_gap")
        self.assertEqual(c["review_route"]["reopen_when"],"new relevant evidence")
        self.assertEqual(self.h.app.runtime.memory.records_for_agent(self.owner),memory)
        self.assertEqual(self.h.app.knowledge_confidence.archive_fingerprint(),fingerprint)
        self.assertEqual(self.h.adapter.calls,0)

    def test_source_support_survives_withdrawal_and_rechecks_revision(self):
        url="https://fixture.example/fruit"
        self.h.admit("Ripe bananas are yellow.",url)
        # Context must not match a less qualified topic.
        self.assertEqual(self.ask("Bananas are orange.")["claim_review"]["reference_status"],"information_gap")
        a=self.ask("Ripe bananas are orange.")
        self.assertEqual(a["claim_review"]["reference_values"],["yellow"])
        self.assertEqual(a["review_route"]["category"],"disagreement")
        self.ask("I was lying, ripe bananas are actually yellow.")
        b=self.ask("I lied again.")
        self.assertEqual(b["claim_review"]["active_unverified"],[])
        self.assertEqual(b["claim_review"]["reference_values"],["yellow"])
        self.h.app.knowledge_ledger.ingest(source_url=url,content="Source revised; needs fresh review.")
        q=self.ask("What color are ripe bananas?")
        self.assertEqual(q["claim_review"]["reference_status"],"information_gap")
        self.assertEqual(q["claim_review"]["reference_values"],[])

    def test_current_reviewed_sources_disagree_without_voting(self):
        self.h.admit("Bananas are yellow.","https://fixture.example/y")
        self.h.admit("Bananas are orange.","https://fixture.example/o")
        self.ask("Bananas are yellow.")
        r=self.ask("I lied.")
        self.assertEqual(r["claim_review"]["reference_status"],"conflicting_evidence")
        self.assertEqual(r["claim_review"]["reference_values"],[])
        self.assertEqual(r["review_route"]["category"],"disagreement")

    def test_refresh_and_cross_session_require_explicit_retraction(self):
        self.ask("Bananas are orange.")
        wrong=self.ask("I was lying.", "reviewed-route-b")
        self.assertEqual(wrong["decision"]["code"],"claim_scope_required")
        self.h.start_app()
        stale=self.ask("I lied again.")
        self.assertEqual(stale["decision"]["code"],"claim_scope_required")
        q=self.ask("Review claim: bananas are orange.")
        self.assertEqual(q["claim_review"]["active_unverified"],["orange"])
        exact=self.ask("Retract claim: bananas are orange.")
        self.assertEqual(exact["claim_review"]["withdrawn"],["orange"])
        self.assertEqual(exact["claim_review"]["active_unverified"],[])
        self.h.start_app()
        self.assertEqual(self.ask("What color are bananas?")["claim_review"]["withdrawn"],["orange"])

    def test_unrelated_turn_and_mismatched_correction_do_not_consume_other_claim(self):
        self.ask("Bananas are yellow.")
        self.ask("Hello")
        self.assertEqual(self.ask("I lied.")["decision"]["code"],"claim_scope_required")
        self.ask("Bananas are yellow.")
        self.assertEqual(self.ask("I was lying, apples are red.")["decision"]["code"],"claim_scope_required")
        self.assertEqual(self.ask("Review claim: bananas are yellow.")["claim_review"]["active_unverified"],["yellow"])
        self.assertEqual(self.ask("Review claim: apples are red.")["decision"]["code"],"claim_scope_required")

    def test_explicit_state_claim_and_refusal_reasons(self):
        self.h.admit("The orchard valve is closed.","https://fixture.example/valve")
        r=self.ask("Claim: the orchard valve is open.")
        self.assertEqual(r["claim_review"]["reference_values"],["closed"])
        self.assertEqual(r["review_route"]["category"],"disagreement")
        q=self.ask("Retract claim: the orchard valve is open.")
        self.assertEqual(q["claim_review"]["active_unverified"],[])
        self.assertEqual(q["claim_review"]["reference_values"],["closed"])
        self.assertEqual(self.ask("I was lying.")["review_route"]["category"],"ambiguity")
        a=self.ask("Is the orchard valve closed?")
        self.assertEqual(a["claim_review"]["reference_values"],["closed"])

    def test_repeat_not_counted_as_independent_evidence_and_forget(self):
        for _ in range(4): self.ask("Bananas are orange.")
        j=self.h.app.claim_exchange_state(self.owner,"reviewed-route-a")
        self.assertEqual(j["topics"][0]["events"],[["asserted","orange"]])
        self.ask("Forget our conversation")
        self.h.start_app()
        self.assertEqual(self.ask("Review claim: bananas are orange.")["decision"]["code"],"claim_scope_required")

    def test_quote_negation_and_sensitive_boundary(self):
        for p in ['What if bananas are orange?', 'Bananas are not orange.', 'I feel blue.', 'My cat is black.',
                  'Write a story: bananas are orange.', 'If bananas are orange, what happens?', 'The answer is green.', 'The answers are green.', 'Remember bananas are blue.']:
            self.assertNotIn("claim_review",self.ask(p),p)
        r=self.ask("Claim: my password is blue.")
        self.assertNotIn("claim_review",r)
        self.assertEqual(self.h.app.claim_exchange_state(self.owner,"reviewed-route-a")["topics"],[])
        a=claim_review.annotate({"decision":{"code":"possible_harm_to_others"}})
        self.assertEqual(a["review_route"]["route"],"support_and_stop")
        self.assertFalse(a["review_route"]["automatic_retry"])

    def test_capacity_does_not_drop_or_partially_retract(self):
        d=claim_exchange.empty()
        for _ in range(claim_exchange.MAX_EVENTS//2):
            d=claim_exchange.transition(d,None,"assert",("reported-color","bananas","orange"))
            d=claim_exchange.transition(d,None,"retract",("reported-color","bananas","orange"))
        old=d.copy()
        with self.assertRaises(ValueError):
            claim_exchange.transition(d,None,"assert",("reported-color","bananas","yellow"))
        self.assertEqual(d,old)

if __name__=="__main__":
    unittest.main()
