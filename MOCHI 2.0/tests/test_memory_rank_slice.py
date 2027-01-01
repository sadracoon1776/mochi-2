"""Rank the same owner concepts while retaining only matched query terms."""
import math
import random
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from mochi import consolidation,retrieval
from mochi.core import MemoryStore,atomic_json_write


def legacy(store,owner,message,records=None):
    concepts=consolidation.compile_owned(store,owner,records)
    query=retrieval.words(message)
    if not query:return []
    tokenized=[];seen=Counter()
    for concept in concepts:
        variants=[(r,retrieval.words(f"{r.get('content','')} {' '.join(r.get('tags',[]))}")) for r in concept.records]
        seen.update(set().union(*(words&query for _,words in variants)))
        tokenized.append((concept,variants))
    scored=[]
    for concept,variants in tokenized:
        best=None
        for record,tokens in variants:
            semantic=consolidation.eligible(record,owner) and consolidation.meaning_match(message,record)
            found=tokens&query
            associated=bool(retrieval.associative_matches(query,tokens))
            score=sum(math.log(1+len(concepts)/seen[word]) for word in found)
            if not score and not semantic and not associated:continue
            order=(bool(semantic),bool(found),round(score,6),associated,record.get("trust")=="local",str(record.get("created_at","")))
            if best is None or order>best[0]:best=(order,record)
        if best:scored.append((best[0],concept,best[1]))
    return [(concept,record) for _,concept,record in sorted(scored,key=lambda row:row[0],reverse=True)]


def project(ranked):
    return [(c.concept_id,c.variant_count,r["memory_id"]) for c,r in ranked]


