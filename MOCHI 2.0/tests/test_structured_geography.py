"""Pinned, read-only country/capital and conventional geometry/heritage facts."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from mochi_model import academy,reference_preflight as refs
import test_reviewed_chat_reasoning as fixture

class GeographicTable(unittest.TestCase):
    def test_pin_unique_values_and_canonical_links(self):
        self.assertEqual(refs.verify_geography(),refs.GEOGRAPHY_ROW[0])
        self.assertEqual(refs.geography_code_pin((refs.ROOT / refs.PREFLIGHT_PATH).read_bytes()),refs.GEOGRAPHY_ROW)
        raw=(academy.ROOT/"geography.json").read_bytes()
        self.assertNotIn(b"http",raw.lower())
        info,lookup=academy._geography()
        self.assertEqual(len(info["countries"]),163)
        self.assertEqual(len(info["role_sets"]),1)
        self.assertEqual(info["countries"]["AGO"]["foundation_card"],"F145")
        self.assertNotIn("capital",info["countries"]["AGO"])
        for row in info["countries"].values():
            for name in [row["name"],*row["aliases"]]:
                self.assertIs(lookup[name.casefold().replace("’","'")],row)
        for name in ("What is the capital of France?","Which city serves as the national capital of France?","Name France's capital city"):
            self.assertEqual(academy.foundation_direct(name),"Paris is the capital of France.")
        self.assertIn("not ranked",academy.foundation_direct("List the seven new wonders selected in 2007"))
        self.assertIn("Other conventions",academy.foundation_direct("Name the seven continents"))
        self.assertEqual(academy.foundation_direct("How many sides does a pentagon have?"),"A pentagon has 5 straight sides.")
        self.assertIn("Cape Town",academy.foundation_direct("Which city is South Africa's legislative capital?"))
        self.assertIsNone(academy.foundation_direct("What is South Africa's economic capital?"))

    def test_unrelated_no_geography_io_and_controls(self):
        with patch.object(academy,"_geography",wraps=academy._geography) as load:
            for q in ("What is a prime number?","What is my favorite thing?","Who are you?","How do I make bread?",
                      "Hello","Name the largest city of France",'"What is the capital of France?"',
                      "What is not the capital of France?","What is the capital of France and my password?",
                      "What is its capital city?","What was the capital of France in 1750?"):
                self.assertIsNone(getattr(academy.foundation_direct(q),"geo_key",None),q)
            # Some syntactically matching but unbound/mixed entity names require one
            # bounded table read; unrelated text must not touch it.
            before=load.call_count
            for q in ("Hello","What is a prime number?","What is the best new song?","How do I cook rice?")*10:
                academy.foundation_direct(q)
            self.assertEqual(load.call_count,before)
        for q in ("What is the capital of Bolivia?","What is the capital of Sri Lanka?",
                  "What is the capital of Georgia?","What is the capital of the Moon?"):
            self.assertIsNone(academy.foundation_direct(q),q)

    def test_warm_tamper_and_code_pin(self):
        with tempfile.TemporaryDirectory() as root:
            r=Path(root)
            for name in (refs.FOUNDATIONS_PATH,refs.FOUNDATIONS_MANIFEST,refs.GEOGRAPHY_PATH):
                dst=r/name;dst.parent.mkdir(parents=True,exist_ok=True)
                dst.write_bytes((Path(refs.ROOT)/name).read_bytes())
            with patch.object(academy,"ROOT",r/refs.GEOGRAPHY_PATH.rsplit("/",1)[0]):
                q="What is the capital of France?"
                self.assertIn("Paris",academy.foundation_direct(q))
                p=r/refs.GEOGRAPHY_PATH
                p.write_bytes(p.read_bytes().replace(b'"Paris"',b'"Lyon!"'))
                self.assertIsNone(academy.foundation_direct(q))
                with self.assertRaises(ValueError):refs.verify_geography(r)
        self.assertIsNone(refs.geography_code_pin(b"x=1\n"))
        with self.assertRaises(ValueError):
            refs.geography_code_pin((refs.ROOT / refs.PREFLIGHT_PATH).read_bytes()+b"\nGEOGRAPHY_ROW=(1,'x')")

class GeographicHTTP(unittest.TestCase):
    def setUp(self):
        self.host=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        self.host.setUp();self.addCleanup(self.host.doCleanups)
    def test_local_fact_source_and_no_writes(self):
        bank=self.host.app.runtime.memory.path
        before=(bank.read_bytes(),bank.stat().st_mtime_ns) if bank.exists() else None
        out=self.host.ask("Which city serves as France's national capital?",session="geo-proof")
        self.assertIn("Paris",out["text"])
        self.assertNotIn("World Bank",out["text"])
        source=self.host.ask("What is your source?",session="geo-proof")
        self.assertIn("World Bank",source["text"])
        self.assertEqual((bank.read_bytes(),bank.stat().st_mtime_ns) if bank.exists() else None,before)
        self.assertEqual(self.host.adapter.calls,0)
    def test_owner_teaching_and_reviewed_path_not_bypassed(self):
        # A deliberately false owner lesson remains a lesson, not truth.
        self.host.ask("Teach: What is the capital of France? = Lyon")
        out=self.host.ask("Which city serves as France's national capital?")
        self.assertIn("You taught me",out["text"])
        self.assertIn("Academy",out["text"])
        self.assertIn("not verified fact",out["text"])
        # Reviewed path has precedence; it must not silently be bypassed by panel.
        self.host.admit("The capital of Sweden is Stockholm.","https://fixture.example/sweden")
        out=self.host.ask("Which city serves as Sweden's national capital?")
        self.assertEqual(out["reasoning"]["source"],"reviewed_reference")
        self.assertEqual(out["reasoning"]["status"],"supported")
