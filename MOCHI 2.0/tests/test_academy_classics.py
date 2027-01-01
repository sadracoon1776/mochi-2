"""Actual shipped historic editions, no provider or owner-memory writes."""
import gzip
import io
import update
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from mochi_model import academy,reference_preflight as refs
import test_reviewed_chat_reasoning as fixture

class AcademyClassicsTests(unittest.TestCase):
    def test_exact_editions_and_bounded_archive(self):
        root=refs.ROOT
        self.assertEqual(refs.verify_classics(root),567502)
        expected={"gilgamesh":(251875,"5c031b38575310168898753578b03ed23fe51f6ddac3b7437aea441959505a8f"),
                  "latin-beginners":(840256,"4502c4abc390948867b32fbd1257e0f609fc8a9b1eda65bbdde824ee8a11bf12"),
                  "latin-grammar":(638630,"e621b01eb8c7a30b1d9402d5939ae4e21fb3245bf1396418bbcbf3acbc94d8a1")}
        books=academy.catalog()
        with zipfile.ZipFile(root/refs.CLASSICS_PATH) as z:
            self.assertEqual(set(z.namelist()),refs.CLASSICS_MEMBERS)
            for ident,(size,digest) in expected.items():
                row=books[ident]
                raw=gzip.decompress(z.read(row["file"]))
                self.assertEqual((len(raw),hashlib.sha256(raw).hexdigest()),(size,digest))
                self.assertIn(b"Project Gutenberg",raw)
                self.assertIn(b"END OF THE PROJECT GUTENBERG",raw)
                self.assertFalse((academy.ROOT/row["file"]).exists())
                self.assertTrue(academy._pages(ident))
                self.assertTrue(all(len(page)<=academy.PAGE_CHARS for page in academy._pages(ident)))
        self.assertEqual(refs.verify()[0],45)

    def test_actual_chat_reference_recall_sections_and_no_memory_write(self):
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups)
        h.ask("Remember: My graphite pencil is in the drawer.")
        bank=h.app.runtime.memory.path
        before=(bank.read_bytes(),bank.stat().st_mtime_ns)
        commands=(
            ("An Old Babylonian Version of the Gilgamesh Epic","not the complete epic"),
            ("Book: gilgamesh sections","two surviving fragmentary"),
            ("Book: gilgamesh pennsylvania translation","Gish sought to interpret the dream"),
            ("Book: gilgamesh yale translation","About ten lines missing"),
            ("Latin for Beginners","Benjamin L. D'Ooge"),
            ("Book: latin-beginners lesson 1","Subject and Predicate"),
            ("Book: latin-beginners lesson 79","REVIEW OF THE GERUND"),
            ("New Latin Grammar","Charles E. Bennett"),
            ("Find in book: latin-grammar | declension","Passages in New Latin Grammar"),
            ("What chapters does it have","repeated chapter numbering"),
        )
        for query,expected in commands:
            result=h.ask(query)
            self.assertIn(expected,result["text"],query)
            self.assertTrue(result.get("reference_only"),result)
        self.assertEqual((bank.read_bytes(),bank.stat().st_mtime_ns),before)
        self.assertEqual(h.adapter.calls,0)

    def test_signed_candidate_migration_preserves_existing_owner_copy(self):
        raw=(refs.ROOT/refs.CLASSICS_PATH).read_bytes()
        payload=io.BytesIO()
        with zipfile.ZipFile(payload,"w") as z:
            z.writestr("repo/MOCHI 2.0/"+refs.CLASSICS_PATH,raw)
        with tempfile.TemporaryDirectory() as d,patch.object(update,"HERE",Path(d)):
            changed=update.newer_files(payload.getvalue())
            self.assertEqual(changed,{refs.CLASSICS_PATH:raw})
            update.install_files(changed)
            self.assertEqual(update.newer_files(payload.getvalue()),{})
            archive=Path(d)/refs.CLASSICS_PATH
            archive.write_bytes(b"owner modified")
            with self.assertRaises(ValueError):update.newer_files(payload.getvalue())
            self.assertEqual(archive.read_bytes(),b"owner modified")

    def test_tampered_archive_not_reused(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            folder=root/"mochi_model"/"academy_data"
            folder.mkdir(parents=True)
            (folder/"catalog.json").write_bytes((academy.ROOT/"catalog.json").read_bytes())
            (root/"packs").mkdir()
            archive=root/refs.CLASSICS_PATH
            raw=(refs.ROOT/refs.CLASSICS_PATH).read_bytes()
            archive.write_bytes(raw)
            with patch.object(academy,"ROOT",folder):
                self.assertTrue(academy._text("gilgamesh"))
                archive.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
                with self.assertRaises(ValueError):academy._text("gilgamesh")
