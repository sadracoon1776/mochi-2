"""Exact local Academy definition demands: source-specific, never general dictionary facts."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from mochi_model import academy
import test_reviewed_chat_reasoning as fixture

class AcademyDefinitionDemandTests(unittest.TestCase):
    def setUp(self):
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups);self.h=h

    def ask(self,text):
        return self.h.ask(text)

    def test_fresh_definitions_have_exact_attributed_source_and_no_writes(self):
        rows={r["question"]:r for r in academy.lessons()}
        before=self.h.app.runtime.memory.records_for_agent("mochi-local")
        archive=self.h.app.knowledge_confidence.archive_fingerprint()
        for query,question in (
            ("Could you explain what interoception means?","What is interoception?"),
            ("What is meant by bounded agent autonomy?","What is bounded agent autonomy?"),
            ("What does a counterargument mean?","What is a counterargument?"),
            ("Could you tell me what's data provenance?","What is data provenance?"),
            ("Please define semantic interoperability.","What is semantic interoperability?"),
            ("What does word-sense linking mean?","What is word-sense linking?"),
            ("What does the word cue overload mean?","What is cue overload?"),
        ):
            result=self.ask(query)
            self.assertIn(rows[question]["answer"],result["text"])
            self.assertIn("Local Academy reference",result["text"])
            self.assertTrue(result.get("reference_only"),result)
            self.assertNotRegex(result["text"],r"(?i)https?://")
        self.h.start_app()
        self.assertIn(rows["What is an audit trail?"]["answer"],self.ask("What does audit trail mean?")["text"])
        self.assertEqual(self.h.app.runtime.memory.records_for_agent("mochi-local"),before)
        self.assertEqual(self.h.app.knowledge_confidence.archive_fingerprint(),archive)
        self.assertEqual(self.h.adapter.calls,0)

    def test_owner_teachings_kept_distinct_and_conflicts_not_hidden(self):
        self.ask("Teach: What is an audit trail? = My provisional definition.")
        result=self.ask("What does audit trail mean?")
        self.assertIn("My provisional definition",result["text"])
        self.assertIn("review needed",result["text"])
        # The old write signatures are unchanged; different alias a distinct
        # teaching, not an automatic replacement or independent proof.
        self.ask("Teach: Define audit trail = A different owner account.")
        current=self.ask("Could you explain what audit trail means?")
        self.assertIn("conflicting saved answers",current["text"])
        self.assertNotIn("My provisional definition",current["text"])

    def test_protected_unknown_nondefinition_and_named_only_boundaries(self):
        for q in ("What is a neutrino?", "What is a semitone in music?",
                  "Could you explain what neural mycelium means?",
                  "What does my data provenance mean?",
                  "What does cue overload mean for my test?",
                  "What does data provenance mean if no information is stored?",
                  "If I define data provenance, what happens?",
                  '"What is a counterargument?"',
                  "What is the opposite of data provenance?",
                  "What is a counterargument in 2030?"):
            self.assertIsNone(academy.direct_question(q),q)
            result=self.ask(q)
            self.assertNotIn("Local Academy reference",result["text"],q)
        self.assertEqual(self.h.app.runtime.memory.records_for_agent("mochi-local"),[])

    def test_modified_source_withholds_implicit_definition(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            academy_dir=root/"mochi_model/academy_data";shutil.copytree(academy.ROOT,academy_dir)
            shutil.copyfile(academy.ROOT.parent/"reference-assets.json",academy_dir.parent/"reference-assets.json")
            (academy_dir/"senses.txt").write_bytes(b"tampered")
            with patch.object(academy,"ROOT",academy_dir):
                reply=academy.direct_question("Could you explain what interoception means?")
                self.assertIn("couldn't verify",reply)
                self.assertNotIn("Interoception concerns signals",reply)
            (academy_dir/"senses.txt").write_bytes((academy.ROOT/"senses.txt").read_bytes())
            path=academy_dir/"lessons.json"
            rows=json.loads(path.read_text(encoding="utf-8"))
            rows[0]["answer"]="A forged definition. https://example.invalid"
            path.write_text(json.dumps(rows),encoding="utf-8")
            with patch.object(academy,"ROOT",academy_dir):
                self.assertIn("couldn't verify",academy.direct_question("What is meant by rhetoric?"))

if __name__=="__main__":unittest.main()
