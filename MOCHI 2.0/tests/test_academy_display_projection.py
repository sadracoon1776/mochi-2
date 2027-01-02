"""A URL-free Academy display, not a change to reading source evidence."""
import hashlib
import io
import json
import re
import zipfile
import unittest
from unittest.mock import patch
from mochi_model import academy, brain, reference_preflight as refs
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
        files={academy.ROOT/row["file"]:row["sha256"] for row in books.values() if not row.get("archive")}
        classics={ident:row for ident,row in books.items() if row.get("archive")=="academy-classics.zip"}
        self.assertEqual(set(classics),{"gilgamesh","latin-beginners","latin-grammar"})
        # Verify the authoritative companion as a whole and the exact member
        # bytes directly, not through a fake loose copy or reader cache.
        archive=academy.ROOT.parent.parent/refs.CLASSICS_PATH
        archive_bytes=archive.read_bytes()
        self.assertEqual((len(archive_bytes),hashlib.sha256(archive_bytes).hexdigest()),refs.CLASSICS_ROW)
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as z:
            self.assertEqual(set(z.namelist()),refs.CLASSICS_MEMBERS)
            self.assertEqual(len(z.namelist()),len(refs.CLASSICS_MEMBERS))
            member_catalog=json.loads(z.read("catalog.json"))
            self.assertEqual({row["id"]:row for row in member_catalog["books"]},
                             {ident:{k:v for k,v in row.items() if k!="archive"} for ident,row in classics.items()})
            for row in classics.values():
                member=z.read(row["file"])
                self.assertEqual((len(member),hashlib.sha256(member).hexdigest()),(row["bytes"],row["sha256"]))
                self.assertFalse((academy.ROOT/row["file"]).exists(),"No loose classics duplicate")

        italian={ident:row for ident,row in books.items() if row.get("archive")=="academy-italian.zip"}
        self.assertEqual(set(italian),{"liberty-it","storia-scienze-it"})
        italian_archive=academy.ROOT.parent.parent/refs.ITALIAN_PATH
        italian_bytes=italian_archive.read_bytes()
        self.assertEqual((len(italian_bytes),hashlib.sha256(italian_bytes).hexdigest()),refs.ITALIAN_ROW)
        with zipfile.ZipFile(io.BytesIO(italian_bytes)) as z:
            self.assertEqual(set(z.namelist()),refs.ITALIAN_MEMBERS)
            for row in italian.values():
                member=z.read(row["file"])
                self.assertEqual((len(member),hashlib.sha256(member).hexdigest()),(row["bytes"],row["sha256"]))
                self.assertFalse((academy.ROOT/row["file"]).exists())
        files[academy.ROOT/"catalog.json"]=hashlib.sha256((academy.ROOT/"catalog.json").read_bytes()).hexdigest()
        before=host.app.runtime.memory.records_for_agent("mochi-local")
        affected_count=0;untouched_count=0;projected_count=0
        classics_affected=0;classics_untouched=0;classics_projected=0
        italian_affected=0;italian_untouched=0;italian_projected=0
        with patch.object(brain,"_call",side_effect=AssertionError("No provider allowed")),patch.object(brain,"_direct_cloud_call",side_effect=AssertionError("No provider allowed")):
            for ident,info in books.items():
                raw_pages=academy._pages(ident)
                for i,raw_page in enumerate(raw_pages,1):
                    page=academy._display_prose(raw_page)
                    self.assertEqual(web_url_count(page),0)
                    if not web_url_count(raw_page):
                        self.assertEqual(page,raw_page)
                        if ident in classics:classics_untouched+=1
                        elif ident in italian:italian_untouched+=1
                        else:untouched_count+=1
                    else:
                        if ident in classics:classics_affected+=1
                        elif ident in italian:italian_affected+=1
                        else:affected_count+=1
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
                        if ident in classics:classics_projected+=1
                        elif ident in italian:italian_projected+=1
                        else:projected_count+=1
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
        self.assertGreater(classics_untouched,900)
        # All affected classics pages (if any), plus each actual first page,
        # must have been tested through HTTP. Keep legacy counters separate.
        classics_expected=sum(sum(i==1 or bool(web_url_count(page))
                                  for i,page in enumerate(academy._pages(ident),1))
                              for ident in classics)
        self.assertEqual(classics_projected,classics_expected)
        self.assertEqual(classics_affected+classics_untouched,
                         sum(len(academy._pages(ident)) for ident in classics))
        self.assertEqual(italian_affected+italian_untouched,471)
        self.assertEqual(italian_projected,sum(sum(i==1 or bool(web_url_count(page))
                                 for i,page in enumerate(academy._pages(ident),1)) for ident in italian))
        self.assertEqual(italian_archive.read_bytes(),italian_bytes)
        self.assertEqual(archive.read_bytes(),archive_bytes)
        for row in classics.values():
            self.assertFalse((academy.ROOT/row["file"]).exists(),"No loose classics duplicate")
        for path,wanted in files.items():
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),wanted,path)
        self.assertIn("Project Gutenberg eBook",academy.read("rhetoric"))
        # Projection is not a source rewrite and existing provenance still
        # retains the exact source address for authorized inspection.
        self.assertGreater(web_url_count(academy._text("senses")),0)
        self.assertGreater(web_url_count(academy.catalog()["rhetoric"]["source"]),0)
