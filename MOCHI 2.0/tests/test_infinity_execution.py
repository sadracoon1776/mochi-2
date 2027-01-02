"""Real chat route, independent literal expected headings, failure isolation."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import shutil

from mochi.application import MochiApplication
from mochi_model import academy, brain, infinity_execution as loop, packs, talk
from run import build_runtime


class NoModel:
    def generate(self, **kwargs):
        raise AssertionError("Native task must not invoke a model")


class InfinityExecutionTests(unittest.TestCase):
    owner = "mochi-local"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        env = patch.dict(os.environ, {"MOCHI_BRAIN": "off", "MOCHI_OFFLINE_LOCK": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.app = MochiApplication(build_runtime(self.root))
        self.adapter = brain.BrainAdapter(NoModel())
        self.app.connect_agent(agent_id=self.owner, identity={"name": "Mochi"},
            adapter=self.adapter, consent=True, operator_authorized=True,
            declared_capabilities=["text_generation"])
        talk.STATES.clear()
        self.addCleanup(talk.STATES.clear)

    def ask(self, text):
        reply = talk.respond(self.app, self.owner, text, session_id="infinity-test")
        self.assertTrue(reply.get("reference_only"), reply)
        self.assertFalse(reply.get("history_retained", True))
        return reply

    def test_exact_then_normalized_reroute_actual_source(self):
        with patch.object(academy, "chapter_reference", wraps=academy.chapter_reference) as read:
            a = self.ask("Find chapter 4 of Ancient rhetoric and poetic")
            self.assertIn("exact title / ID: matched", a["text"])
            self.assertIn("THE TEACHING OF RHETORIC", a["text"])
            self.assertNotIn("normalized title:", a["text"])
            b = self.ask("Find chapter 4 of Ancient rhetoric & poetic")
            self.assertIn("exact title / ID: no match → normalized title: matched", b["text"])
            self.assertEqual(a["text"].partition("\n\n")[2], b["text"].partition("\n\n")[2])
            self.assertEqual(read.call_count, 2)
        self.assertIn("SHA-256", self.ask("where did that come from")["text"])
        self.assertIn("Chapter 4", self.ask("Chapter 4")["text"])

    def test_archive_alias_reroute_and_independent_heading(self):
        with patch.object(packs, "_full_book_reader", wraps=packs._full_book_reader) as read:
            r = self.ask("Find chapter 4 of master textbook")
            self.assertIn("original archive alias: matched", r["text"])
            self.assertIn("Chapter 4. Communication, collaboration and teaching others", r["text"])
            self.assertIn("verified edition headings: verified", r["text"])
            read.assert_called_once_with("Book: academy-master chapter 4")

    def test_no_guess_unknown_wrong_part_and_related_title(self):
        for user in ("Find chapter 999 of rhetoric", "Find chapter 4 of New Latin Grammar",
                     "Find chapter 4 of book of thoth", "Find chapter 4 of nonexistent book",
                     "Find section 4 of MOCHI Academy Master Textbook"):
            with self.subTest(user=user):
                r = self.ask(user)
                self.assertNotIn("verified edition headings: verified", r["text"])
                self.assertIn("won't" if "999" not in user and "Latin Grammar" not in user else "unavailable", r["text"])
        self.assertIn("Which local book", self.ask("Chapter 4")["text"])

    def test_integrity_failure_does_not_retry_other_reader(self):
        # An actual broken pinned source, with a copied catalog and assets.
        from mochi_model import reference_preflight as refs
        app_root=self.root/"fixture-application"
        changed=app_root/"mochi_model"/"academy_data"
        shutil.copytree(academy.ROOT,changed)
        shutil.copyfile(academy.ROOT.parent/"reference-assets.json",app_root/refs.MANIFEST)
        (changed/"rhetoric.txt.gz").write_bytes(b"corrupt")
        with patch.object(academy,"ROOT",changed), patch.object(packs,"_full_book_reader",
            side_effect=AssertionError("No other edition")):
            r=self.ask("Find chapter 4 of rhetoric")
            self.assertIn("exact title / ID: matched",r["text"])
            self.assertIn("verified edition headings: unavailable",r["text"])
            self.assertNotIn("THE TEACHING OF RHETORIC",r["text"])
        with patch.object(academy,"chapter_reference",return_value=packs.PrivateReference("unverified")), \
             patch.object(packs,"_full_book_reader",side_effect=AssertionError("No alternate source")):
            r=self.ask("Find chapter 4 of rhetoric")
            self.assertIn("verified edition headings: unavailable",r["text"])

    def test_authority_checked_before_shelf_and_ambiguity_stops(self):
        with patch.object(loop,"_shelf",side_effect=AssertionError("No access")):
            r=loop.handle(self.app,"visitor","Find chapter 4 of rhetoric")
            self.assertIn("authorized",r)
            with patch.object(self.app.runtime,"require_operator_sessions",True):
                self.assertIn("authorized",loop.handle(self.app,self.owner,"Find chapter 4 of rhetoric"))
        editions=(loop.Edition("academy","one","Shared",("Shared",)),
                  loop.Edition("academy","two","Shared",("Shared",)))
        with patch.object(loop,"_shelf",return_value=(editions,{})), patch.object(loop,"_read",side_effect=AssertionError("Ambiguous")):
            self.assertIn("More than one local edition",self.ask("Find chapter 4 of Shared")["text"])

    def test_no_durable_writes_or_model_calls(self):
        def hashes():
            return {p.relative_to(self.root):hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in self.root.rglob("*") if p.is_file()}
        # The existing chat transport registers its session owner on first use.
        self.ask("Find chapter 4 of rhetoric")
        before=hashes()
        with patch.object(brain,"_call",side_effect=AssertionError("No provider/network")):
            self.ask("Find chapter 4 of Ancient rhetoric & poetic")
            self.ask("Find chapter 4 of master textbook")
            self.ask("Find chapter 4 of impossible nonsense title")
        self.assertEqual(before,hashes())
        self.assertEqual(self.adapter.history,[])

    def test_actual_panel_first_http_pipeline(self):
        from test_reviewed_chat_reasoning import ReviewedChatTests
        h=ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp()
        self.addCleanup(h.doCleanups)
        original=h.app.runtime.memory.records_for_agent(self.owner)
        for prompt, heading in (
            ("Find chapter 4 of Ancient rhetoric & poetic","THE TEACHING OF RHETORIC"),
            ("Find chapter 4 of Ancient rhetoric and poetic — Charles Sears Baldwin (1924)","THE TEACHING OF RHETORIC"),
            ("Find chapter 4 of master textbook","Communication, collaboration and teaching others"),
            ("Find section 5 of observation and exchange","Temporal continuity and separate speaker histories"),
        ):
            r=h.ask(prompt)
            self.assertTrue(r.get("reference_only"),r)
            self.assertIn(heading,r["text"])
            self.assertIn("verified edition headings: verified",r["text"])
        self.assertEqual(h.adapter.calls,0)
        self.assertEqual(h.app.runtime.memory.records_for_agent(self.owner),original)

    def test_fresh_named_route_deck(self):
        positives=(
            ("Find chapter 2 of On Liberty","OF THE LIBERTY OF THOUGHT AND DISCUSSION."),
            ("Find chapter 7 of Ancient rhetoric & poetic","POETIC IN ANCIENT DRAMA AND NARRATIVE"),
            ("Find chapter 4 of Ancient rhetoric and poetic — Charles Sears Baldwin (1924)","THE TEACHING OF RHETORIC"),
            ("Find chapter 3 of sonic architecture","Rhythm, meter and temporal perception"),
            ("Find chapter 4 of UML","The musical alphabet and notation"),
            ("Find chapter 3 of foundational manual","Individuality, compassion, freedom and accountability"),
            ("Find chapter 2 of MOCHI Academy Master Textbook","Reasoning, evidence and intellectual honesty"),
            ("Find section 3 of Infinity Chess: observation, exchange, & fault isolation","Conditional activation and independent review"),
            ("Find section 1 of selective pathway testing","Infinity Chess: selective pathway testing"),
        )
        for query,heading in positives:
            with self.subTest(query=query):
                r=self.ask(query)
                self.assertIn(heading,r["text"])
                self.assertIn("verified edition headings: verified",r["text"])
        for query in ("Find chapter 1 of An Old Babylonian Version of the Gilgamesh Epic",
                      "Find chapter 7 of New Latin Grammar","Find chapter 100 of On Liberty",
                      "Find section 3 of sonic architecture","Find chapter 2 of a completely fictional invented book",
                      "Find chapter 4 of book of thoth","Find chapter 10 of The Practical Kitchen",
                      "Find chapter 0 of rhetoric","Find chapter 1000 of rhetoric","Find section"):
            with self.subTest(query=query):
                self.assertNotIn("verified edition headings: verified",self.ask(query)["text"])