class MemoryRankSliceTests(unittest.TestCase):
    def test_semantic_only_and_associative_only_candidates_survive(self):
        rows=[
            {"memory_id":"mem-color","agent_id":"owner","category":"lesson","trust":"local",
             "content":"What is the color of X? = blue","tags":[],"source":"fixture"},
            {"memory_id":"mem-routine","agent_id":"owner","category":"note","trust":"local",
             "content":"My routine is to visit the pond.","tags":[],"source":"fixture"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            store=MemoryStore(Path(tmp)/"memory.json");atomic_json_write(store.path,rows)
            before=store.path.read_bytes()
            self.assertFalse(retrieval.words("What colour is X?")&retrieval.words(rows[0]["content"]))
            self.assertFalse(retrieval.words("workflow")&retrieval.words(rows[1]["content"]))
            self.assertEqual([r["memory_id"] for _,r in consolidation.ranked(store,"owner","What colour is X?")],["mem-color"])
            self.assertEqual([r["memory_id"] for _,r in consolidation.ranked(store,"owner","workflow")],["mem-routine"])
            self.assertEqual(store.path.read_bytes(),before)

    def test_question_frame_is_computed_once_per_lookup(self):
        from unittest.mock import patch
        rows=[{"memory_id":f"mem-{i}","agent_id":"owner","category":"note","trust":"local",
               "content":f"I like marker {i}.","source":"fixture","tags":[]} for i in range(20)]
        with tempfile.TemporaryDirectory() as tmp:
            store=MemoryStore(Path(tmp)/"memory.json");atomic_json_write(store.path,rows)
            before=store.path.read_bytes()
            with patch.object(consolidation,"question_signature",wraps=consolidation.question_signature) as parse:
                consolidation.ranked(store,"owner","What do I like?")
                parse.assert_called_once_with("What do I like?")
                consolidation.ranked(store,"owner","What do I like?")
                self.assertEqual(parse.call_count,2)  # not a cross-turn cache
            self.assertEqual(store.path.read_bytes(),before)

    def test_skip_note_parse_only_when_semantic_match_impossible(self):
        from unittest.mock import patch
        row={"memory_id":"cap","agent_id":"owner","category":"note","trust":"local",
             "content":"The capital of testland is cedar.","source":"fixture","tags":[]}
        with patch.object(consolidation,"note_signature",wraps=consolidation.note_signature) as parse:
            for question in ("What do I like?", "Define cedar", "What color is cedar?"):
                self.assertFalse(consolidation.meaning_match(question,row))
            parse.assert_not_called()
            self.assertTrue(consolidation.meaning_match("What is the capital of testland?",row))
            parse.assert_called_once_with(row["content"])

        storage=dict(row,content="I keep my keys in the bowl.")
        self.assertTrue(consolidation.meaning_match("Where do I keep my keys?",storage))
        self.assertFalse(consolidation.meaning_match("Where do I keep my coins?",storage))
        lesson=dict(row,category="lesson",content="Define cedar = a tree")
        self.assertTrue(consolidation.meaning_match("What does cedar mean?",lesson))
        self.assertFalse(consolidation.meaning_match("Define pine",lesson))

    def test_frequency_counts_concepts_not_repeated_wordings(self):
        rows=[{"memory_id":f"mem-{i}","agent_id":"owner","category":"note","trust":"local",
               "content":content,"source":"fixture","tags":[],"created_at":f"2026-12-31T00:00:0{stamp}Z"}
              for i,(content,stamp) in enumerate((("I like cedar tea.",3),
                  ("Cedar tea is something I like.",4),("I enjoy cedar tea.",5),
                  ("I like almond milk.",1)))]
        with tempfile.TemporaryDirectory() as tmp:
            store=MemoryStore(Path(tmp)/"memory.json");atomic_json_write(store.path,rows)
            ranked=consolidation.ranked(store,"owner","cedar almond")
            self.assertEqual([r["memory_id"] for _,r in ranked],["mem-2","mem-3"])
            self.assertEqual([c.variant_count for c,_ in ranked],[3,1])
            self.assertEqual(project(ranked),project(legacy(store,"owner","cedar almond")))

    def test_rank_matches_original_for_mixed_owner_and_context_variants(self):
        rng=random.Random(587451)
        rows=[]
        phrases=["I like cedar tea.","Cedar tea is something I like.","I dislike mint tea.",
                 "I left my keys in the bowl at home.","I work at the library.",
                 "The notebook is on the shelf today.","My sister studies chemistry.",
                 "I do not like blue shirts.","The copper clock is not broken."]
        for i in range(220):
            rows.append({"memory_id":f"mem-fixture-{i}","agent_id":"other" if i%7==0 else "owner",
                         "category":"superseded" if i%11==0 else "note","trust":"untrusted" if i%13==0 else "local",
                         "content":rng.choice(phrases) if i<80 else f"Fixture {i} "+rng.choice(phrases),
                         "source":"fixture","tags":[rng.choice(["home","work","life"])],
                         "created_at":f"2026-12-31T00:{i%60:02}:00Z"})
        questions=["What do I like?","Where are my keys at home?","Where do I work?",
                   "What does my sister study?","Where is my notebook today?",
                   "today work","library","copper clock","yellow","zzzz",""]
        questions += [rng.choice(["what do I remember","show my","where is","how often"])+" "+rng.choice(["bowl","cedar tea","library","shelf","blue shirts","work","clock","thing"])+"?" for _ in range(50)]
        with tempfile.TemporaryDirectory() as tmp:
            store=MemoryStore(Path(tmp)/"memory.json")
            atomic_json_write(store.path,rows)
            before=store.path.read_bytes()
            for subset in (None,[r for r in rows if r["agent_id"]=="owner" and "notebook" not in r["content"]]):
                for question in questions:
                    with self.subTest(question=question,filtered=subset is not None):
                        old=legacy(store,"owner",question,subset)
                        new=consolidation.ranked(store,"owner",question,records=subset)
                        self.assertEqual(project(new),project(old))
                        self.assertTrue(all(r["agent_id"]=="owner" for _,r in new))
                        self.assertTrue(all(r["category"]!="superseded" for _,r in new))
            self.assertEqual(store.path.read_bytes(),before)
