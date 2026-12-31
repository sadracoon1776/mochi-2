"""Read complete Academy originals and architecture texts, never copy into memory."""
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import update
from mochi_model import packs
import test_full_original_books as original_fixture

def normalized(s):
    return " ".join(s.split())

def archive(name):
    value=io.BytesIO()
    with zipfile.ZipFile(value,"w",compression=zipfile.ZIP_DEFLATED) as z:
        for ident,row in packs.ORIGINAL_ARCHIVES[name].items():
            z.writestr(row[0],packs._full_book_bytes(ident))
    return value.getvalue()

class AcademyOriginalBookTests(unittest.TestCase):
    def test_exact_word_and_markdown_reconstruction_through_http(self):
        import test_reviewed_chat_reasoning as fixture
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups)
        h.ask("Remember: My graphite pencil is on the shelf.")
        bank=h.app.runtime.memory.path
        before=(bank.read_bytes(),bank.stat().st_mtime_ns)
        original={ident:packs._full_book_bytes(ident) for ident in packs.ACADEMY_ORIGINALS}
        for ident,raw in original.items():
            kind=packs.ACADEMY_ORIGINALS[ident][4]
            rows=packs._full_sections(ident)
            if kind=="TEXT":
                expected=raw.decode("utf-8")
                self.assertEqual(normalized(" ".join(x for _,_,ps in rows for x in ps)),normalized(expected))
            else:
                paragraphs=original_fixture.original_plain(raw)
                self.assertEqual([p for _,_,ps in rows for p in ps],paragraphs)
                expected=" ".join(paragraphs)
            received=[]
            menu=h.ask(f"Book: {ident} {'sections' if kind=='TEXT' else 'chapters'}")
            self.assertTrue(menu.get("reference_only"))
            for key,title,ps in rows:
                self.assertIn(key+":",menu["text"])
                label="front matter" if key=="front" else key
                pages=packs._section_pages(ps)
                for n,page in enumerate(pages,1):
                    result=h.ask(f"Book: {ident} {label} page {n}")
                    self.assertTrue(result.get("reference_only"),result)
                    self.assertTrue(result.get("private_turn"),result)
                    head,_,rest=result["text"].partition("\n\n")
                    actual,_,_=rest.rpartition("\n\n")
                    self.assertIn(f"Reader page {n}/{len(pages)}",head)
                    self.assertEqual(actual,page)
                    self.assertNotRegex(actual,r"(?i)https?://")
                    received.append(actual)
            self.assertEqual(normalized(" ".join(received)),normalized(expected))
            self.assertIn("not numbered verses",h.ask(f"Book: {ident} verse 51")["text"])
            self.assertEqual(packs._full_book_bytes(ident),raw)
        self.assertEqual((bank.read_bytes(),bank.stat().st_mtime_ns),before)
        self.assertEqual(h.adapter.calls,0)
        self.assertEqual(list(packs.folder(h.app).glob("*.json")),[])

    def test_master_expansion_order_and_title_scope(self):
        keys=[k for k,_,_ in packs._full_sections("academy-master")]
        self.assertEqual([k for k in keys if k.startswith("chapter ")],["chapter "+str(n) for n in range(1,33)])
        self.assertEqual([k for k in keys if k.startswith("appendix ")],["appendix "+c for c in "abcdefghijklm"])
        self.assertLess(keys.index("chapter 19"),keys.index("appendix a"))
        self.assertLess(keys.index("appendix g"),keys.index("initial closing"))
        self.assertLess(keys.index("initial closing"),keys.index("expansion"))
        self.assertLess(keys.index("expansion"),keys.index("chapter 20"))
        self.assertLess(keys.index("chapter 32"),keys.index("appendix h"))
        self.assertLess(keys.index("appendix m"),keys.index("closing"))
        self.assertIn("Chapter 20. Philosophy",packs._full_book_reader("Read chapter 20 of master textbook"))
        self.assertIn("No exact matching passage",packs._full_book_reader("Find in book: academy-master | zzz absent sample zzz"))
        self.assertIsNone(packs._full_book_reader("Book: emerald-tablets chapter 2"))

    def test_archive_migration_no_overwrite_and_source_checkout_no_duplicates(self):
        payload=archive(packs.ACADEMY_ORIGINAL_ARCHIVE)
        musical=archive(packs.FULL_BOOK_ARCHIVE)
        self.assertEqual(set(packs.verify_original_archive(payload,packs.ACADEMY_ORIGINAL_ARCHIVE)),set(packs.ACADEMY_ORIGINALS))
        self.assertEqual(set(packs.verify_full_book_archive(musical)),set(packs.FULL_BOOKS))
        outer=io.BytesIO()
        with zipfile.ZipFile(outer,"w") as z:
            z.writestr("repo/MOCHI 2.0/packs/"+packs.ACADEMY_ORIGINAL_ARCHIVE,payload)
            z.writestr("repo/MOCHI 2.0/packs/"+packs.FULL_BOOK_ARCHIVE,musical)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"install";root.mkdir()
            (root/"packs").mkdir()
            (root/"packs"/packs.FULL_BOOK_ARCHIVE).write_bytes(musical)
            with patch.object(update,"HERE",root):
                changed=update.newer_files(outer.getvalue())
                self.assertEqual(changed,{"packs/"+packs.ACADEMY_ORIGINAL_ARCHIVE:payload})
                update.install_files(changed)
                self.assertEqual(packs.report_academy_originals(root),(4,187868))
                self.assertEqual((root/"packs"/packs.FULL_BOOK_ARCHIVE).read_bytes(),musical)
                self.assertEqual(update.newer_files(outer.getvalue()),{})
                with patch.object(packs,"BUNDLED_DIR",root/"packs"):
                    self.assertIn("Chapter 20. Philosophy",packs._full_book_reader("Book: master textbook chapter 20"))
                target=root/"packs"/packs.ACADEMY_ORIGINAL_ARCHIVE
                target.write_bytes(b"owner changed")
                with self.assertRaises(ValueError):update.newer_files(outer.getvalue())
                self.assertEqual(target.read_bytes(),b"owner changed")
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"MOCHI 2.0";root.mkdir()
            for ident in packs.ORIGINAL_BOOKS:
                original=root.parent/packs.original_source_path(ident)
                original.parent.mkdir(parents=True,exist_ok=True)
                original.write_bytes(packs._full_book_bytes(ident))
            with patch.object(update,"HERE",root):
                self.assertEqual(update.newer_files(outer.getvalue()),{})
                self.assertFalse((root/"packs").exists())
                (root.parent/packs.original_source_path("observation-and-exchange")).unlink()
                with self.assertRaises(ValueError):update.newer_files(outer.getvalue())

if __name__=="__main__": unittest.main()
