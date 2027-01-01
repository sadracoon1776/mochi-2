import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from mochi_model import sumerian_reference as s,talk,bilingual
from mochi.application import MochiApplication
from run import build_runtime
class SumerianReference(unittest.TestCase):
    def test_lookup_direction_and_ambiguity(self):
        self.assertIn("king",s.handle("Sumerian lookup: lugal"))
        self.assertIn("o0033341",s.handle("Translate Sumerian to English: lu2-gal"))
        self.assertIn("ninda",s.handle("Sumerian word for: bread"))
        v=s.handle("Sumerian lookup: e₂");self.assertIn("house",v);self.assertIn("water",v);self.assertIn("leave",v)
        self.assertEqual(v,s.handle("Sumerian lookup: e2"))
        self.assertIn("seed-funnel",s.handle("Sumerian lookup: ninda"))
        self.assertIn("not a contextual translation",v)
    def test_structured_alternatives_do_not_assert_contextual_equivalence(self):
        state,data=s.interpretation("e2","sux","la")
        self.assertEqual(state,"matched")
        self.assertEqual(data["candidate_count"],4)
        self.assertTrue(data["multiple_entries"])
        self.assertTrue(data["multiple_selected_senses"])
        self.assertFalse(data["context_resolved"])
        self.assertFalse(data["complete_sense_inventory"])
        self.assertEqual(data["sign_evidence"]["license"],"CC0")
        self.assertEqual(data["sign_evidence"]["url"],s.SIGN_EVIDENCE["e₂"])
        self.assertEqual(data["provenance"]["license"],"CC BY-SA 3.0")
        rows={row["entry_id"]:row for row in data["candidates"]}
        self.assertEqual(set(rows),{"o0026529","o0023102","o0026543","o0023784"})
        self.assertEqual(rows["o0026529"]["match_basis"],["selected_writing"])
        self.assertEqual(rows["o0026529"]["source_url"],s.ARTICLE_BASE+"o0026529")
        self.assertEqual(rows["o0026543"]["mapped_guides"],[{"english":"leave","equivalent":None}])
        self.assertIn("no preferred reading",s.render_interpretation(data))
        self.assertEqual(s.interpretation("e₂","sux","la"),(state,data))
        ninda=s.interpretation("ninda","sux","en")[1]
        bull=next(row for row in ninda["candidates"] if row["entry_id"]=="o0036242")
        self.assertEqual(bull["match_basis"],["citation_form"])
        ninda2=s.interpretation("ninda2","sux","en")[1]
        self.assertEqual(ninda2["candidate_count"],2)
        self.assertEqual(ninda2["sign_evidence"]["license"],"CC0")
        self.assertTrue(all(row["match_basis"]==["selected_writing"] for row in ninda2["candidates"]))

    def test_reverse_guides_separate_matched_meaning_from_other_entry_senses(self):
        for text,source,expected in (("house","en","house"),("casa","it","house"),("domus","la","house")):
            state,data=s.interpretation(text,source,"sux")
            self.assertEqual(state,"matched")
            self.assertFalse(data["multiple_entries"])
            row=data["candidates"][0]
            self.assertEqual(row["matched_english_guides"],[expected])
            self.assertEqual(row["english_guide_words"],["house","temple"])
            self.assertIn("Other listed senses are entry information",s.render_interpretation(data))
        for text,source,target in (("no house","en","sux"),("non casa","it","sux"),
                                  ("non domus","la","sux"),("nu-lugal","sux","en"),
                                  ("e₉","sux","en"),("e₂? ninda","sux","la")):
            state,data=s.interpretation(text,source,target)
            self.assertNotEqual(state,"matched");self.assertIsNone(data)
        with patch.object(s,"GUIDE_EQUIVALENTS",s.GUIDE_EQUIVALENTS[:-1]):
            self.assertEqual(s.interpretation("e2","sux","it"),("integrity_failed",None))
    def test_missing_unsupported_and_integrity(self):
        self.assertIn("won't guess",s.handle("Sumerian lookup: xyzzy"))
        self.assertIn("not translate sentences",s.handle("Translate to Sumerian: the girl reads the book"))
        self.assertIsNone(s.handle("Translate to Latin: hello"))
        self.assertIsNone(s.handle("Translate to English: puella librum legit"))
        self.assertIn("Puella",bilingual.handle("Translate to Latin: the girl reads the book"))
        with patch.object(s,"ROWS",s.ROWS[:-1]):
            self.assertIn("integrity check",s.handle("Sumerian lookup: lugal"))
    def test_native_reference_no_learning(self):
        class NoCall:
            def generate(self,**kw):raise AssertionError("model must not run")
        with tempfile.TemporaryDirectory() as t,patch.dict('os.environ',{'MOCHI_BRAIN':'off','MOCHI_OFFLINE_LOCK':'1'}):
            app=MochiApplication(build_runtime(Path(t)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=NoCall(),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            before=app.runtime.memory.records_for_agent("mochi-local")
            for q,expected in (("Sumerian lookup: lugal","king"),("Sumerian word for: head","saŋ"),("Sumerian lookup: qwerty","won't guess"),("Translate to Latin: hello","Salve")):
                r=talk.respond(app,"mochi-local",q,session_id="sumerian-stock")
                self.assertIn(expected,r["text"])
                if "Sumerian" in q:self.assertTrue(r["private_turn"]);self.assertFalse(r["history_retained"])
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),before)
