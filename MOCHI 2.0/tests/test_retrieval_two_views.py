"""Candidate lexical projection must not rewrite original quoted evidence."""
import random
import tempfile
import unittest
from pathlib import Path
from mochi.application import MochiApplication
from mochi import retrieval, consolidation
from unittest.mock import patch
from mochi_model import documents
from run import build_runtime

class RetrievalTwoViewsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.app=MochiApplication(build_runtime(Path(self.tmp.name)))
        self.root=documents.folder(self.app);self.root.mkdir(parents=True,exist_ok=True)
    def add(self,title,body):
        (self.root/(title+".txt")).write_text(body,encoding="utf-8")
    def test_projection_equivalence_for_candidate_terms(self):
        rng=random.Random(93214);terms=["the","and","however","therefore","not","or","s","class","boxes","berries","is","opaque","actor","theirs","dishes","it's","quoted","status"]
        for _ in range(120):
            data=" ".join(rng.choices(terms,k=100));wanted=documents._words(" ".join(rng.sample(terms,4)))
            self.assertEqual(documents._matched_words(data,wanted),documents._words(data)&wanted)
        self.assertEqual(documents._words("the and so, however therefore"),set())
    def test_stopword_only_owner_rank_does_not_compile_or_scan(self):
        self.assertEqual(retrieval.rank([object()],"the and so,"),[])
        with patch.object(consolidation,"compile_owned",side_effect=AssertionError("No anchor; no archive compilation")):
            self.assertEqual(consolidation.ranked(None,"mochi-local","the and so,"),[])
        self.assertEqual(retrieval.words("the and so, oak"),{"oak"})
        # Semantic signatures still distinguish explicit polarity.
        self.assertNotEqual(consolidation.note_signature("I like tea"),consolidation.note_signature("I do not like tea"))

    def test_exact_quotes_keep_negation_conjunction_and_title(self):
        self.add("The And So","Unique title proof. It is an original passage.")
        self.add("Ledger A","The lamp is not on. Rhea and Marius wrote a report.")
        self.add("Ledger B","The lamp is on. Rhea or Marius may have written a report.")
        self.add("Catalogue","The catalogue includes a catapult.")
        for query,expected in [('"The And So"',"The And So"),("‘The And So’","The And So"),
                               ("'The And So'","The And So"),('"lamp is not on"',"Ledger A"),
                               ('"lamp is on"',"Ledger B"),('"Rhea and Marius"',"Ledger A"),
                               ('"Rhea or Marius"',"Ledger B")]:
            result=documents.passages(self.app,query)
            self.assertEqual(result[0][0],expected,query)
        self.assertEqual(documents.passages(self.app,'"cat"'),[])
        self.assertEqual(documents.passages(self.app,'"The And So,"'),[])
        self.assertEqual(documents.passages(self.app,'"Rhea not Marius"'),[])
        self.assertEqual(documents.passages(self.app,'"summary of document 1"'),[])
    def test_rank_filters_transitions_without_rewriting_passage(self):
        self.add("Noise","However therefore meanwhile. The tray is empty.")
        self.add("Recipe","However, the sorghum cake is served with honey.")
        self.assertEqual(documents.passages(self.app,"however therefore meanwhile"),[])
        answer=documents.passages(self.app,"however therefore sorghum")
        self.assertEqual(answer[0],("Recipe","However, the sorghum cake is served with honey."))
        self.assertEqual(self.app.runtime.memory.records_for_agent("mochi-local"),[])
if __name__=="__main__":
    unittest.main()
