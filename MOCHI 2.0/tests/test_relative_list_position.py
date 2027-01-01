"""Turn-local ordered list proofs; no model, memory, or external facts."""
import random
import unittest

from mochi_model import offline_reasoning as reasoning

# Fixed grammar-conformance cases, generated independently of the implementation.
# Seed and vocabulary are public regression fixtures, not a blind holdout.
def cases():
    rng = random.Random(672901)
    vocab = ["cedar", "ivory", "amber", "tin", "opal", "red fox", "blue jay",
             "item-17", "copper", "birch", "slate", "plum", "quartz", "green vase"]
    forms = [
        ("The ordered list is: {body}. Which item immediately precedes {target}?", -1),
        ("A list contains {body}. Which item directly follows {target}?", 1),
        ("The list has {body}. Which item comes immediately before {target}?", -1),
        ("The ordered list is: {body}. Which item comes directly after {target}?", 1),
    ]
    for i in range(60):
        items = rng.sample(vocab, rng.randint(3, 8))
        template, direction = forms[i % len(forms)]
        target = rng.randrange(1, len(items)) if direction == -1 else rng.randrange(len(items)-1)
        body = ", ".join(items[:-1]) + (", and " if i % 3 == 0 else ", ") + items[-1]
        yield template.format(body=body, target=items[target]), items[target+direction], "relative"
    for i in range(30):
        items = rng.sample(vocab, rng.randint(3, 8))
        target = rng.randrange(len(items))
        yield f"The ordered list is: {', '.join(items)}. Which entry is at position {target+1}?", items[target], "index"
    # Recognized but unentailed: missing, ambiguous or boundary targets.
    for i in range(24):
        a,b,c = rng.sample(vocab,3)
        yield f"The ordered list is: {a}, {b}, {a}, {c}. Which item directly follows {a}?", None, "ambiguous"
        yield f"The ordered list is: {a}, {b}, {c}. Which item immediately precedes {a}?", None, "boundary"
        yield f"The ordered list is: {a}, {b}, {c}. Which item directly follows {c}?", None, "boundary"
        yield f"The ordered list is: {a}, {b}, {c}. Which item immediately precedes missing-label?", None, "missing"
    for query in (
        'The ordered list is: amber, jade, ivory. Which entry is at position 0?',
        'The ordered list is: amber, jade, ivory. Which entry is at position 4?',
    ):
        yield query, None, "boundary"
    # Outside the grammar: claims of uncertainty, conflicting input, quotation,
    # alternatives, vague adjacency, and a question about an unrelated thing.
    for query in (
        'Maybe the ordered list is: amber, jade, ivory. Which item immediately precedes jade?',
        'The ordered list is not: amber, jade, ivory. Which item immediately precedes jade?',
        'The ordered list is: amber, jade or ivory, tin. Which item directly follows amber?',
        'The ordered list is: amber, not jade, ivory. Which item directly follows amber?',
        'The ordered list is: amber, jade, ivory. The order changed. Which item directly follows jade?',
        'The ordered list is: amber, jade, ivory. The ordered list is: ivory, jade, amber. Which item directly follows jade?',
        'A set contains amber, jade, ivory. Which item directly follows jade?',
        'Someone claimed the ordered list is: amber, jade, ivory. Which item directly follows jade?',
        'The ordered list is: amber, jade, ivory. Which item is somewhere after amber?',
        'The ordered list is: amber, jade, ivory. Which item might directly follow jade?',
        'The ordered list is: amber, jade, ivory. Which item directly follows jade in the other list?',
    ):
        yield query, None, "out-of-scope"


class RelativeListPositionTests(unittest.TestCase):
    def test_explicit_order_and_contrastive_negatives(self):
        for query, expected, group in cases():
            with self.subTest(query=query):
                proof = reasoning.solve(query)
                if expected is None:
                    self.assertTrue(proof is None or proof.status != "supported", proof)
                else:
                    self.assertIsNotNone(proof, query)
                    self.assertEqual((proof.operation, proof.status, proof.answer),
                                     ("sequence", "supported", expected))
                    self.assertTrue(proof.evidence)
                    self.assertIn("supplied", proof.detail())

    def test_original_index_and_state_still_work(self):
        for q, a in (
            ("A list has pearl, silver, gold. What is the second item?", "silver"),
            ("The switch is off. Toggle it. What is its final state?", "on"),
        ):
            self.assertEqual(reasoning.solve(q).answer, a)


if __name__ == "__main__":
    unittest.main()
