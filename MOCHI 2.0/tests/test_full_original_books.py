"""Complete original musical documents, direct read-only navigation and updates."""
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.dom import minidom
import zipfile
import update
from mochi_model import packs

def original_plain(raw):
    """Independent DOM traversal of the original visible text."""
    w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        root=minidom.parseString(z.read("word/document.xml"))
    paragraphs=[]
    for p in root.getElementsByTagNameNS(w,"p"):
        def text(node):
            if node.namespaceURI==w:
                if node.localName=="t":
                    return "".join(n.data for n in node.childNodes if n.nodeType==n.TEXT_NODE)
                if node.localName=="tab": return "\t"
                if node.localName in ("br","cr"): return "\n"
            return "".join(text(n) for n in node.childNodes if n.nodeType==n.ELEMENT_NODE)
        v=text(p).strip()
        if v: paragraphs.append(v)
    return paragraphs

def normalize(s): return " ".join(s.split())

def archive():
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_DEFLATED) as z:
        for ident in packs.FULL_BOOKS:
            z.writestr(packs.FULL_BOOKS[ident][0],packs._full_book_bytes(ident))
    return buf.getvalue()

class FullOriginalBooksTests(unittest.TestCase):
    def test_all_original_text_and_http_pages_no_personal_bank_writes(self):
        import test_reviewed_chat_reasoning as fixture
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups)
        h.ask("Remember: My sketchbook is on the shelf.")
        bank=h.app.runtime.memory.path
        before=(bank.read_bytes(),bank.stat().st_mtime_ns)
        originals={ident:packs._full_book_bytes(ident) for ident in packs.FULL_BOOKS}
        for ident,raw in originals.items():
            rows=packs._full_sections(ident)
            expected=original_plain(raw)
            self.assertEqual([p for _,_,paras in rows for p in paras],expected)
            received=[]
            for key,title,paras in rows:
                label="front matter" if key=="front" else key
                pages=packs._section_pages(paras)
                for n,page in enumerate(pages,1):
                    result=h.ask(f"Book: {ident} {label} page {n}")
                    self.assertTrue(result.get("reference_only"),result)
                    head,_,rest=result["text"].partition("\n\n")
                    actual,_,_=rest.rpartition("\n\n")
                    self.assertIn(f"Reader page {n}/{len(pages)}",head)
                    self.assertEqual(actual,page)
                    received.append(actual)
            self.assertEqual(normalize(" ".join(received)),normalize(" ".join(expected)))
            self.assertIn("not numbered verses",h.ask(f"Book: {ident} verse 51")["text"])
            self.assertIn("No exact matching passage",h.ask(f"Find in book: {ident} | zzz synthetic absent phrase zzz")["text"])
            self.assertEqual(packs._full_book_bytes(ident),raw)
        self.assertEqual((bank.read_bytes(),bank.stat().st_mtime_ns),before)
        self.assertEqual(h.adapter.calls,0)
        self.assertFalse((packs.folder(h.app)/"sonic-architecture.json").exists())

    def test_signed_update_candidate_adds_one_archive_and_never_overwrites_modified_copy(self):
        payload=archive()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"install";root.mkdir()
            testzip=io.BytesIO()
            with zipfile.ZipFile(testzip,"w") as z:z.writestr("repo/MOCHI 2.0/packs/"+packs.FULL_BOOK_ARCHIVE,payload)
            with patch.object(update,"HERE",root):
                changed=update.newer_files(testzip.getvalue())
                self.assertEqual(changed,{"packs/"+packs.FULL_BOOK_ARCHIVE:payload})
                update.install_files(changed)
                self.assertEqual(packs.report_full_books(root),(2,128983))
                self.assertEqual(update.newer_files(testzip.getvalue()),{})
                asset=root/"packs"/packs.FULL_BOOK_ARCHIVE
                asset.write_bytes(b"owner modified")
                with self.assertRaises(ValueError):update.newer_files(testzip.getvalue())
                self.assertEqual(asset.read_bytes(),b"owner modified")
                with patch.object(packs,"BUNDLED_DIR",root/"packs"):
                    self.assertIn("can't verify",packs._full_book_reader("Book: UML chapter 1"))
