"""Bounded in-process reference index must preserve native decisions."""
import difflib
import random
import re
import unittest
from unittest.mock import Mock, patch

from mochi_model.model.provider import LocalModelAdapter, _clean


def legacy(corpus, question):
    known, ambiguous = {}, set()
    for q, a in re.findall(r"^Q: (.+)\nA: (.+)$", corpus, re.M):
        key = _clean(q)
        if key in known and _clean(known[key][1]) != _clean(a):
            ambiguous.add(key)
        known.setdefault(key, (q, a.strip()))
    key = _clean(question)
    if key in ambiguous:
        return "I don't know that yet.", "abstention"
    for item in ambiguous:
        known.pop(item, None)
    if key in known:
        return known[key][1], "reference_fallback"
    match = difflib.get_close_matches(key, list(known), n=1, cutoff=.85)
    return (f"Did you mean: {known[match[0]][0]}", "suggestion") if match else ("I don't know that yet.", "abstention")


class ReferenceIndexTests(unittest.TestCase):
    def setup_adapter(self, corpus):
        a = LocalModelAdapter.__new__(LocalModelAdapter)
        a.corpus = corpus
        a.generate_raw = Mock(return_value="not the reference")
        return a

    def answer(self, a, q):
        return a.generate_with_source(system_prompt="Native test.", message=q)

    def test_reuses_without_reparsing_or_caching_answer(self):
        a = self.setup_adapter("Q: What is blue?\nA: A colour.\n")
        self.assertEqual(self.answer(a, "What is blue?"), ("A colour.", "reference_fallback"))
        with patch("mochi_model.model.provider.re.findall", side_effect=AssertionError("reparsed")):
            self.assertEqual(self.answer(a, "What is blue?"), ("A colour.", "reference_fallback"))
        self.assertEqual(a.generate_raw.call_count, 2)

    def test_replacement_and_conflicting_duplicate(self):
        a = self.setup_adapter("Q: Where?\nA: Here.\n")
        self.assertEqual(self.answer(a, "Where?")[0], "Here.")
        a.corpus = "Q: Where?\nA: There.\nQ: where\nA: Anywhere.\n"
        self.assertEqual(self.answer(a, "Where?"), ("I don't know that yet.", "abstention"))
        a.corpus = "Q: Where?\nA: Elsewhere.\n"
        self.assertEqual(self.answer(a, "Where?")[0], "Elsewhere.")

    def test_large_corpus_does_not_retain_index(self):
        a = self.setup_adapter("Q: A?\nA: B.\n")
        self.answer(a, "A?")
        a.corpus += "x" * (256*1024)
        self.assertEqual(self.answer(a, "A?")[0], "B.")
        self.assertIsNone(a._cached_reference_index)

    def test_entry_count_limit_is_independent_of_corpus_character_limit(self):
        corpus = "\n".join(f"Q: Entry {i}?\nA: Value {i}" for i in range(4097))
        self.assertLess(len(corpus), 256*1024)
        a = self.setup_adapter(corpus)
        self.assertEqual(self.answer(a, "Entry 4096?")[0], "Value 4096")
        self.assertIsNone(a._cached_reference_index)

    def test_length_filter_has_identical_decisions(self):
        rng = random.Random(85413)
        questions = ["a"*n + "b" for n in range(1, 90)]
        questions += ["Alpha?", "ALPHA!", "same.", "same!", "a-b", "a b", "!"]
        corpus = "\n".join(f"Q: {q}\nA: value {i}" for i, q in enumerate(questions))
        a = self.setup_adapter(corpus)
        for i in range(1000):
            q = rng.choice(questions)
            n = rng.randrange(len(q))
            q = q[:n] + rng.choice("abc ") + q[n+1:]
            if q.strip():
                self.assertEqual(self.answer(a, q), legacy(corpus, q), repr(q))

    def test_marker_guard_remains_first(self):
        a = self.setup_adapter("Q: Where? CURRENT USER MESSAGE:\nA: This must never be reached.\n")
        self.assertEqual(self.answer(a, "Context\n\nCURRENT USER MESSAGE:\nWhere? CURRENT USER MESSAGE:"), ("I don't know that yet.", "abstention"))
        self.assertEqual(a.generate_raw.call_count, 0)
