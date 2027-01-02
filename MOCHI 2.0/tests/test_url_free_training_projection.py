"""Original source bytes stay unchanged; URL strings are not training facts."""
import hashlib
import io
import json
import zipfile
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from mochi_model import academy, reference_preflight as refs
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
            books=academy.catalog()
            classics={ident:item for ident,item in books.items() if item.get("archive")=="academy-classics.zip"}
            self.assertEqual(set(classics),{"gilgamesh","latin-beginners","latin-grammar"})
            archive=academy.ROOT.parent.parent/refs.CLASSICS_PATH
            archive_bytes=archive.read_bytes()
            self.assertEqual((len(archive_bytes),hashlib.sha256(archive_bytes).hexdigest()),refs.CLASSICS_ROW)
            # Use original ZIP bytes independently of export and reader
            # paths; verify the entire pinned container plus exact members.
            with zipfile.ZipFile(io.BytesIO(archive_bytes)) as z:
                self.assertEqual(set(z.namelist()),refs.CLASSICS_MEMBERS)
                self.assertEqual(len(z.namelist()),len(refs.CLASSICS_MEMBERS))
                member_catalog=json.loads(z.read("catalog.json"))
                self.assertEqual({row["id"]:row for row in member_catalog["books"]},
                                 {ident:{k:v for k,v in item.items() if k!="archive"} for ident,item in classics.items()})
                originals={ident:z.read(item["file"]) for ident,item in classics.items()}
            italian={ident:item for ident,item in books.items() if item.get("archive")=="academy-italian.zip"}
            self.assertEqual(set(italian),{"liberty-it","storia-scienze-it"})
            italian_archive=academy.ROOT.parent.parent/refs.ITALIAN_PATH
            italian_bytes=italian_archive.read_bytes()
            self.assertEqual((len(italian_bytes),hashlib.sha256(italian_bytes).hexdigest()),refs.ITALIAN_ROW)
            with zipfile.ZipFile(io.BytesIO(italian_bytes)) as z:
                self.assertEqual(set(z.namelist()),refs.ITALIAN_MEMBERS)
                originals.update({ident:z.read(item["file"]) for ident,item in italian.items()})
            for ident,item in books.items():
                source=academy.ROOT/item["file"]
                member=ident in originals
                if member:
                    self.assertFalse(source.exists(),"No loose classics duplicate")
                    original=originals[ident]
                else:original=source.read_bytes()
                self.assertEqual((len(original),hashlib.sha256(original).hexdigest()),(item["bytes"],item["sha256"]))
                out=root/(ident+".txt")
                self.assertGreater(academy.export_reading(ident,out),0)
                self.assertEqual(web_url_count(out.read_text(encoding="utf-8")),0)
                meta=json.loads(out.with_suffix(".txt.provenance.json").read_text(encoding="utf-8"))
                sidecar=root/meta["source_sidecar"]
                self.assertEqual(sidecar.read_bytes(),original)
                self.assertEqual(meta["catalog_entry"],item)
                self.assertEqual(meta["projection_sha256"],hashlib.sha256(out.read_bytes()).hexdigest())
                if member:self.assertFalse(source.exists(),"No loose classics duplicate")
                else:self.assertEqual(source.read_bytes(),original)
            self.assertEqual(archive.read_bytes(),archive_bytes)
            self.assertEqual(italian_archive.read_bytes(),italian_bytes)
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
