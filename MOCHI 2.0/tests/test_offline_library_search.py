"""Fresh explicit cross-shelf search test deck, using real native chat."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import academy,brain,documents,packs,talk
from run import build_runtime


class NoAnswer:
    def generate(self,**kwargs):
        return talk.UNKNOWN


class OfflineLibrarySearchTests(unittest.TestCase):
    owner="mochi-local"
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.addCleanup(patch.stopall)
        patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"}).start()
        patch.object(brain,"_call",side_effect=AssertionError("Network/provider forbidden")).start()
        self.app=MochiApplication(build_runtime(self.root))
        self.app.connect_agent(agent_id=self.owner,identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoAnswer()),
          consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        talk.STATES.clear();self.addCleanup(talk.STATES.clear)

    def ask(self,query):
        return talk.respond(self.app,self.owner,query,session_id="local-search-fixture")

    def expect(self,query,*phrases):
        result=self.ask(query)
        for phrase in phrases:self.assertIn(phrase.casefold(),result["text"].casefold())
        self.assertTrue(result.get("reference_only"))
        self.assertFalse(result.get("history_retained",True))
        return result["text"]

    def test_exact_pasted_academy_title(self):
        self.expect("Search library: Ancient rhetoric and poetic — Charles Sears Baldwin (1924)",
                    "Ancient rhetoric and poetic","Book: rhetoric 1","SHA-256")

    def test_classics_catalog_and_source_citations(self):
        for query,ident,edition in (
            ("Gilgamesh Epic","gilgamesh","11000"),
            ("Latin for Beginners","latin-beginners","18251"),
            ("New Latin Grammar","latin-grammar","15665"),
        ):
            text=self.expect("Search books: "+query,"Book: "+ident+" 1",
                             "https://www.gutenberg.org/ebooks/"+edition)
            self.assertIn("SHA-256",text)

    def test_original_chapter_label(self):
        self.expect("Search books: Conventional musical theory",
                    "GodrickMusics Sonic Architecture","Book: sonic-architecture chapter 2 page 1","SHA-256")

    def test_shared_number_returns_multiple_editions(self):
        self.expect("Search books: chapter 2","GodrickMusics Sonic Architecture","MOCHI Academy","Universal Musical Language")

    def test_direct_bundled_pack_topic(self):
        self.expect("Search library: Japanese miso tofu soup","MOCHI World Home Cooking","Study world-home-cooking: Japanese miso tofu soup","reference")

    def test_original_doctrine_section(self):
        self.expect("Search books: Temporal continuity and separate speaker histories",
                    "Infinity Chess: observation","Book: observation-and-exchange section 5 page 1")

    def test_training_sources_and_prepared_corpus_distinct(self):
        self.expect("Search training: What is reclamation?","prepared corpus","mochi_qa.txt","not proof","SHA-256")

    def test_optional_academy_qa_not_reported_as_default_weights(self):
        self.expect("Search training: What is ethos?","training_qa.txt","optional Academy QA","not default")

    def test_owner_document_exact_literal(self):
        documents.add(self.app,"sample-search.txt",b"A unique local search beacon: alabaster turnip coordinates.")
        self.expect("Search library: alabaster turnip coordinates","sample-search.txt","passage","unverified")

    def test_miss_does_not_guess(self):
        self.expect("Search library: nonesuch invisible xylosponge 8199","no literal matching location")

    def test_search_is_read_only_and_not_modelled(self):
        documents.add(self.app,"private-search.txt",b"read-only synthetic finding: azurite ladle.")
        before={p.relative_to(self.root):p.read_bytes() for p in self.root.rglob("*") if p.is_file() and p.name=="memory.json"}
        from mochi_model.model import corpus
        source_paths=[corpus.PACKAGE_ROOT/name for name in corpus.DEFAULT_SOURCES]
        source_paths += [corpus.PACKAGE_ROOT/"build"/n for n in ("corpus.txt","corpus_manifest.json")]
        source_paths += list(academy.ROOT.glob("*.txt"))+list(academy.ROOT.glob("*.gz"))+list(academy.ROOT.glob("*.json"))
        source_paths += list(packs.BUNDLED_DIR.glob("*.zip"))
        source_paths += [p for p in documents.saved(self.app)]
        def fingerprints():
            return {p:hashlib.sha256(p.read_bytes()).hexdigest() for p in source_paths}
        raw=fingerprints()
        self.expect("Search library: azurite ladle","private-search.txt")
        self.assertEqual(before,{p.relative_to(self.root):p.read_bytes() for p in self.root.rglob("*") if p.is_file() and p.name=="memory.json"})
        self.assertEqual(raw,fingerprints())
        self.assertFalse(packs.folder(self.app).exists())

    def test_no_model_no_extraction_and_no_mount_write(self):
        import zipfile
        with patch.object(brain.BrainAdapter,"generate",side_effect=AssertionError("model forbidden")),patch.object(zipfile.ZipFile,"extract",side_effect=AssertionError("no extraction")),patch.object(zipfile.ZipFile,"extractall",side_effect=AssertionError("no extraction")):
            self.expect("Search library: Japanese miso tofu soup","Study world-home-cooking")
            self.expect("Search books: chapter 2","sonic-architecture")
        self.assertFalse(packs.folder(self.app).exists())

    def test_no_owner_read_before_authority(self):
        from mochi_model import library_search
        with patch.object(academy,"catalog",side_effect=AssertionError("no material read")),patch.object(documents,"saved",side_effect=AssertionError("no private read")):
            self.assertIn("authorized",str(library_search.handle(self.app,"visitor","Search library: rhetoric")))
            with patch.object(self.app.runtime,"consent_ledger",object()):
                self.assertIn("authorized",str(library_search.handle(self.app,self.owner,"Search library: rhetoric")))

    def test_disabled_and_held_pack_not_surfaced(self):
        folder=packs.folder(self.app);folder.mkdir()
        (folder/".world-home-cooking.disabled").touch()
        (folder/"held-fixture.json").write_text('{"id":"held-fixture","title":"Held fixture","about":{"version":"1"},"knowledge":[{"topic":"concealed boron lantern","status":"hypothesis","text":"concealed boron lantern","source":"fixture","keywords":[],"review":true}],"speech":[]}')
        self.expect("Search library: Japanese miso tofu soup","No literal matching location")
        self.expect("Search library: concealed boron lantern","No literal matching location")

    def test_corrupt_archive_not_substituted(self):
        import shutil
        broken=self.root/"fixture-bundles";broken.mkdir()
        shutil.copyfile(packs.BUNDLED_DIR/"world-home-cooking.zip",broken/"world-home-cooking.zip")
        path=broken/"world-home-cooking.zip"
        path.write_bytes(path.read_bytes()+b"corruption")
        with patch.object(packs,"BUNDLED_DIR",broken):
            self.expect("Search library: Japanese miso tofu soup","No literal matching location","unverified")

    def test_malformed_local_pack_metadata_does_not_abort_search(self):
        folder=packs.folder(self.app);folder.mkdir()
        (folder/"broken.json").write_text('{"id":"broken","about":null}')
        self.expect("Search library: Japanese miso tofu soup","Study world-home-cooking","source(s) unavailable")
    def test_untrusted_match_metadata_cannot_echo_credential_or_broken_unicode(self):
        folder=packs.folder(self.app);folder.mkdir()
        rows=[]
        for topic,source in (("Boron fixture password = audit-secret","fixture"),
                             ("Broken title \ud800","fixture"),
                             ("Password guide","fixture")):
            rows.append({"topic":topic,"status":"hypothesis","text":"unique peacock sentinel",
                         "source":source,"keywords":[],"review":False})
        (folder/"fixture.json").write_text(json.dumps({"id":"fixture","title":"Test fixture",
            "about":{"version":"1"},"knowledge":rows,"speech":[]}),encoding="utf-8")
        before=(folder/"fixture.json").read_bytes()
        with patch.object(brain.BrainAdapter,"generate",side_effect=AssertionError("No model")):
            result=self.expect("Search library: unique peacock sentinel","Password guide","protected metadata",
                               "unavailable","1 matching locations")
        self.assertNotIn("audit-secret",result)
        self.assertNotIn("Broken title",result)
        self.assertEqual(before,(folder/"fixture.json").read_bytes())
        # Credential-like data in source receipts is also withheld, even if
        # the matching topic and text are ordinary.
        rows[0]["topic"]="Ordinary topic";rows[0]["source"]="API key = second-fixture-secret"
        (folder/"fixture.json").write_text(json.dumps({"id":"fixture","title":"Test fixture",
            "about":{"version":"1"},"knowledge":rows[:1],"speech":[]}),encoding="utf-8")
        result=self.expect("Search library: unique peacock sentinel","protected metadata")
        self.assertNotIn("second-fixture-secret",result)
        self.assertNotIn("Ordinary topic",result)

    def test_malformed_explicit_pagination_never_reads_sources(self):
        from mochi_model import library_search
        for query in ("chapter | page 0","chapter | page 011","chapter | page -1",
                      "chapter | page 11","chapter | page x","chapter | page 1 | page 2"):
            with self.subTest(query=query),patch.object(library_search.Search,"entries",
                    side_effect=AssertionError("Rejected syntax must not search")):
                self.expect("Search books: "+query,"No search was run")

    def test_protected_phrase_direct_handler_before_material_access(self):
        from mochi_model import library_search
        with patch.object(library_search.Search,"entries",side_effect=AssertionError("Do not search")):
            out=library_search.handle(self.app,self.owner,"Search library: password = local-fixture")
        self.assertIn("withheld",str(out))
        self.assertNotIn("local-fixture",str(out))

    def test_malformed_late_pack_entry_cannot_admit_partial_source_locations(self):
        folder=packs.folder(self.app);folder.mkdir()
        entry={"topic":"Unique topic","text":"unverified synthetic sentinel","source":"fixture",
               "status":"project_statement","keywords":[],"review":False}
        (folder/"malformed.json").write_text(json.dumps({"id":"malformed","title":"Malformed test",
            "about":{},"knowledge":[entry,{**entry,"topic":"Broken","source":None}],"speech":[]}))
        result=self.expect("Search library: unverified synthetic sentinel","No literal matching","unavailable")
        self.assertNotIn("Unique topic",result)
        self.assertNotIn("Malformed test",result)
        self.expect("Search library: Japanese miso tofu soup","Study world-home-cooking")

    def test_literal_cross_page_and_number_boundary(self):
        from mochi_model import library_search
        search=library_search.Search(self.app,"azure fern")
        self.assertEqual(list(search.page_hits(["One azure","fern grows"])) ,[(1,"reader pages 1–2")])
        self.assertFalse(library_search.Search(self.app,"chapter 2").match("Chapter 20"))
        self.assertTrue(library_search.Search(self.app,"chapter 2").match("Chapter 2: A heading"))

    def test_result_pagination_is_deterministic_and_bounded(self):
        p1=self.expect("Search books: chapter","Page 1","More: Search books: chapter | page 2")
        p2=self.expect("Search books: chapter | page 2","Page 2")
        rows1=[v for v in p1.splitlines() if v.startswith("- ")]
        rows2=[v for v in p2.splitlines() if v.startswith("- ")]
        self.assertEqual(len(rows1),10);self.assertEqual(len(rows2),10)
        self.assertFalse(set(rows1)&set(rows2))
        self.assertEqual(p2,self.ask("Search books: chapter | page 2")["text"])

    def test_invalid_explicit_command_never_falls_into_model(self):
        with patch.object(brain.BrainAdapter,"generate",side_effect=AssertionError("no fallback")):
            self.expect("Search library: x","No search was run")
            self.expect("Search training:","Search training: phrase")
            self.expect("Search books: chapter | page 99","No search was run")

if __name__=="__main__":unittest.main()
