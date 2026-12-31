"""Real serial local HTTP foreground with a deliberately slow, isolated draft."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.request import Request, build_opener, ProxyHandler

from mochi.application import MochiApplication
from mochi_model import background, brain, interface, server, talk
from run import build_runtime


class BackgroundDraftTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.app = MochiApplication(build_runtime(Path(self.folder.name)))
        self.app.model_info = {"provider": "local", "model": "native"}
        self.calls = []
        self.entered = threading.Event()
        self.release = threading.Event()
        self.addCleanup(self.release.set)
        self.output = "A fictional silver fox crossed the village square."
        self.done_reason = "stop"
        class Native:
            def generate(inner, *, system_prompt, message):
                return "Native foreground reply."
        self.app.connect_agent(agent_id="mochi-local",
            identity={"name":"Mochi","role":"local assistant"}, adapter=brain.BrainAdapter(Native()),
            consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        self.env = patch.dict(os.environ, {"MOCHI_BRAIN":"ollama","MOCHI_OLLAMA_MODEL":"fixture","MOCHI_OFFLINE_LOCK":"0"})
        self.env.start(); self.addCleanup(self.env.stop)
        def provider(path, body=None, **kw):
            if path == "/api/tags":
                return {"models":[{"name":"fixture"}]}
            self.calls.append(body)
            self.entered.set()
            if not self.release.wait(8):
                raise TimeoutError("fixture timeout")
            return {"done":True,"done_reason":self.done_reason,"message":{"content":self.output}}
        self.mock = patch.object(brain, "_call", side_effect=provider)
        self.mock.start(); self.addCleanup(self.mock.stop)
        self.app.context_sources.append(lambda owner, message: brain.teachings(self.app,owner,message) if brain.model(self.app,owner) else [])
        handler=type("BoundedDraftHandler",(interface.InterfaceHandler,),{"application":self.app,"extension_id":""})
        self.http=server.LocalHTTPServer(("127.0.0.1",0),handler)
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.opener=build_opener(ProxyHandler({}))
        self.base="http://127.0.0.1:"+str(self.http.server_port)
        talk.STATES.clear()

    def ask(self,prompt,session="background-a"):
        body=json.dumps({"prompt":prompt,"session_id":session}).encode()
        for endpoint in ("/panel","/chat"):
            req=Request(self.base+endpoint,body,{"Content-Type":"application/json"})
            with self.opener.open(req,timeout=5) as resp:
                answer=json.load(resp)
            if answer.get("text"):
                return answer
        self.fail("No response")

    def wait_ready(self, session="background-a"):
        for _ in range(100):
            result=self.ask("Background status",session)
            if result.get("decision",{}).get("action") not in ("running",):
                return result
            time.sleep(.01)
        self.fail("Draft did not complete")

    def start(self):
        result=self.ask("Background: write a long story about a silver fox.")
        self.assertEqual(result["decision"]["action"],"started",result)
        self.assertTrue(self.entered.wait(3))
        return result

    def test_running_job_keeps_foreground_and_other_session_responsive(self):
        result=self.start()
        self.assertTrue(result["private_turn"]); self.assertFalse(result["history_retained"])
        start=time.monotonic()
        self.assertEqual(self.ask("Calculate 7/8 of 64")["text"],"56")
        self.assertEqual(self.ask("Who are you?","background-b")["text"],"Native foreground reply.")
        self.assertEqual(self.ask("Tell me about a ceramic bowl.")["text"],"Native foreground reply.")
        self.assertLess(time.monotonic()-start,2.0)
        self.assertEqual(len(self.calls),1)
        self.assertIn("no background",self.ask("Background result","background-b")["text"].lower())
        self.assertEqual(self.ask("Background: write a story about a hill.","background-b")["decision"]["action"],"busy")
        self.assertNotIn(self.output,self.ask("Background result")["text"])
        self.release.set(); self.assertEqual(self.wait_ready()["decision"]["action"],"ready")
        answer=self.ask("Background result")
        self.assertIn(self.output,answer["text"]); self.assertIn("not independently fact-verified",answer["text"])
        self.assertTrue(answer["private_turn"]); self.assertFalse(answer["history_retained"])
        self.assertIn("no background",self.ask("Background result")["text"].lower())
        self.assertNotIn(self.output,json.dumps(self.app._sessions))
        self.assertNotIn("silver fox",json.dumps(self.app._sessions))
        self.assertEqual(len(self.calls),1)

    def test_offline_local_ollama_keeps_background_and_native_foreground(self):
        with patch.dict(os.environ, {"MOCHI_OFFLINE_LOCK":"1", "MOCHI_ALLOW_LOCAL_OLLAMA":"1"}):
            self.assertIn("fixture",self.ask("Brain models")["text"])
            self.start()
            self.assertEqual(self.ask("Calculate 7/8 of 64")["text"],"56")
            self.assertEqual(self.ask("Tell me about a ceramic bowl.")["text"],"Native foreground reply.")
            self.release.set()
            self.assertEqual(self.wait_ready()["decision"]["action"],"ready")
            self.assertIn(self.output,self.ask("Background result")["text"])
            self.assertEqual(len(self.calls),1)

    def test_cancel_and_forget_discard_pending_output_and_block_second_worker(self):
        self.start()
        result=self.ask("Background cancel")
        self.assertEqual(result["decision"]["action"],"cancelled")
        self.assertEqual(self.ask("Background: write a story about a hill.")["decision"]["action"],"busy")
        self.ask("Forget our conversation")
        self.release.set()
        for _ in range(100):
            if not background.busy(self.app):break
            time.sleep(.01)
        self.assertFalse(background.busy(self.app))
        self.assertIn("no background",self.ask("Background result")["text"].lower())
        self.assertNotIn(self.output,json.dumps(self.app._sessions))
        self.assertEqual(len(self.calls),1)

    def test_secret_or_unsafe_job_is_not_launched(self):
        self.ask("Background: write a note about my password: fixturesecret.")
        self.assertFalse(self.entered.is_set())
        self.assertEqual(self.calls,[])
        result=self.ask("Background: delete all files.")
        self.assertEqual(result["decision"]["action"],"invalid")
        self.assertEqual(self.calls,[])

    def test_invalid_control_block_is_rejected(self):
        self.output="<mochi_lesson_proposal>invalid</mochi_lesson_proposal>"
        self.start();self.release.set()
        self.assertEqual(self.wait_ready()["decision"]["action"],"failed")
        result=self.ask("Background result")
        self.assertNotIn("invalid</",result["text"])
        self.assertEqual(result["decision"]["action"],"failed")

    def test_truncated_response_is_not_delivered_as_complete(self):
        self.done_reason="length"
        self.start();self.release.set()
        self.assertEqual(self.wait_ready()["decision"]["action"],"failed")
        result=self.ask("Background result")
        self.assertNotIn(self.output,result["text"])
        self.assertEqual(result["decision"]["action"],"failed")

    def test_repetitive_neural_draft_is_quarantined_not_delivered(self):
        sentence = "The bright old lantern stood among seven neatly arranged blue pots in the square."
        self.output = " ".join([sentence] * 8)
        self.start(); self.release.set()
        self.assertEqual(self.wait_ready()["decision"]["action"], "failed")
        result = self.ask("Background result")
        self.assertNotIn(sentence, result["text"])
        self.assertEqual(result["decision"]["action"], "failed")
        self.assertEqual(len(self.calls), 1)

    def test_recurrence_guard_detects_paragraph_recycling(self):
        passage = ("The river wandered past the valley of lilacs and continued towards the distant "
                   "fields. Birds sang over the wooden bridge as the villagers gathered at dawn.")
        text = passage + " A young woman found a book by the fence. " + passage
        self.assertTrue(background._repetitive(text))

    def test_recurrence_guard_permits_short_refrain_and_related_subject(self):
        self.assertFalse(background._repetitive("Rain falls. Rain falls. The village wakes."))
        self.assertFalse(background._repetitive(
            "The garden has a gate on its western side. "
            "The gardener opens the gate every morning before watering the flowers. "
            "The garden has a stone path down to the stream. "
            "At sunset the gardener closes the gate and walks back through the village. "
            "There are small birds nesting nearby in the old maple tree."))

    def test_direct_forget_discards_result_even_before_collection(self):
        self.start()
        self.app.forget_session("mochi-local","background-a")
        self.release.set()
        for _ in range(100):
            if not background.busy(self.app):break
            time.sleep(.01)
        self.assertFalse(background.busy(self.app))
        self.assertIn("no background",self.ask("Background result")["text"].lower())

    def test_native_literal_draft_uses_no_provider_and_is_not_long_neural_answer(self):
        result=self.ask("Background: Draft an email to Sam: The library opens at nine.")
        self.assertEqual(result["decision"]["action"],"started",result)
        self.assertEqual(self.wait_ready()["decision"]["action"],"ready")
        result=self.ask("Background result")
        self.assertIn("The library opens at nine.",result["text"])
        self.assertIn("Native offline draft",result["text"])
        self.assertEqual(self.calls,[])

    def test_provider_selection_change_invalidates_pending_job(self):
        self.start()
        brain.select(self.app,"mochi-local",None)
        self.release.set()
        for _ in range(100):
            if not background.busy(self.app):break
            time.sleep(.01)
        self.assertFalse(background.busy(self.app))
        self.assertIn("no background",self.ask("Background result")["text"].lower())

    def test_restart_has_no_job_receipt_or_output(self):
        self.start()
        self.release.set(); self.wait_ready()
        new=MochiApplication(build_runtime(Path(self.folder.name)))
        self.assertFalse(background.busy(new))
        self.assertIsNone(getattr(new,"_background_drafts",None))
        self.assertNotIn(self.output,json.dumps(new._sessions))


if __name__ == "__main__":
    unittest.main()
