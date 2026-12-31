"""Approved guidance can be explicitly reused only as a pure list procedure."""
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi.governance import Registry
from mochi_model import brain, panel, talk, text_tasks
from run import build_runtime

class NoModel:
    def generate(self, **kwargs):
        raise AssertionError("An explicit bounded skill invocation must not use the model")

class ApprovedListSkillTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env=patch.dict("os.environ",{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_OLLAMA_MODEL":""})
        env.start()
        self.addCleanup(env.stop)
        self.reset()

    def reset(self):
        talk.STATES.clear()
        self.app=MochiApplication(build_runtime(Path(self.tmp.name)))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},
            adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,
            declared_capabilities=["text_generation"])
        self.store=self.app.runtime.memory

    def command(self, text):
        return panel.handle(self.app,"mochi-local",text)

    def propose(self,name,steps):
        self.assertIn("proposal",self.command("Skill: "+name+": "+"; ".join(steps)))
        listing=self.command("review")
        code=re.search(r"^- ([a-f0-9]{12}):",listing,re.M)
        self.assertIsNotNone(code)
        return code[1]

    def approve(self,name,steps):
        code=self.propose(name,steps)
        self.assertEqual(self.command("approve review "+code),"Approved.")

    def ask(self,prompt):
        return talk.respond(self.app,"mochi-local",prompt,session_id="skill-fixture-local")

    def assert_withheld(self,prompt):
        result=self.ask(prompt)
        self.assertNotEqual(result.get("decision",{}).get("action"),"completed")
        self.assertNotEqual(result.get("history_retained"),True)

    def test_practice_and_exact_approval_after_restart(self):
        steps=["remove exact duplicates from this list","sort this list alphabetically","format this list as a numbered list"]
        code=self.propose("Indigo register",steps)
        self.assert_withheld("Use skill Indigo register: Zebra, Apple, Zebra")
        self.assertEqual(self.command("approve review "+code),"Approved.")
        self.assertIn("Nothing waiting",self.command("approve review "+code))
        rows=Registry(self.store).items("mochi-local","skill","approved")
        self.reset()
        self.assertEqual(Registry(self.store).items("mochi-local","skill","approved"),rows)
        saved=self.store.records_for_agent("mochi-local")
        for _ in range(3):
            result=self.ask("Use skill indigo register: Zebra, Apple, Zebra, apple")
            self.assertEqual(result["text"],"1. Apple\n2. apple\n3. Zebra")
            self.assertEqual(result["decision"]["execution_scope"],"literal_text_only")
            self.assertEqual(result["decision"]["version"],1)
            self.assertFalse(result["history_retained"])
        self.assertEqual(self.store.records_for_agent("mochi-local"), saved)

    def test_version_and_retirement_are_current_not_fuzzy(self):
        self.approve("Green list",["reverse the order","format this list as bullet points"])
        self.assertEqual(self.ask("Use skill Green list: pear, apple")["text"],"- apple\n- pear")
        self.assert_withheld("Use skill Green: pear, apple")
        self.approve("Green list",["sort this list in reverse alphabetical order","join this list with commas"])
        result=self.ask("Use skill Green list: pear, apple")
        self.assertEqual(result["text"],"pear, apple")
        self.assertEqual(result["decision"]["version"],2)
        self.assertIn("version 1",self.command("rollback skill Green list"))
        self.assertEqual(self.ask("Use skill Green list: pear, apple")["text"],"- apple\n- pear")
        self.assertEqual(self.command("retire skill Green list"),"Retired.")
        self.assert_withheld("Use skill Green list: pear, apple")

    def test_invalid_prose_and_data_are_never_dispatched(self):
        self.approve("Unsafe example",["inspect files in workspace","delete files"])
        self.assert_withheld("Use skill Unsafe example: plum, pear")
        self.approve("Bad output ordering",["format this list as bullet points","reverse the order"])
        self.assert_withheld("Use skill Bad output ordering: plum, pear")
        self.approve("Exact list",["remove exact duplicates from this list","format this list as bullet points"])
        for input_value in ["", "a, b; c", "a, , b", "x"*1601]:
            self.assert_withheld("Use skill Exact list: "+input_value)
        before=self.store.records_for_agent("mochi-local")
        self.ask("Use skill Exact list: remember apples, pear, remember apples")
        self.assertEqual(self.store.records_for_agent("mochi-local"),before)
        self.assert_withheld("Use skill Not an approved name: banana, pear")

    def test_owner_and_reviewed_reference_boundaries(self):
        self.approve("Private list",["reverse the order","format this list as bullet points"])
        foreign=text_tasks.approved_list_skill(self.app,"visitor-agent","Use skill Private list: a, b")
        self.assertEqual(foreign["status"],"clarify")
        self.app.runtime.require_operator_sessions=True
        try:
            strict=text_tasks.approved_list_skill(self.app,"mochi-local","Use skill Private list: a, b")
            self.assertEqual(strict["status"],"clarify")
        finally:
            self.app.runtime.require_operator_sessions=False
        with patch("mochi.skills.support_status",return_value=(False,"source withdrawn")):
            self.assert_withheld("Use skill Private list: a, b")

    def test_panel_first_private_invocation_never_creates_session_receipt(self):
        import hashlib
        import json
        import threading
        from http.server import HTTPServer
        from urllib.request import Request, build_opener, ProxyHandler
        from urllib.error import HTTPError
        from mochi_model import interface
        self.approve("Read-only roster",["sort this list alphabetically","join this list with commas"])
        self.app._session("visitor-fixture","session-foreign-fixture")
        handler=type("SkillHTTPHandler",(interface.InterfaceHandler,),{"application":self.app})
        server=HTTPServer(("127.0.0.1",0),handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join,2)
        self.addCleanup(server.shutdown)
        opener=build_opener(ProxyHandler({}))
        base=f"http://127.0.0.1:{server.server_port}"
        def snapshot():
            return {str(p.relative_to(self.tmp.name)):(hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)
                    for p in Path(self.tmp.name).rglob("*") if p.is_file()}
        before=snapshot()
        def post(path,session):
            data=json.dumps({"prompt":"Use skill Read-only roster: pear, apple","session_id":session}).encode()
            with opener.open(Request(base+path,data,{"Content-Type":"application/json"}),timeout=5) as res:
                return json.load(res)
        for i in range(20):
            sid=f"skill-new-session-{i:03}"
            self.assertIsNone(post("/panel",sid)["text"])
            result=post("/chat",sid)
            self.assertEqual(result["text"],"apple, pear")
            self.assertTrue(result["private_turn"])
            self.assertFalse(result["history_retained"])
        for path in ("/panel","/chat"):
            with self.assertRaises(HTTPError) as err:
                post(path,"session-foreign-fixture")
            self.assertEqual(err.exception.code,400)
        self.assertEqual(snapshot(),before)

    def test_ordinary_mention_is_not_an_invocation(self):
        for prompt in ("Use skill in a sentence.", "What does use skill mean?", "Use skilled reasoning."):
            self.assertFalse(text_tasks.skill_invocation(prompt))
            self.assertIsNone(text_tasks.approved_list_skill(self.app,"mochi-local",prompt))
        self.assertTrue(text_tasks.skill_invocation("Use skill"))
        self.assertTrue(text_tasks.skill_invocation("Use skill exact name: red, blue"))
