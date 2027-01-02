"""Temporary goal-driven skill composition and explicitly reviewed abstract memory."""
from pathlib import Path
import hashlib
import json
import unittest
from unittest.mock import patch
from http.server import HTTPServer
import threading
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError

from mochi.governance import Registry
from mochi import pathways
from mochi_model import infinity_pathways as path, infinity_skill_chain as chain, interface
import test_approved_list_skills as fixture


class PathwayTests(unittest.TestCase):
    goal="deduplicate; alphabetize; numbered"
    prompt="Remix skills: "+goal+" | Zebra, Apple, Zebra, apple"

    def setUp(self):
        self.h=fixture.ApprovedListSkillTests("test_practice_and_exact_approval_after_restart")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.h.approve("clean entries",["remove exact duplicates from this list","format this list as bullet points"])
        self.h.approve("ordered entries",["sort this list alphabetically","format this list as a numbered list"])
        self.h.approve("wrong direction",["sort this list in reverse alphabetical order","format this list as a numbered list"])

    def ask(self,prompt=None):return self.h.ask(prompt or self.prompt)

    def records(self,status=None):
        return Registry(self.h.store).items("mochi-local","pathway",status)

    def snapshot(self):
        return {p.relative_to(self.h.tmp.name):(hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)
                for p in Path(self.h.tmp.name).rglob("*") if p.is_file()}

    def retain(self):
        r=self.ask("Retain pathway: "+self.goal)
        self.assertEqual(r["decision"]["action"],"proposed",r)
        rows=self.records("proposed")
        self.assertEqual(len(rows),1)
        return rows[0]

    def test_auto_remix_and_no_write(self):
        before=self.snapshot()
        r=self.ask()
        self.assertEqual(r["decision"]["action"],"completed")
        self.assertEqual(r["decision"]["selected"],2)
        self.assertIn("clean entries → ordered entries",r["text"])
        self.assertTrue(r["text"].endswith("1. Apple\n2. apple\n3. Zebra"))
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(self.records(),[])
        natural=self.ask("Remix skills: remove exact duplicates from this list; sort this list alphabetically; format this list as a numbered list | Plum, pear, Plum")
        self.assertTrue(natural["text"].endswith("1. pear\n2. Plum"))
        self.assertEqual(self.snapshot(),before)

    def test_cheapest_complete_skill_and_no_unrequested_effect(self):
        self.h.approve("one sufficient",["remove exact duplicates from this list","sort this list alphabetically","format this list as a numbered list"])
        r=self.ask()
        self.assertEqual(r["decision"]["selected"],1)
        self.assertIn("one sufficient approved skill",r["text"])
        self.assertEqual(r["text"].split("\n\n")[-1],"1. Apple\n2. apple\n3. Zebra")
        # Without a matching exact effect order, don't sneak in another action.
        before=self.snapshot()
        r=self.ask("Remix skills: reverse order; alphabetize; numbered | pear, plum")
        self.assertEqual(r["decision"]["action"],"blocked")
        self.assertEqual(self.snapshot(),before)

    def test_large_valid_input_preserves_result_when_one_skill_is_sufficient(self):
        items=[f"item-{i:02d}-"+"x"*31 for i in range(39,-1,-1)]
        payload=",".join(items)
        self.assertEqual((len(payload),len(items)),(1599,40))
        expected="\n".join(f"{i}. {item}" for i,item in enumerate(sorted(items),1))
        prompt="Remix skills: "+self.goal+" | "+payload
        before=self.snapshot()
        two=self.ask(prompt)
        self.assertEqual((two["decision"]["action"],two["decision"]["selected"]),("completed",2))
        self.assertEqual(two["text"].split("\n\n")[-1],expected)
        self.assertEqual(self.snapshot(),before)
        self.h.approve("one sufficient",["remove exact duplicates from this list","sort this list alphabetically","format this list as a numbered list"])
        before=self.snapshot()
        direct=self.ask("Use skill one sufficient: "+payload)
        self.assertEqual(direct["decision"]["action"],"completed")
        self.assertEqual(direct["text"],expected)
        one=self.ask(prompt)
        self.assertEqual((one["decision"]["action"],one["decision"]["selected"]),("completed",1))
        self.assertEqual(one["text"].split("\n\n")[-1],expected)
        # Exact 1600-character payload without command separator whitespace.
        at_limit=payload+"x"
        expected_at_limit="\n".join(f"{i}. {item}" for i,item in enumerate(sorted(at_limit.split(",")),1))
        self.assertEqual(self.ask("Use skill one sufficient:"+at_limit)["text"],expected_at_limit)
        self.assertEqual(self.ask("Remix skills: "+self.goal+" |"+at_limit)["text"].split("\n\n")[-1],expected_at_limit)
        # Still block oversized literals/items, excessive count, mixed delimiters.
        for bad in (payload+"xx",",".join(str(i) for i in range(41)),"a"*161,payload.replace(",",";",1)):
            for request in ("Use skill one sufficient:"+bad,"Remix skills: "+self.goal+" |"+bad):
                self.assertNotEqual(self.ask(request)["decision"]["action"],"completed")
        self.assertEqual(self.snapshot(),before)

    def test_pathway_review_only_abstract_data_restart_and_rebuild(self):
        self.ask("Remix skills: "+self.goal+" | unique-owner-sample, apple, unique-owner-sample")
        record=self.retain()
        self.assertEqual(record["data"],pathways.data_for(("unique","alphabetical","numbered")))
        raw=Path(self.h.store.path).with_name("learning.json").read_text()
        self.assertNotIn("unique-owner-sample",raw)
        encoded=json.dumps(record)
        self.assertNotIn("clean entries",encoded)
        self.assertNotIn("ordered entries",encoded)
        self.assertNotIn("pear",encoded)
        self.assertEqual(self.ask("Use pathway "+record["id"]+": a,b")["decision"]["action"],"blocked")
        review=self.h.command("review")
        self.assertIn("Abstract effects only",review)
        self.assertEqual(self.h.command("approve review "+record["id"]),"Approved.")
        self.h.reset()
        self.assertIn(record["id"],self.ask("pathways")["text"])
        r=self.ask("Use pathway "+record["id"]+": pear, apple, pear")
        self.assertEqual(r["decision"]["action"],"completed")
        self.assertIn("Reviewed pathway rebuilt",r["text"])
        self.assertTrue(r["text"].endswith("1. apple\n2. pear"))
        # Retire the original skill; the memory must not grant execution.
        self.h.command("retire skill clean entries")
        self.assertEqual(self.ask("Use pathway "+record["id"]+": a,b")["decision"]["action"],"blocked")
        # A different current approved skill with the same effect rebuilds it.
        self.h.approve("replacement",["remove exact duplicates from this list","join this list with commas"])
        r=self.ask("Use pathway "+record["id"]+": pear, apple, pear")
        self.assertIn("replacement → ordered entries",r["text"])
        self.assertTrue(r["text"].endswith("1. apple\n2. pear"))
        self.assertEqual(self.records("approved")[0]["data"],record["data"])
        self.assertEqual(self.ask("Retire pathway "+record["id"])["decision"]["action"],"retired")
        self.assertEqual(self.ask("Use pathway "+record["id"]+": a,b")["decision"]["action"],"blocked")

    def test_failure_never_proposes_and_no_duplicate(self):
        with patch.object(chain,"_primary",return_value=None),patch.object(chain,"_alternate",return_value=None):
            self.assertEqual(self.ask("Retain pathway: "+self.goal)["decision"]["action"],"blocked")
        self.assertEqual(self.records(),[])
        self.retain()
        before=self.snapshot()
        self.assertEqual(self.ask("Retain pathway: "+self.goal)["decision"]["action"],"unchanged")
        self.assertEqual(self.snapshot(),before)

    def test_approval_and_strict_scope_blocks_tampered_records(self):
        bad=Registry(self.h.store).propose("mochi-local","pathway",
            {**pathways.data_for(("unique","alphabetical","numbered")),"code":"not permitted"},
            by="owner",why="fixture",key="tamper")
        with self.assertRaises(PermissionError):
            self.h.app.decide_review_item("mochi-local","registry/"+bad["id"],"approve",
                reason="test",operator_authorized=True)
        with patch.object(path,"_available",side_effect=AssertionError("No foreign access")):
            self.assertEqual(path.handle(self.h.app,"visitor",self.prompt)["status"],"blocked")
            with patch.object(self.h.app.runtime,"require_operator_sessions",True):
                self.assertEqual(path.handle(self.h.app,"mochi-local",self.prompt)["status"],"blocked")

    def test_actual_http_paths_and_safe_payload(self):
        app=self.h.app
        app._session("visitor-fixture","session-foreign-fixture")
        server=HTTPServer(("127.0.0.1",0),type("PathHTTPHandler",(interface.InterfaceHandler,),{"application":app}))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(thread.join,2);self.addCleanup(server.shutdown)
        opener=build_opener(ProxyHandler({}))
        base=f"http://127.0.0.1:{server.server_port}"
        def post(p,session):
            with opener.open(Request(base+p,json.dumps({"prompt":self.prompt,"session_id":session}).encode(),
                                     {"Content-Type":"application/json"}),timeout=5) as res:return json.load(res)
        before=self.snapshot()
        self.assertIsNone(post("/panel","pathway-test-session")["text"])
        r=post("/chat","pathway-test-session")
        self.assertEqual(r["decision"]["action"],"completed")
        self.assertTrue(r["private_turn"])
        for p in ("/panel","/chat"):
            with self.assertRaises(HTTPError) as error:post(p,"session-foreign-fixture")
            self.assertEqual(error.exception.code,400)
        self.assertEqual(self.snapshot(),before)
        self.assertNotIn("sample-secret",self.ask("Remix skills: "+self.goal+" | password: sample-secret")["text"])

    def test_selection_is_bounded_and_preserves_order(self):
        options=path._available(self.h.app,"mochi-local")
        self.assertEqual(tuple(s.name for s in path._choose(("unique","alphabetical","numbered"),options)),
                         ("clean entries","ordered entries"))
        self.assertIsNone(path._choose(("alphabetical","unique","numbered"),options)) # wrong final format
        self.assertIsNone(path._choose(("unique","alphabetical_desc","bullets"),options))
        with patch.object(chain,"_resolve",side_effect=PermissionError("stale")):
            self.assertEqual(self.ask()["decision"]["action"],"blocked")

    def test_selective_snapshot_matches_full_selection_matrix(self):
        from itertools import product
        from mochi import skills
        # Fresh combinations and irrelevant approved procedures, not a
        # training dataset. Compare the full snapshot selector with the
        # selective snapshot on identical immutable current skill records.
        self.h.approve("reverse list",["reverse the order","format this list as bullet points"])
        self.h.approve("sort descending",["sort this list in reverse alphabetical order","join this list with commas"])
        self.h.approve("unique and reverse",["remove exact duplicates from this list","reverse the order","format this list as a numbered list"])
        self.h.approve("two-stage sort",["sort this list alphabetically","remove exact duplicates from this list","join this list with commas"])
        options=path._available(self.h.app,"mochi-local")
        operations=("unique","alphabetical","alphabetical_desc","reverse")
        checked=0
        for n in (2,3,4):
            for effects in product(operations,repeat=n):
                for output in ("numbered","bullets","commas"):
                    goal=effects+(output,)
                    actual=path._choose(goal,path._available(self.h.app,"mochi-local",goal))
                    expected=path._choose(goal,options)
                    self.assertEqual(actual,expected,goal)
                    checked+=1
        self.assertEqual(checked,1008)
        with patch.object(skills,"support_status",wraps=skills.support_status) as checks:
            selected=path._available(self.h.app,"mochi-local",("unique","alphabetical","numbered"))
            checked_names=[call.args[2]["data"]["name"] for call in checks.call_args_list]
        self.assertNotIn("reverse list",checked_names)
        self.assertNotIn("wrong direction",checked_names)
        self.assertTrue(path._choose(("unique","alphabetical","numbered"),selected))

    def test_snapshot_never_grants_ambiguous_or_stale_authority(self):
        registry=Registry(self.h.store)
        original=next(r for r in registry.items("mochi-local","skill","approved") if r["data"]["name"]=="clean entries")
        second=registry.propose("mochi-local","skill",{**original["data"],"name":"CLEAN ENTRIES","version":2},
                                by="owner",why="synthetic duplicated current version",key="ambiguous snapshot fixture")
        registry.set_status("mochi-local",second["id"],"approved")
        with patch.object(chain,"_primary",side_effect=AssertionError("No ambiguous execution")):
            self.assertEqual(self.ask()["decision"]["action"],"blocked")
        registry.set_status("mochi-local",second["id"],"retired")
        old=path._available
        def changed(*args,**kwargs):
            options=old(*args,**kwargs)
            self.h.command("retire skill clean entries")
            return options
        with patch.object(path,"_available",side_effect=changed), \
             patch.object(chain,"_primary",side_effect=AssertionError("Stale approval cannot run")):
            self.assertEqual(self.ask()["decision"]["action"],"blocked")
