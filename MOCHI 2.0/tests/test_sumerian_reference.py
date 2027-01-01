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
