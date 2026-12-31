"""Original source bytes stay unchanged; URL strings are not training facts."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from mochi_model import academy
from mochi_model.model.corpus import prepare_corpus, web_url_count

class URLFreeProjection(unittest.TestCase):
    def test_excludes_full_url_paragraph_and_retains_lineage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            useful = "An independently authored learning paragraph. " * 40
            paragraphs = [useful, "https://fixture.example", "Q: Which claim is this?\nA: HTTP://fixture.example",
                          "Evidence is not a URL.", "A link https://example.invalid is context, not proof."]
            source=root/"input.txt"
            source.write_text("\n\n".join(paragraphs),encoding="utf-8")
            original=source.read_bytes()
            out=root/"build/corpus.txt"
            m=prepare_corpus(root,out,sources=("input.txt",),require_all=True)
            self.assertEqual(source.read_bytes(),original)
            result=out.read_text(encoding="utf-8")
            self.assertEqual(web_url_count(result),0)
            self.assertIn("independently authored",result)
            self.assertIn("Evidence is not a URL.",result)
            self.assertNotIn("Which claim",result)
            self.assertNotIn("A link",result)
            exclusions=m["excluded_url_paragraphs"]
            self.assertEqual([r["paragraph"] for r in exclusions],[2,3,5])
            self.assertEqual([r["url_count"] for r in exclusions],[1,1,1])
            self.assertEqual(exclusions[1]["sha256"],hashlib.sha256(paragraphs[2].encode()).hexdigest())
            self.assertEqual(m["sources"][0]["sha256"],hashlib.sha256(original).hexdigest())

    def test_url_only_source_fails_without_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); src=root/"input.txt"
            src.write_text("https://example.invalid\n\nhttp://example.invalid",encoding="utf-8")
            out=root/"corpus.txt";out.write_text("old",encoding="utf-8")
            with self.assertRaises(ValueError):
                prepare_corpus(root,out,sources=("input.txt",),require_all=True)
            self.assertEqual(out.read_text(encoding="utf-8"),"old")

    def test_academy_projection_all_sources_and_original_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for ident,item in academy.catalog().items():
                original=(academy.ROOT/item["file"]).read_bytes()
                out=root/(ident+".txt")
                self.assertGreater(academy.export_reading(ident,out),0)
                self.assertEqual(web_url_count(out.read_text(encoding="utf-8")),0)
                meta=json.loads(out.with_suffix(".txt.provenance.json").read_text(encoding="utf-8"))
                sidecar=root/meta["source_sidecar"]
                self.assertEqual(sidecar.read_bytes(),original)
                self.assertEqual(meta["catalog_entry"],item)
                self.assertEqual(meta["projection_sha256"],hashlib.sha256(out.read_bytes()).hexdigest())
                self.assertEqual((academy.ROOT/item["file"]).read_bytes(),original)
            out=root/"collision.txt"
            sidecar=out.with_suffix(".txt.source.txt");sidecar.write_text("owner original",encoding="utf-8")
            with self.assertRaises(FileExistsError):
                academy.export_reading("senses",out)
            self.assertFalse(out.exists())
            self.assertEqual(sidecar.read_text(encoding="utf-8"),"owner original")

    def test_url_lesson_rejected_before_output(self):
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory)/"qa.txt"
            with patch.object(academy,"lessons",return_value=[
                {"book":"senses","topic":"synthetic","question":"What is evidence?","answer":"https://example.invalid"}]):
                with self.assertRaises(ValueError):
                    academy.export_lessons(out)
            self.assertFalse(out.exists())
