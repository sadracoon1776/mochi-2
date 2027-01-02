"""A chain executes only the exact current approved pure skills; fault fixtures
are injected and explicitly distinguished from actual observed native errors.
"""
from collections import Counter
import hashlib
import json
from http.server import HTTPServer
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError

from mochi_model import infinity_skill_chain as chain, interface, text_tasks, talk
import test_approved_list_skills as fixture


class ChainTests(unittest.TestCase):
    command="Chain skills Indigo register > Reverse roster: Zebra, Apple, Zebra, apple"

    def setUp(self):
        self.h=fixture.ApprovedListSkillTests("test_practice_and_exact_approval_after_restart")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.h.approve("Indigo register",["remove exact duplicates from this list",
            "sort this list alphabetically","format this list as a numbered list"])
        self.h.approve("Reverse roster",["reverse the order","format this list as bullet points"])

    def ask(self, prompt=None):
        return self.h.ask(prompt or self.command)

    def snapshot(self):
        return {p.relative_to(self.h.tmp.name):(hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)
                for p in Path(self.h.tmp.name).rglob("*") if p.is_file()}

    def test_existing_approved_skills_and_dependency_order(self):
        start=self.snapshot()
        reply=self.ask()
        self.assertEqual(reply["text"],"Infinity Chess: 5 verified steps, 0 recovered.\n\n- Zebra\n- apple\n- Apple")
        self.assertEqual(reply["decision"]["code"],"infinity_skill_chain")
        self.assertEqual(reply["decision"]["action"],"completed")
        self.assertEqual([r["operation"] for r in reply["decision"]["trace"]],
            ["unique","alphabetical","numbered","reverse","bullets"])
        self.assertEqual(self.snapshot(),start)
        self.assertFalse(reply["history_retained"])
        self.assertTrue(reply["private_turn"])

    def test_wrong_primary_is_rejected_and_only_failed_step_reroutes(self):
        actual=chain._primary; calls=[]
        def defective(op,items):
            calls.append(op)
            if op=="alphabetical":return ("WRONG ITEM",)
            return actual(op,items)
        with patch.object(chain,"_primary",side_effect=defective),patch.object(chain,"_alternate",wraps=chain._alternate) as alternate:
            reply=self.ask()
            self.assertEqual(reply["text"],"Infinity Chess: 5 verified steps, 1 recovered.\n\n- Zebra\n- apple\n- Apple")
            self.assertEqual(Counter(calls),Counter({"unique":1,"alphabetical":1,"numbered":1,"reverse":1,"bullets":1}))
            alternate.assert_called_once_with("alphabetical",("Zebra","Apple","apple"))
            self.assertEqual(reply["decision"]["trace"][1]["route"],"typed alternate")

    def test_two_wrong_routes_withhold_and_skip_downstream(self):
        orig=chain._primary;calls=[]
        def broken(op,items):
            calls.append(op)
            return ("false",) if op=="alphabetical" else orig(op,items)
        with patch.object(chain,"_primary",side_effect=broken),patch.object(chain,"_alternate",return_value=("false",)):
            reply=self.ask()
        self.assertEqual(calls,["unique","alphabetical"])
        self.assertEqual(reply["decision"]["action"],"blocked")
        self.assertEqual(reply["decision"]["steps"],1)
        self.assertEqual(reply["decision"]["blocked"]["operation"],"alphabetical")
        self.assertEqual([x["status"] for x in reply["decision"]["blocked"]["attempts"]],
                         ["verification_rejected","verification_rejected"])
        self.assertNotIn("false",reply["text"])
        self.assertNotIn("Zebra",reply["text"])

    def test_permissions_are_not_a_retryable_failure(self):
        with patch.object(chain,"_primary",side_effect=PermissionError("blocked")),patch.object(chain,"_alternate",side_effect=AssertionError("Must not reroute denied operation")):
            self.assertEqual(self.ask()["decision"]["action"],"blocked")
        with patch.object(chain,"_primary",side_effect=AssertionError("No execution")):
            for prompt in ("Chain skills Indigo > Reverse roster: a, b",
                "Chain skills Indigo register > Unapproved skill: a, b",
                "Chain skills Indigo register > Reverse roster: a, b; c",
                "Chain skills Indigo register > Reverse roster:",
                "Chain skills Indigo register > Reverse roster > Reverse roster > Reverse roster > Reverse roster: a,b"):
                self.assertNotEqual(self.ask(prompt).get("decision",{}).get("action"),"completed")
        with patch.object(chain,"_resolve",side_effect=AssertionError("No skill access")):
            self.assertEqual(chain.execute(self.h.app,"visitor",self.command)["status"],"blocked")
        self.h.command("retire skill Reverse roster")
        with patch.object(chain,"_primary",side_effect=AssertionError("No execution before all approvals")):
            self.assertEqual(self.ask()["decision"]["action"],"blocked")

    def test_revocation_mid_chain_preserves_receipt_but_no_publication(self):
        actual=chain._primary;calls=[]
        def revoked(op,items):
            calls.append(op)
            result=actual(op,items)
            if op=="unique":self.h.command("retire skill Reverse roster")
            return result
        with patch.object(chain,"_primary",side_effect=revoked):
            reply=self.ask()
        self.assertEqual(calls,["unique","alphabetical","numbered"])
        self.assertEqual(reply["decision"]["action"],"blocked")
        self.assertEqual(reply["decision"]["steps"],3)
        self.assertNotIn("Apple",reply["text"])

    def test_actual_panel_first_http_no_session_write(self):
        app=self.h.app
        app._session("visitor-fixture","session-foreign-fixture")
        server=HTTPServer(("127.0.0.1",0),type("ChainHTTPHandler",(interface.InterfaceHandler,),{"application":app}))
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join,2)
        self.addCleanup(server.shutdown)
        base=f"http://127.0.0.1:{server.server_port}"
        opener=build_opener(ProxyHandler({}))
        def post(path,session):
            data=json.dumps({"prompt":self.command,"session_id":session}).encode()
            with opener.open(Request(base+path,data,{"Content-Type":"application/json"}),timeout=5) as res:
                return json.load(res)
        before=self.snapshot()
        for n in range(5):
            session=f"chain-session-{n:02}"
            self.assertIsNone(post("/panel",session)["text"])
            reply=post("/chat",session)
            self.assertEqual(reply["decision"]["action"],"completed")
            self.assertTrue(reply["private_turn"])
        for path in ("/panel","/chat"):
            with self.assertRaises(HTTPError) as error:
                post(path,"session-foreign-fixture")
            self.assertEqual(error.exception.code,400)
        self.assertEqual(self.snapshot(),before)

    def test_verifier_detects_semantic_changes_and_no_fallback_for_data(self):
        self.assertFalse(chain._verified("alphabetical",("a","A","b"),("A","a","b")))
        self.assertFalse(chain._verified("unique",("a","a","b"),("b","a")))
        self.assertFalse(chain._verified("reverse",("a","b"),("a","b")))
        self.assertFalse(chain._verified("numbered",("a","b"),"1. a\n1. b"))
        self.assertEqual(chain._split("A\nB\nA"),("A","B","A"))
        self.assertFalse(chain.invocation("What do chain skills mean?"))
        with patch.object(chain,"_primary",side_effect=AssertionError("Sensitive content must not run")):
            result=self.ask("Chain skills Indigo register > Reverse roster: password: sample-secret")
            self.assertNotIn("sample-secret",result["text"])

    def test_fresh_fault_position_matrix(self):
        # Each fixture forces one wrong primary result at a different
        # dependency step. Every recovery must equal the healthy output,
        # with exactly one alternate and no re-execution of earlier work.
        operators=("unique","alphabetical","numbered","reverse","bullets")
        healthy=self.ask()["text"].partition("\n\n")[2]
        actual=chain._primary
        for index,op in enumerate(operators):
            with self.subTest(op=op):
                calls=[]
                def bad_at_position(current,items):
                    calls.append(current)
                    return None if len(calls)==index+1 else actual(current,items)
                with patch.object(chain,"_primary",side_effect=bad_at_position), \
                     patch.object(chain,"_alternate",wraps=chain._alternate) as alternate:
                    reply=self.ask()
                self.assertEqual(reply["text"].partition("\n\n")[2],healthy)
                self.assertEqual(tuple(calls),operators)
                self.assertEqual(reply["decision"]["recovered"],1)
                self.assertEqual(alternate.call_count,1)
                calls=[]
                with patch.object(chain,"_primary",side_effect=bad_at_position), \
                     patch.object(chain,"_alternate",return_value=None):
                    reply=self.ask()
                self.assertEqual(reply["decision"]["action"],"blocked")
                self.assertEqual(reply["decision"]["steps"],index)
                self.assertEqual(tuple(calls),operators[:index+1])
                self.assertNotIn(healthy,reply["text"])

    def test_independently_authored_list_matrix(self):
        cases=(
            ("zulu, Alpha, zulu, alpha","- zulu\n- alpha\n- Alpha"),
            ("pear; apple; pear; BANANA","- pear\n- BANANA\n- apple"),
            ("b\na\nb\nA","- b\n- A\n- a"),
            ("solo","- solo"),
            ("élan, ÉLAN, Beta, äpple, Beta","- ÉLAN\n- élan\n- äpple\n- Beta"),
            ("red, red, red","- red"),
        )
        for payload,expected in cases:
            with self.subTest(payload=payload):
                reply=self.ask("Chain skills Indigo register > Reverse roster: "+payload)
                self.assertEqual(reply["text"].partition("\n\n")[2],expected)
                self.assertEqual(reply["decision"]["recovered"],0)
