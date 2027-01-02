"""Verified original Italian editions, session navigation, and source locators."""
import gzip
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from mochi_model import academy, reference_preflight as refs, library_search
import test_reviewed_chat_reasoning as fixture

class ItalianAcademy(unittest.TestCase):
    def test_archive_and_all_exact_locators(self):
        root=refs.ROOT
        self.assertEqual(refs.verify_italian(root),262935)
        with zipfile.ZipFile(root/refs.ITALIAN_PATH) as z:
            self.assertEqual(set(z.namelist()),refs.ITALIAN_MEMBERS)
            rows=json.loads(z.read("catalog.json"))["books"]
            self.assertEqual(len(rows),2)
            for row in rows:
                self.assertEqual(hashlib.sha256(gzip.decompress(z.read(row["file"]))).hexdigest(),row["raw_sha256"])
                ident=row["id"]
                self.assertEqual(academy.catalog()[ident]["language"],"it")
                raw=academy._text(ident)
                for section in academy.italian_sections(ident,raw):
                    response=academy.italian_section_reference(ident,section["number"],section["kind"])
                    self.assertIn(f"Printed edition page {section['printed_page']}",response)
                    self.assertIn("Verified opening passage",response)
                    self.assertIn(section["display_heading"],response)
                self.assertIn("does not appear",academy.italian_section_reference(ident,99))
        self.assertEqual(len(academy._pages("liberty-it")),222)
        self.assertEqual(len(academy._pages("storia-scienze-it")),249)
        self.assertNotEqual(academy._text("liberty"),academy._text("liberty-it"))
        self.assertIn("not chapters",academy.italian_section_reference("storia-scienze-it",1,"chapter"))

    def test_search_receipts_use_source_sections(self):
        for ident,query,unit,n in [
            ("liberty-it","LA LIBERTÀ DI PENSIERO E DI DISCUSSIONE","chapter",2),
            ("storia-scienze-it","LA SCIENZA NEL PERIODO ROMANO","section",4)]:
            hits=[h for h in library_search.Search(None,query)._academy() if h and h.kind==f"Academy {unit}"]
            match=[h for h in hits if f"Book: {ident} {unit} {n}" in h.location]
            self.assertEqual(len(match),1)
            self.assertIn("printed page",match[0].location)
            self.assertIn("edition SHA-256",match[0].receipt)

    def test_cold_chat_recall_section_and_reopen(self):
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups)
        for query in ("La libertà","Recall: La libertà","La libertà — John Stuart Mill; trad. Arnaldo Agnelli (1911)"):
            result=h.ask(query)
            self.assertIn("Reader page 1/222",result["text"])
            self.assertTrue(result.get("reference_only"),result)
        self.assertIn("printed page 21",h.ask("what chapters does it have?")["text"])
        self.assertIn("Printed edition page 21",h.ask("chapter 2")["text"])
        self.assertIn("Reader page 222/222",h.ask("Book: liberty-it 222")["text"])
        self.assertIn("Reader page 1/249",h.ask("Storia delle scienze ad uso dei licei scientifici")["text"])
        self.assertIn("Section 8:",h.ask("list sections")["text"])
        self.assertIn("Printed edition page 51",h.ask("section 4")["text"])
        self.assertIn("not chapters",h.ask("chapter 4")["text"])
        self.assertIn("Printed edition page 51",h.ask("Book: storia-scienze-it section 4","fresh-session")["text"])
        self.assertIn("OF THE LIBERTY OF THOUGHT AND DISCUSSION",h.ask("On Liberty")["text"]+h.ask("chapter 2")["text"])
        self.assertEqual(h.adapter.calls,0)

    def test_tampered_archive_cannot_return_reading(self):
        raw=(refs.ROOT/refs.ITALIAN_PATH).read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            shelf=root/"mochi_model/academy_data";shelf.mkdir(parents=True)
            (shelf/"catalog.json").write_bytes((academy.ROOT/"catalog.json").read_bytes())
            (root/"packs").mkdir()
            companion=root/refs.ITALIAN_PATH
            companion.write_bytes(raw)
            with patch.object(academy,"ROOT",shelf):
                self.assertIn("Reader page",academy.read("liberty-it"))
                companion.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
                with self.assertRaises(ValueError):academy.read("liberty-it")
                with self.assertRaises(ValueError):refs.verify_italian(root)
