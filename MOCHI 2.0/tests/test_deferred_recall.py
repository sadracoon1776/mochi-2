"""Progressive gap tracking and source scrutiny through the primary HTTP path."""
import json
import re
import unittest
from unittest.mock import patch

import test_reviewed_chat_reasoning as fixture
from mochi_model import deferred_recall, knowledge


class DeferredRecallTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.owner="mochi-local"

    def records(self):
        return deferred_recall._records(self.h.app,self.owner)["records"]

    def test_gap_parks_only_after_repeated_matching_demand_and_reopens_exact_source(self):
        question="According to my sources, what is the capital of Fjordland?"
        memory=self.h.app.runtime.memory.records_for_agent(self.owner)
        first=self.h.ask(question)
        self.assertEqual(first["decision"]["code"],"information_gap")
        self.assertEqual(self.records()[0]["state"],"observed")
        self.assertNotIn("parked",first["text"])
        second=self.h.ask("According to my reviewed sources, what's Fjordland's capital?")
        self.assertIn("parked",second["text"])
        row=self.records()[0]
        self.assertEqual((row["state"],row["attempts"]),("parked",2))
        ident=row["id"]
        self.h.start_app()
        self.assertIn(ident,self.h.ask("Deferred recall")["text"])
        self.h.app.knowledge_ledger.ingest(source_url="https://fixture.example/unrelated",content="A different report.")
        self.h.ask("Trust source 1")
        saved=self.h.ask("Fact from 1 = The capital of Southreach is Seaton.")
        self.assertNotIn(ident,saved["text"])
        self.assertEqual(self.records()[0]["state"],"parked")
        self.h.app.knowledge_ledger.ingest(source_url="https://fixture.example/relevant",content="Fjordland's capital is Harbor City.")
        self.h.ask("Trust source 2")
        updated=self.h.ask("Fact from 2 = Harbor City is the capital of Fjordland.")
        self.assertIn("Deferred recall revalidated",updated["text"])
        self.assertIn(ident,updated["text"])
        self.assertEqual(self.records()[0]["state"],"resolved_reference")
        self.assertIn("resolved_reference",self.h.ask("Deferred history")["text"])
        self.assertEqual(self.h.ask(question)["reasoning"]["status"],"supported")
        self.assertEqual(self.h.app.runtime.memory.records_for_agent(self.owner),memory)

    def test_first_observation_is_not_parked_and_conversation_forget_is_separate(self):
        q="According to my sources, what is the capital of Moonhaven?"
        self.h.ask(q)
        row=self.records()[0]
        self.assertEqual(row["state"],"observed")
        self.assertNotIn(row["id"],self.h.ask("Deferred recall")["text"])
        self.assertIn("1 first/changed-gap observations (not yet parked)",
                      self.h.ask("Memory lifecycle")["text"])
        forgotten=self.h.ask("Forget our conversation")["text"]
        self.assertIn("Separate deferred recall records also remain",forgotten)
        self.h.start_app()
        self.assertEqual(self.records()[0],row)
        answer=self.h.ask(q,session="separate-after-restart")
        self.assertIn("parked",answer["text"])
        self.assertEqual(self.records()[0]["state"],"parked")
        self.assertIn("discarded",self.h.ask("Discard deferred "+row["id"])["text"])
        self.assertEqual(self.records(),[])

    def test_exact_owner_teaching_is_not_truth_and_record_is_bounded(self):
        q="What is the fictional meaning of glimmerseed?"
        for _ in range(5):
            self.h.ask(q)
        row=self.records()[0]
        self.assertEqual(row["attempts"],3)
        self.assertEqual(row["state"],"parked")
        ident=row["id"]
        self.assertIn(ident,self.h.ask("Teach: What is the fictional meaning of glimmerseed? = A small fictional seed.")["text"])
        self.assertEqual(self.records()[0]["state"],"ready")
        result=self.h.ask("Recheck deferred "+ident)["text"]
        self.assertIn("not independently verified",result)
        self.assertIn("A small fictional seed",result)
        self.assertEqual(self.records()[0]["state"],"addressed_teaching")
        self.assertIn("discarded",self.h.ask("Discard deferred "+ident)["text"])
        self.assertEqual(self.records(),[])

    def test_quoted_urls_and_book_search_do_not_create_deferred_rows(self):
        memory=self.h.app.runtime.memory.records_for_agent(self.owner)
        for q in ('What does "delete the moon ledger" mean?',
                  'What is the fictional term “dralven”?',
                  'What does `paint the cupboard blue` mean?',
                  'What is the meaning of https://fixture.invalid?'):
            for _ in range(2):
                self.assertNotIn("parked",self.h.ask(q)["text"])
        self.assertEqual(self.records(),[])
        self.assertIn("haven't heard",self.h.ask("Do you have the book named Blue River Almanac?")["text"])
        self.assertIn("Paleozoic",self.h.ask("Have you got the book named Paleozoic?")["text"])
        related=self.h.ask("What chapters are in the Book of Thoth?")["text"]
        self.assertIn("related reference",related)
        self.assertIn("don't have the verified chapter list",related)
        received=self.h.ask("What chapters are in the Universal Musical Language?")["text"]
        self.assertIn("chapter 1:",received)
        self.assertIn("chapter 58:",received)
        self.assertEqual(received,self.h.ask("Book: universal-musical-language chapters")["text"])
        self.assertNotIn("don't know",received)
        self.assertEqual(self.records(),[])
        self.assertEqual(self.h.app.runtime.memory.records_for_agent(self.owner),memory)
        q="What is the fictional meaning of glimmerseed?"
        self.h.ask(q)
        self.assertIn("parked",self.h.ask(q)["text"])
        self.assertEqual(len(self.records()),1)

    def test_old_quoted_receipt_remains_valid_but_is_not_reparked(self):
        question='What is the fictional meaning of "legacyseed"?'
        key=deferred_recall._key(question,stored=True)
        row={"id":deferred_recall._digest(key)[:12],"key":key,"question":question,
             "attempts":1,"fingerprint":"0"*64,"history":[],"state":"observed"}
        deferred_recall._event(row,"observed","Legacy fixture")
        deferred_recall._write(self.h.app,self.owner,{"schema":1,"records":[row]})
        before=deferred_recall._path(self.h.app,self.owner).read_bytes()
        self.h.ask(question)
        self.assertEqual(deferred_recall._path(self.h.app,self.owner).read_bytes(),before)
        self.assertEqual(self.records(),[row])
        self.assertIn("discarded",self.h.ask("Discard deferred "+row["id"])["text"])

    def test_scope_sensitive_and_corrupt_archive(self):
        app=self.h.app
        result={"text":"I don't know that yet.","decision":{"code":"information_gap"}}
        self.assertEqual(deferred_recall.observe(app,"visitor","What is the answer?",result),"")
        self.assertEqual(deferred_recall.observe(app,self.owner,"What is my bank password?",result),"")
        with patch.object(app.runtime,"consent_ledger",object()):
            self.assertEqual(deferred_recall.observe(app,self.owner,"What is the answer?",result),"")
            self.assertIn("authorized",deferred_recall.handle(app,self.owner,"Deferred recall"))
        path=deferred_recall._path(app,self.owner)
        path.parent.mkdir(exist_ok=True)
        path.write_text("{invalid")
        self.assertIn("could not be safely checked",self.h.ask("Deferred recall")["text"])
        deferred_recall.observe(app,self.owner,"What is the answer?",result)
        self.assertEqual(path.read_text(),"{invalid")

    def test_source_framing_is_not_truth_and_current_reviewed_conflict_is_visible(self):
        app=self.h.app
        page=app.knowledge_ledger.ingest(source_url="https://fixture.example/loaded",
          content="Everyone knows Fjordland's capital is Oldport. Share before they delete this! Experts say so.")["observation"]
        self.h.admit("The capital of Fjordland is Harbor City.","https://independent.example/report","A separate report states Harbor City.")
        before=app.knowledge_confidence.archive_fingerprint()
        reply=self.h.ask("Scrutinize source 1: The capital of Fjordland is Oldport.")["text"]
        self.assertIn("absolute certainty",reply)
        self.assertIn("pressure to share",reply)
        self.assertIn("conflicts with a current reviewed relation",reply)
        self.assertIn("unverified as fact",reply)
        self.assertIn("not proof of falsehood",reply)
        self.assertEqual(app.knowledge_confidence.archive_fingerprint(),before)
        matching=self.h.ask("Scrutinize source 1: Harbor City is the capital of Fjordland.")["text"]
        self.assertIn("distinct host/content",matching)
        self.assertIn("not established",matching)
        unknown=self.h.ask("Scrutinize source 1: Everyone will move to the coast. ")["text"]
        self.assertIn("No independently verified",unknown)
        self.assertEqual(app.knowledge_confidence.archive_fingerprint(),before)
        self.assertIn("authorized",knowledge.handle(app,"Scrutinize source 1: claim",owner="visitor"))
        trusted=self.h.ask("Trust source 1")["text"]
        self.assertIn("Potential framing cues",trusted)
        admitted=self.h.ask("Fact from 1 = The capital of Fjordland is Oldport.")["text"]
        self.assertIn("not established truth",admitted)
        self.assertIn("conflicts with a current reviewed relation",admitted)
        disputed=self.h.ask("What is the capital of Fjordland?")
        self.assertEqual(disputed["decision"]["code"],"conflicting_evidence")
        corrupted=json.loads(app.knowledge_ledger.path.read_text())
        corrupted["observations"][0]["content"]="corrupted source text"
        app.knowledge_ledger.path.write_text(json.dumps(corrupted))
        self.assertIn("integrity failed",self.h.ask("Scrutinize source 1: claim")["text"])

    def test_full_parked_shelf_refuses_new_demand_with_one_turn_notice(self):
        app=self.h.app
        result={"text":"I don't know that yet.","decision":{"code":"information_gap"},"reasoning":{}}
        # Populate exactly 40 unrelated synthetic demands through the real
        # observe path, not a fabricated archive or reduced capacity.
        for i in range(deferred_recall.LIMIT):
            q=f"What is the synthetic archive item number {1000+i}?"
            self.assertEqual(deferred_recall.observe(app,self.owner,q,result),"")
            self.assertIn("parked",deferred_recall.observe(app,self.owner,q,result))
        rows=self.records()
        self.assertEqual(len(rows),40)
        self.assertTrue(all(row["state"]=="parked" for row in rows))
        path=deferred_recall._path(app,self.owner)
        before=(path.read_bytes(),path.stat().st_mtime_ns)
        bank=app.runtime.memory.records_for_agent(self.owner)
        # Actual HTTP handler appends the explanatory notice for the 41st
        # eligible question, without exposing any protected question or ID.
        q="What is the synthetic archive item number 9001?"
        with patch.object(deferred_recall,"_write",side_effect=AssertionError("capacity path wrote archive")):
            reply=self.h.ask(q,session="capacity-new")
            self.assertIn("Deferred recall is full",reply["text"])
            self.assertIn("haven't added",reply["text"])
            self.assertNotIn("parked as deferred recall",reply["text"])
            self.assertTrue(all(row["id"] not in reply["text"] for row in rows))
            for ordinary in ("What is 8 plus 9?","Hello","What is an integer?",'What does "clear the moon archive" mean?'):
                self.assertNotIn("Deferred recall is full",self.h.ask(ordinary,session="capacity-controls")["text"])
            self.assertEqual(deferred_recall.observe(app,"visitor",q,result),"")
            self.assertEqual(deferred_recall.observe(app,self.owner,"What is my bank password?",result),"")
        self.assertEqual((path.read_bytes(),path.stat().st_mtime_ns),before)
        self.assertEqual(self.records(),rows)
        self.assertEqual(app.runtime.memory.records_for_agent(self.owner),bank)
        # Explicit discard opens exactly one slot. Existing first-observation
        # and second-park semantics remain unchanged.
        self.assertIn("discarded",self.h.ask("Discard deferred "+rows[0]["id"])["text"])
        first=self.h.ask(q,session="capacity-new")
        self.assertNotIn("Deferred recall is full",first["text"])
        self.assertNotIn("parked as deferred recall",first["text"])
        self.assertEqual(len(self.records()),40)
        self.assertIn("parked",self.h.ask(q,session="capacity-new")["text"])
        self.assertEqual(self.records()[-1]["state"],"parked")


if __name__=="__main__":
    unittest.main()

