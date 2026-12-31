"""Explicit natural-language edits use existing private draft coordination."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from mochi_model import server,talk,brain
from run import build_runtime

class NaturalShortening(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.env=patch.dict("os.environ",{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"0"})
        self.env.start();self.addCleanup(self.env.stop)
        builder=patch.object(server,"build_runtime",lambda:build_runtime(Path(self.folder.name)))
        builder.start();self.addCleanup(builder.stop)
        provider=patch.object(brain,"_call",side_effect=AssertionError("external provider"))
        provider.start();self.addCleanup(provider.stop)
        talk.STATES.clear();self.addCleanup(talk.STATES.clear)
        self.app=server.build_application()
    def say(self,text,session="natural-shorten-fixture"):
        return talk.respond(self.app,server.AGENT_ID,text,session_id=session)
    def test_fresh_edits_preserve_exact_sentences_and_no_memory(self):
        body="The archive holds six original books, and none are for sale. A temporary visitor offered to buy all six books yesterday. The archive remains closed to sales."
        expected="The archive holds six original books, and none are for sale. … The archive remains closed to sales."
        before=self.app.runtime.memory.records_for_agent(server.AGENT_ID)
        for i,prefix in enumerate(("Could you shorten this paragraph: ","Please make the following text shorter: ",
                                  "Shorten the following draft: ","Would you make this text shorter: ",
                                  "Make the following paragraph shorter: ","Can you shorten this draft: ")):
            reply=self.say(prefix+body,session=f"natural-edit-{i:04d}")
            self.assertEqual(reply["writing"]["source"],"native_extractive_edit")
            self.assertTrue(reply["text"].startswith(expected),reply)
        self.assertEqual(self.app.runtime.memory.records_for_agent(server.AGENT_ID),before)
    def test_revision_only_in_current_draft_session(self):
        a=self.say("Write a story about a lantern",session="edit-draft-one")
        self.assertIn("writing",a)
        b=self.say("Make the previous paragraph shorter",session="edit-draft-one")
        self.assertEqual(b["writing"]["status"],"draft_only")
        c=self.say("Shorten the previous draft",session="edit-draft-two")
        self.assertIn("I need a current draft",c["text"])
        self.assertNotIn("writing",c)
    def test_aliases_do_not_capture_unrelated_task_actions(self):
        for prompt in ("Shorten the path to the river","What does shorten this paragraph mean?",
                       "Make this paragraph shorter and save it", "The book says: shorten this paragraph",
                       "Translate 'make this paragraph shorter' into Latin","Please shorten the previous draft and publish it"):
            self.assertIsNone(brain.writing_demand(prompt),prompt)
            self.assertIsNone(brain.writing_followup(prompt),prompt)
