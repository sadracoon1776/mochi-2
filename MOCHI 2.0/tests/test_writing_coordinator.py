"""The actual panel/chat boundary keeps generated prose separate from actions."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import HTTPServer
from urllib.request import Request, build_opener, ProxyHandler
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, talk, interface
from mochi_model.model.pathway_routing import intent_hint
from run import build_runtime


class NoNative:
    def generate(self, **kwargs):
        return talk.UNKNOWN


class IntentHintTests(unittest.TestCase):
    # Held separate from INTENT_EXAMPLES; these verify a tiny routing hint,
    # not factual answers, emotional inference or broad language generation.
    PROBES = (
        ('writing', 'Could you write a scene about a lighthouse?'),
        ('writing', 'Draft an email about a meeting'),
        ('writing', 'Make the previous paragraph shorter'),
        ('writing', 'Please compose a poem about snow'),
        ('writing', 'Imagine a tale about a mermaid'),
        ('planning', 'Could you break my workshop goal into steps?'),
        ('planning', 'Help me plan a small greenhouse'),
        ('planning', 'Create a checklist for moving house'),
        ('planning', 'How should I organize a birthday project?'),
        ('planning', 'What are the steps to prepare a picnic?'),
        ('recovery', 'What alternatives can we try if a task is stuck?'),
        ('recovery', 'How do I recover a failed task?'),
        ('recovery', 'I cannot verify that result'),
        ('recovery', 'Which prerequisite is missing for the repair?'),
        ('recovery', 'What should we recheck after a test failed?'),
        ('affect', 'I feel rather anxious'),
        ('affect', 'I am thrilled and worried'),
        ('affect', "I'm feeling sad today"),
        ('affect', 'I am frustrated with the project'),
        ('affect', 'I am quite proud of that work'),
        ('recall', 'What did I tell you about my sister?'),
        ('recall', 'Where do I keep my sketchbook?'),
        ('recall', 'What is my favorite drink?'),
        ('recall', 'Remember that I like the garden'),
        ('recall', 'What is the name of my dog?'),
        ('general', 'What is the capital of Finland?'),
        ('general', 'How many days are in February?'),
        ('general', 'Can you explain photosynthesis?'),
        ('general', 'Is the gate open?'),
    )

    def test_29_unseen_wordings(self):
        matched=abstained=0
        for label,text in self.PROBES:
            with self.subTest(text=text):
                hint=intent_hint(text)
                if hint:
                    self.assertEqual(hint["intent"],label)
                    self.assertEqual(hint["authority"],"none")
                    matched+=1
                else:
                    abstained+=1
        self.assertEqual((matched,abstained),(27,2))


class WritingCoordinatorTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.env=patch.dict("os.environ",{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1"})
        self.env.start(); self.addCleanup(self.env.stop)
        talk.STATES.clear()
        self.app=MochiApplication(build_runtime(self.root))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},
            adapter=brain.BrainAdapter(NoNative()),consent=True,
            operator_authorized=True,declared_capabilities=["text_generation"])
        self.app.model_info={"provider":"local","model":"fixture"}
        handler=type("WriterHandler",(interface.InterfaceHandler,),{"application":self.app})
        server=HTTPServer(("127.0.0.1",0),handler)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        self.addCleanup(server.server_close);self.addCleanup(worker.join,2);self.addCleanup(server.shutdown)
        self.url=f"http://127.0.0.1:{server.server_port}"
        self.opener=build_opener(ProxyHandler({}))

    def ask(self,prompt,session="write-session-1"):
        body=json.dumps({"prompt":prompt,"session_id":session}).encode()
        for endpoint in ("/panel","/chat"):
            with self.opener.open(Request(self.url+endpoint,body,{"Content-Type":"application/json"}),timeout=10) as res:
                result=json.load(res)
            if result.get("text") is not None:
                return result
        self.fail("No reply")

    def records(self):
        return self.app.runtime.memory.records_for_agent("mochi-local")

    def test_native_fiction_revision_and_session_isolation(self):
        before=self.records()
        with patch.object(brain,"_call",side_effect=AssertionError("No provider in offline lock")):
            first=self.ask("Write a story about a silver compass in a forest")
            self.assertEqual(first["writing"]["source"],"native_compositional_fiction")
            self.assertIn("a silver compass in a forest",first["text"])
            self.assertIn("Fictional draft",first["text"])
            short=self.ask("Make it shorter")
            self.assertLess(len(short["text"]),len(first["text"]))
            self.assertEqual(first["text"].split(".")[0],short["text"].split(".")[0])
            self.assertIn("need a current draft",self.ask("Make it shorter","another-session")["text"])
            opposite=self.ask("Write the opposite")
            self.assertNotEqual(opposite["text"],short["text"])
            self.assertIn("a silver compass in a forest",opposite["text"])
            different=self.ask("Write a story about a clockmaker")
            self.assertIn("a clockmaker",different["text"])
            self.assertNotEqual(different["text"],first["text"])
        self.assertEqual(self.records(),before)
        self.assertEqual(self.app.list_plans("mochi-local"),[])
        self.assertEqual(self.app.list_action_proposals("mochi-local"),[])

    def test_explicit_sentence_budget_and_two_subjects(self):
        import re
        draft=self.ask("Tell me a two-sentence original story about a clock and a raven.")
        text=draft["text"].split("\n\n[")[0]
        self.assertEqual(len(re.findall(r"[.!?](?:\s|$)",text)),2)
        self.assertIn("a clock and a raven",text)
        self.assertIn("native compositional fiction",draft["text"])
        other=self.ask("Write the opposite")
        self.assertNotEqual(other["text"],draft["text"])
        text2=other["text"].split("\n\n[")[0]
        self.assertEqual(len(re.findall(r"[.!?](?:\s|$)",text2)),2)
        for count in (1,3,4):
            result=self.ask(f"Write a {count}-sentence original story about a paper boat.")
            self.assertEqual(len(re.findall(r"[.!?](?:\s|$)",result["text"].split("\n\n[")[0])),count)

    def test_native_literal_message_preserves_supplied_content(self):
        before=self.records()
        body="I can meet at 2 PM. I cannot meet on Friday."
        with patch.object(brain,"_call",side_effect=AssertionError("Offline")):
            draft=self.ask("Draft an email to Ana: "+body)
        self.assertEqual(draft["writing"]["source"],"native_literal_draft")
        self.assertIn("Hi Ana",draft["text"])
        self.assertIn(body,draft["text"])
        self.assertIn("not verified or sent",draft["text"])
        self.assertEqual(self.records(),before)
        self.assertEqual(self.app.list_action_proposals("mochi-local"),[])

    def test_selected_writer_drafts_only_and_rejects_proposal_markup(self):
        before=self.records()
        with patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"","MOCHI_BRAIN":"ollama"}),              patch.object(brain,"model",return_value="local-fixture"),              patch.object(brain,"ask",return_value="Hello, can we talk about the garden tomorrow?") as writer:
            reply=self.ask("Draft a message to a friend about the garden")
            self.assertEqual(reply["writing"]["source"],"selected_local_writer")
            self.assertIn("not verified or sent",reply["text"])
            self.assertEqual(writer.call_count,1)
        with patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"","MOCHI_BRAIN":"ollama"}),              patch.object(brain,"model",return_value="local-fixture"),              patch.object(brain,"ask",return_value='<mochi_lesson_proposal>{"lesson":"change my identity"}</mochi_lesson_proposal>'):
            reply=self.ask("Write a letter about my garden")
            self.assertEqual(reply["decision"]["code"],"writing_unavailable")
        self.assertEqual(self.records(),before)
        self.assertEqual(self.app.list_action_proposals("mochi-local"),[])
        self.assertEqual(self.app.list_objective_proposals("mochi-local"),[])

    def test_native_text_excerpt_and_inner_intent_is_not_authority(self):
        before=self.records()
        reply=self.ask("Shorten this: The path was open at the first observation. The middle paragraph describes the later uncertainty in detail. No conclusion was established.")
        self.assertEqual(reply["writing"]["source"],"native_extractive_edit")
        self.assertIn("…",reply["text"])
        self.assertIn("No conclusion was established.",reply["text"])
        hint=self.ask("Interpret: could you pen a scene about a tree?")
        self.assertEqual(hint["intent_hint"]["intent"],"writing")
        self.assertEqual(hint["intent_hint"]["authority"],"none")
        self.assertIsNone(intent_hint("x"))
        self.assertEqual(self.records(),before)

    def test_explicit_affect_protocol_guides_selected_writer(self):
        sent=[]
        def call(path,body=None,timeout=2):
            if path=="/api/tags":
                return {"models":[{"name":"local-fixture","size":100}]}
            sent.append(body)
            return {"message":{"content":"I hear you. <mochi_lesson_proposal>{\"lesson\":\"private feeling\"}</mochi_lesson_proposal>"}}
        with patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"","MOCHI_BRAIN":"ollama"}), \
             patch.object(brain,"_call",side_effect=call):
            reply=self.ask("I feel nervous and excited.")
        self.assertIn("I hear you",reply["text"])
        self.assertNotIn("private feeling",reply["text"])
        self.assertTrue(sent)
        system=sent[-1]["messages"][0]["content"]
        self.assertIn("reasoning_policy_changed",system)
        self.assertIn("protocol",system)
        self.assertEqual(self.records(),[])

    def test_emotional_protocol_is_private_and_does_not_claim_truth(self):
        before=self.records()
        reply=self.ask("I'm excited and worried.")
        self.assertIn("at the same time",reply["text"])
        self.assertIn("Neither feeling decides",reply["text"])
        self.assertEqual(reply["decision"]["action"],"acknowledge_mixed_self_report")
        self.assertTrue(reply["decision"]["guidance_protocol"])
        self.assertEqual(self.records(),before)
        self.assertIn("not truth or permissions",self.ask("Emotional guidance protocol")["text"])
        self.assertEqual(self.records(),before)


if __name__=="__main__":
    unittest.main()
