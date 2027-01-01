import unittest
from unittest.mock import patch
from mochi_model import packs
import test_reviewed_chat_reasoning as fixture

class NaturalProjectReferenceTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ReviewedChatTests('test_actual_chat_rephrasing_and_no_memory_write')
        self.h.setUp();self.addCleanup(self.h.doCleanups)

    def test_scoped_sources_through_http(self):
        h=self.h;owner="mochi-local"
        before=h.app.runtime.memory.records_for_agent(owner)
        cases=(
            ("What did Suzuki find about bird calls?", "reversed sequence", "10.1038/ncomms10986"),
            ("What did SNO show?", "non-electron contribution", "10.1103/PhysRevLett.89.011301"),
            ("What is a proton?", "valence-quark", "U.S. Department of Energy"),
            ("What did Monash report about polarons?", "zero temperature", "10.1103/x2xb-6hzv"),
            ("What did Sharma find about whale codas?", "8,719", "10.1038/s41467-024-47221-8"),
            ("What did Tero show about slime mold?", "Tokyo", "10.1126/science.1177894"),
            ("What does our research say about meroblastic cleavage?", "incomplete cleavage", "Research Supplement"),
            ("What is our cache guidance?", "regex cache churn", "Journey Doctrine"),
            ("What did we learn about launcher and updater guidance?", "launcher", "Journey Doctrine"),
            ("What does Mochi’s doctrine say about whole-record context selection?", "complete high-relevance records", "Journey Doctrine"),
            ("What did the Mochi project teach us about incomplete action frame?", "argument", "Journey Doctrine"),
        )
        for i,(prompt,fragment,citation) in enumerate(cases):
            session="natural-source-"+str(i)
            with self.subTest(prompt=prompt):
                result=h.ask(prompt,session)
                self.assertIn(fragment.casefold(),result["display_text"].casefold(),result)
                self.assertNotIn("http",result["display_text"])
                self.assertTrue(result["reference_only"])
                self.assertFalse(result["history_retained"])
                self.assertIn(citation,h.ask("What is your source?",session)["text"])
                self.assertEqual(packs.saved(h.app),[])
        # Existing general Academy answer keeps precedence; a new exact
        # project-source lookup must replace its prior viewer receipt.
        h.ask("What is quantum entanglement?","source-switch")
        h.ask("What is our source shelf doctrine?","source-switch")
        source=h.ask("What is your source?","source-switch")["text"]
        self.assertIn("Journey Doctrine",source)
        self.assertNotIn("Local Academy",source)
        self.assertEqual(h.app.runtime.memory.records_for_agent(owner),before)
        self.assertEqual(h.adapter.calls,0)

    def test_unrelated_or_ambiguous_does_not_open_any_pack(self):
        h=self.h
        ordinary=("What are whales?","What is a bird?","What is cache?",
                  "What did Suzuki find?","What did Suzuki find about cars?",
                  "What did SNO show about video games?","What is my proton?",
                  "What if Suzuki found something about bird calls?",
                  "Don't tell me about quantum exchange","Translate: What did SNO show?",
                  "I said what is our cache guidance?","What did Suzuki find about bird calls and cars?",
                  "What did Suzuki not find about bird calls?",
                  "What is your cache guidance?", "what is quantum exchange in a board game?")
        with patch.object(packs,"_mounted_pack",side_effect=AssertionError("irrelevant source read")):
            for prompt in ordinary:
                with self.subTest(prompt=prompt):
                    self.assertIsNone(packs.project_reference(h.app,"mochi-local",prompt))
            self.assertIsNone(packs.project_reference(h.app,"visitor", "What is our cache guidance?"))
            with patch.object(h.app.runtime,"require_operator_sessions",True):
                self.assertIsNone(packs.project_reference(h.app,"mochi-local","What did SNO show?"))

    def test_unknown_held_and_tampered_source_refuses_without_guessing(self):
        h=self.h; before=h.app.runtime.memory.records_for_agent("mochi-local")
        h.ask("What did SNO show?","source-refusal-test")
        for q in ("What does our doctrine say about held universal accelerator?",
                  "What does our research say about nonexistent blue zirconium data?"):
            result=h.ask(q,"source-refusal-test")
            self.assertIn("don't have one exact usable reference",result["text"])
            self.assertNotIn("universal speedup",result["text"])
            self.assertNotIn("10.1103/PhysRevLett.89.011301",h.ask("What is your source?","source-refusal-test")["text"])
        with patch.object(packs,"_read_bundled_bytes",side_effect=ValueError("tampered archive")):
            result=h.ask("What did SNO show?","bad-source-test")
            self.assertIn("can't verify",result["text"])
            self.assertNotIn("flavor transformation",result["text"])
        # A local custom/older copy shadows the official bundle intentionally.
        # Do not route it automatically or overwrite it.
        pack_file=packs.folder(h.app)/"collective-research-supplement.json"
        pack_file.parent.mkdir(parents=True,exist_ok=True);pack_file.write_text("owner fixture")
        self.assertIn("can't verify",h.ask("What did SNO show?","local-custom-test")["text"])
        self.assertEqual(pack_file.read_text(),"owner fixture")
        self.assertEqual(h.app.runtime.memory.records_for_agent("mochi-local"),before)
        self.assertEqual(h.adapter.calls,0)

if __name__=="__main__": unittest.main()
