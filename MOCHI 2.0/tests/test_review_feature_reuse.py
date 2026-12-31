"""Reviewer uses one ephemeral parse per distinct visited statement."""
import random
import unittest
from unittest.mock import patch
from mochi_model import brain, knowledge
from mochi.knowledge_reconciliation import _possible_conflict

class ReviewFeatureReuse(unittest.TestCase):
    def setUp(self):
        self.labels=["east","west","north","south","garden","kitchen","basement","attic","hall","studio"]
        self.rows=tuple(knowledge.ReviewClaim(f"The {x} room valve is open.","one source",
                         (f"https://example.test/{i}",)) for i,x in enumerate(self.labels))
        self.question="According to my reviewed sources, which room valve is open?"
    def test_no_conflict_parses_each_claim_once_per_review(self):
        draft=" ".join(f"The {self.labels[i%10]} room valve is open." for i in range(60))
        with patch.object(knowledge,"_conflict_features",wraps=knowledge._conflict_features) as feature:
            first=brain._review_draft(self.question,draft,"",[],claims=self.rows)
            count=feature.call_count
            second=brain._review_draft(self.question,draft,"",[],claims=self.rows)
            self.assertEqual(first,second)
            self.assertEqual(count,10 * (60 + 1))
            self.assertEqual(feature.call_count,2*count)
        self.assertFalse(first.evidence)
    def test_matches_original_conflict_predicate_for_fresh_rows(self):
        rng=random.Random(205342)
        for i in range(200):
            rows=tuple(rng.sample(self.rows,rng.randrange(1,11)))
            sentences=[f"The {rng.choice(self.labels)} room valve is {rng.choice(['open','closed','not open','not closed'])}." for _ in range(rng.randrange(1,61))]
            expected=any(_possible_conflict(row.statement,sentence) for row in rows for sentence in sentences)
            result=knowledge.scrutinize_response(self.question," ".join(sentences),claims=rows)
            found=any("contradict a relevant reviewed claim" in item for item in result)
            self.assertEqual(found,expected,i)
    def test_early_conflict_remains_short_circuited(self):
        draft="The east room valve is closed. "+" ".join(f"The {x} room valve is open." for x in self.labels)
        with patch.object(knowledge,"_conflict_features",wraps=knowledge._conflict_features) as feature:
            result=knowledge.scrutinize_response(self.question,draft,claims=self.rows)
        self.assertEqual(feature.call_count,2)
        self.assertTrue(any("contradict a relevant reviewed claim" in item for item in result))

