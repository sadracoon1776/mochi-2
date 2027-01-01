"""A URL-free Academy display, not a change to reading source evidence."""
import hashlib
import re
import unittest
from unittest.mock import patch
from mochi_model import academy, brain
from mochi_model.model.corpus import web_url_count
from test_reviewed_chat_reasoning import ReviewedChatTests


class AcademyDisplayProjectionTests(unittest.TestCase):
    def test_exact_projection_boundaries_and_untouched_non_url_text(self):
        no_urls='Chapter 1. The phrase “or”, punctuation, and 9/10.\n\nAnother line.'
        self.assertEqual(academy._display_prose(no_urls),no_urls)
        text='Opening text.\nhttps://example.invalid/a\n\nSource Title (HTTPS://example.invalid/a?b=c); text remains.\nhttps://example.invalid/b ; https://example.invalid/c\nClosing text.'
        expected='Opening text.\n\nSource Title ([address omitted]); text remains.\nClosing text.'
        self.assertEqual(academy._display_prose(text),expected)
        with patch.object(academy.re,"_compile",side_effect=AssertionError("dynamic regex dispatch")):
            self.assertEqual(academy._display_prose(text),expected)

    def test_all_pinned_pages_and_real_http_affected_pages(self):
        host=ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        host.setUp();self.addCleanup(host.doCleanups)
        books=academy.catalog()
        files={academy.ROOT/row["file"]:row["sha256"] for row in books.values()}
        files[academy.ROOT/"catalog.json"]=hashlib.sha256((academy.ROOT/"catalog.json").read_bytes()).hexdigest()
        before=host.app.runtime.memory.records_for_agent("mochi-local")
        affected_count=0;untouched_count=0;projected_count=0
        with patch.object(brain,"_call",side_effect=AssertionError("No provider allowed")),patch.object(brain,"_direct_cloud_call",side_effect=AssertionError("No provider allowed")):
            for ident,info in books.items():
                raw_pages=academy._pages(ident)
                for i,raw_page in enumerate(raw_pages,1):
                    page=academy._display_prose(raw_page)
                    self.assertEqual(web_url_count(page),0)
                    if not web_url_count(raw_page):
                        self.assertEqual(page,raw_page)
                        untouched_count+=1
                    else:
                        affected_count+=1
                    # All pages that contain an address are checked through
                    # real panel-first HTTP, plus the first page of each title.
                    if web_url_count(raw_page) or i==1:
                        r=host.ask(f"Book: {ident} {i}",session=f"academy-{ident}-{i}")
                        self.assertIn(info["title"],r["text"])
                        self.assertIn(f"Reader page {i}/{len(raw_pages)}",r["text"])
                        self.assertEqual(web_url_count(r["text"]),0)
                        self.assertIn(page,r["text"])
                        self.assertTrue(r.get("reference_only"))
                        self.assertTrue(r.get("private_turn"))
                        projected_count+=1
            for q,signal in (
                  ("Find in book: senses | Proprioception","Book: senses"),
                  ("Find in book: language-reasoning | quantum 101 glossary","Book: language-reasoning"),
                  ("Find in book: emerald-tablets | Newton","Book: emerald-tablets"),
                  ("Find in book: sumerian-texts | manuscripts","Book: sumerian-texts"),
                  ("Find in book: sumerian-texts | https://etcsl.orinst.ox.ac.uk","No matching passage."),
                  ("Find in book: sumerian-texts | address omitted","No matching passage.")):
                result=host.ask(q)
                self.assertIn(signal,result["text"])
                self.assertEqual(web_url_count(result["text"]),0)
        self.assertEqual(before,host.app.runtime.memory.records_for_agent("mochi-local"))
        self.assertEqual(host.adapter.calls,0)
        self.assertEqual(affected_count,12)
        self.assertGreater(untouched_count,2000)
        self.assertGreaterEqual(projected_count,25)
        for path,wanted in files.items():
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),wanted,path)
        self.assertIn("Project Gutenberg eBook",academy.read("rhetoric"))
        # Projection is not a source rewrite and existing provenance still
        # retains the exact source address for authorized inspection.
        self.assertGreater(web_url_count(academy._text("senses")),0)
        self.assertGreater(web_url_count(academy.catalog()["rhetoric"]["source"]),0)
