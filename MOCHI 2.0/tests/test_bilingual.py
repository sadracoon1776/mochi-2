"""Explicit, read-only language routes, held-out grammar and source integrity."""
import hashlib
import lzma
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi_model import bilingual, latin_reference
import test_reviewed_chat_reasoning as fixture


class LanguageTests(unittest.TestCase):
    def test_bounded_translation_and_unknown(self):
        for en,la in [
            ("The girls read the book.","Puellae librum legunt."),
            ("The teacher writes the letters.","Magister epistulas scribit."),
            ("The sailors carry the gifts.","Nautae dona portant."),
            ("The boy loves the queen.","Puer reginam amat."),
        ]:
            self.assertEqual(bilingual.translate(en,"en-la"),la)
            self.assertEqual(bilingual.translate(la,"la-en"),en)
        self.assertEqual(bilingual.translate("Puella legit librum.","la-en"),"The girl reads the book.")
        self.assertIsNone(bilingual.translate("The girl will go to Rome.","en-la"))
        self.assertIsNone(bilingual.translate("Puella librum legunt.","la-en"))

    def test_independent_semantic_holdout_and_no_training_material_from_reference(self):
        groups=[set(),set()]
        counts=[0,0]
        for key,en,la in bilingual.authored_pairs():
            idx=int(hashlib.sha256(repr(key).encode()).hexdigest(),16)%5==0
            groups[idx].add(key)
            counts[idx]+=1
            if idx and counts[idx]%53==1:
                self.assertEqual(bilingual.translate(en,"en-la"),la.capitalize()+".")
        self.assertFalse(groups[0]&groups[1])
        self.assertEqual(counts,[2996,844])

    def test_reference_integrity_and_homographs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/"reference";folder.mkdir()
            db=root/"fixture.sqlite3"
            with closing(sqlite3.connect(db)) as con, con:
                con.execute("CREATE TABLE entry(id TEXT PRIMARY KEY,lemma TEXT,headword TEXT,body TEXT)")
                con.executemany("INSERT INTO entry VALUES(?,?,?,?)",[
                    ("f1","liber1","liber1","free"),
                    ("f2","liber4","liber4","book"),
                    ("f3","puella","puella","a girl"),
                    ("f4","amo","amo","to love")])
            raw=db.read_bytes();pack=lzma.compress(raw)
            path=folder/latin_reference.PACK;path.write_bytes(pack)
            with patch.multiple(latin_reference,ARCHIVE_BYTES=len(pack),ARCHIVE_SHA256=hashlib.sha256(pack).hexdigest(),
                                DB_BYTES=len(raw),DB_SHA256=hashlib.sha256(raw).hexdigest()):
                self.assertEqual(len(latin_reference.lookup(root,"lĭber")),2)
                provenance=latin_reference.lookup_result(root,"Latin dictionary: liber")["language_reference"]
                self.assertEqual(provenance["entry_ids"],["f1","f2"])
                self.assertEqual(provenance["archive_sha256"],hashlib.sha256(pack).hexdigest())
                self.assertEqual(provenance["independent_sources_added"],0)
                self.assertEqual(latin_reference.lookup(root,"puellam")[0]["headword"],"puella")
                self.assertEqual(latin_reference.lookup(root,"amant")[0]["headword"],"amo")
                self.assertIn("no exact",latin_reference.handle(root,"Latin dictionary: unrecognized"))
                latin_reference._unpack.cache_clear()
                path.write_bytes(pack[:-1]+bytes([pack[-1]^1]))
                self.assertIn("safely checked",latin_reference.handle(root,"Latin dictionary: puella"))
            latin_reference._unpack.cache_clear()

    def test_actual_chat_read_only_and_existing_english(self):
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups)
        before=h.app.runtime.memory.records_for_agent("mochi-local")
        self.assertIn("Puella librum legit.",h.ask("Translate to Latin: The girl reads the book.")["text"])
        self.assertIn("won't invent",h.ask("Translate to Latin: A helicopter flew overhead.")["text"])
        self.assertIn("not installed",h.ask("Latin dictionary: puella")["text"])
        self.assertEqual(before,h.app.runtime.memory.records_for_agent("mochi-local"))
        self.assertIn("WordNet",h.ask("Define apple")["text"])


if __name__=="__main__": unittest.main()
