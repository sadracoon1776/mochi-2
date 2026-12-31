"""Compact provenance describes current dependence, never proof of truth."""
import unittest
from mochi.knowledge_confidence import ReviewedPremise,Justification,reason_snapshot

class ProofSourceShapeTests(unittest.TestCase):
    def snapshot(self,pairs,rules,focus=("goal",),conflicts=()):
        scope="proof-fixture"
        roots=tuple(ReviewedPremise(scope,claim,origin,"r",True) for claim,origin in pairs)
        return reason_snapshot(scope,roots,{origin:"r" for _,origin in pairs},
                               tuple(Justification(scope,claim,tuple(req)) for claim,req in rules),
                               conflicts,focus=focus)

    def test_shared_origin_across_alternative_paths_is_not_disjoint(self):
        s=self.snapshot([("a","common"),("b","left"),("c","right")],
                        [("goal",["a","b"]),("goal",["a","c"])])
        self.assertEqual(s.support_shape("goal"),{
            "proof_bases":2,"minimal_origin_sets":2,"min_origins":2,
            "shared_origin_count":1,"has_disjoint_origin_sets":False})

    def test_distinct_root_claims_from_same_origin_are_not_multiple_origins(self):
        s=self.snapshot([("a","same"),("b","same")],[("goal",["a","b"])])
        self.assertEqual(s.support_shape("goal"),{
            "proof_bases":1,"minimal_origin_sets":1,"min_origins":1,
            "shared_origin_count":1,"has_disjoint_origin_sets":False})

    def test_disjoint_origin_sets_only_describe_graph_structure(self):
        s=self.snapshot([("a","left"),("a","right")],[("goal",["a"])])
        self.assertEqual(s.support_shape("goal"),{
            "proof_bases":2,"minimal_origin_sets":2,"min_origins":1,
            "shared_origin_count":0,"has_disjoint_origin_sets":True})

    def test_conflict_or_missing_claim_has_no_shape(self):
        s=self.snapshot([("a","left"),("b","right")],[("goal",["a"])],
                        conflicts=(("a","b"),))
        self.assertIsNone(s.support_shape("a"))
        self.assertIsNone(s.support_shape("goal"))
        self.assertIsNone(s.support_shape("not-evaluated"))
