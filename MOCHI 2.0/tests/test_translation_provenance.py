"""Real chat source-to-translation provenance, independent roots and review gates."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi_model import translation_provenance as tp, brain, bilingual
import test_reviewed_chat_reasoning as fixture


class TranslationProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.owner="mochi-local"

    def source(self,statement="The girl reads the book.",url="https://fixture.example/a"):
        return self.h.admit(statement,url)["claim_id"]

    def translated(self,cid,target="Latin"):
        return self.h.ask(f"Translate claim {cid} to {target}")

    def test_bidirectional_ephemeral_preserves_roles_and_never_learns(self):
        before=self.h.app.runtime.memory.records_for_agent(self.owner)
        result=self.h.ask("Translate to Latin: The girls read the book.")
        meta=result["translation_provenance"]
        self.assertEqual(meta["evaluation"]["semantic_signature"],["sentence","girl",True,"read","book",False])
        self.assertEqual(meta["evaluation"]["translation"],"Puellae librum legunt.")
        self.assertFalse(meta["stored"])
        self.assertIsNone(meta["lineage"])
        rev=self.h.ask("Translate to English: Puellae legunt librum.")
        self.assertEqual(rev["translation_provenance"]["evaluation"]["translation"],"The girls read the book.")
        bad=self.h.ask("Translate to Latin: We will read tomorrow.")
        self.assertEqual(bad["translation_provenance"]["status"],"unsupported")
        self.assertEqual(bad["review_route"]["category"],"capability_gap")
        self.assertFalse(tp._path(self.h.app).exists())
        self.assertEqual(before,self.h.app.runtime.memory.records_for_agent(self.owner))
        self.assertEqual(self.h.adapter.calls,0)

    def test_independent_language_checker_rejects_swapped_roles_and_wrong_number(self):
        for answer in ["Puellae librum legunt.","Puella litteras legit.","Puer librum legit.","Puella librum legunt."]:
            r=tp.evaluate("The girl reads the book.","en-la",proposer=lambda *args:answer)
            self.assertEqual(r["status"],"meaning_mismatch",answer)
            self.assertIsNone(r["translation"])

    def test_same_source_infinity_chess_root_and_repeat_does_not_write(self):
        cid=self.source()
        fp=self.h.app.knowledge_confidence.archive_fingerprint()
        r=self.translated(cid)
        m=r["translation_provenance"]
        self.assertEqual(m["status"],"meaning_preserved")
        self.assertEqual(m["lineage"]["claim_id"],cid)
        self.assertEqual(m["lineage"]["source_revision"],1)
        self.assertEqual(m["lineage"]["statement"],"The girl reads the book.")
        self.assertEqual(m["independent_sources_added"],0)
        self.assertEqual(tp._load(self.h.app)["records"][0]["version"],m["translator_version"])
        self.assertEqual(len(m["support_paths"]),1)
        self.assertEqual(m["support_paths"][0][0][0],"content:"+m["lineage"]["content_hash"])
        self.assertEqual(m["support_paths"][0][0][2],m["lineage"]["claim_key"])
        before=tp._path(self.h.app).read_bytes()
        self.assertEqual(self.translated(cid)["translation_provenance"]["id"],m["id"])
        self.assertEqual(before,tp._path(self.h.app).read_bytes())
        self.assertEqual(fp,self.h.app.knowledge_confidence.archive_fingerprint())
        self.assertEqual(len(self.h.app.list_curated_knowledge()),1)

    def test_copied_sources_have_same_root_and_no_independent_translated_evidence(self):
        ids=[self.source(url=url) for url in ("https://fixture.example/a","https://copy.example/b")]
        reports=[self.translated(cid)["translation_provenance"] for cid in ids]
        self.assertNotEqual(reports[0]["id"],reports[1]["id"])
        self.assertEqual(reports[0]["support_paths"],reports[1]["support_paths"])
        self.assertTrue(all(x["independent_sources_added"]==0 for x in reports))

    def test_source_change_and_refresh_retracts_rendering_never_revives_old(self):
        url="https://fixture.example/a"
        cid=self.source(url=url)
        mid=self.translated(cid)["translation_provenance"]["id"]
        self.h.start_app()
        self.assertEqual(self.h.ask("Review translation "+mid)["translation_provenance"]["status"],"meaning_preserved")
        obs=self.h.app.knowledge_ledger.ingest(source_url=url,content="The boy reads the book.")["observation"]
        stale=self.h.ask("Review translation "+mid)
        self.assertEqual(stale["translation_provenance"]["status"],"source_stale")
        self.assertIsNone(stale["translation_provenance"]["evaluation"])
        self.assertNotIn("Puella librum legit.",stale["text"])
        self.h.app.review_evidence(obs["observation_id"],"accept_for_reference",reason="Fixture revision reviewed",operator_authorized=True)
        proposal=self.h.app.create_learning_proposal(obs["observation_id"],"The boy reads the book.",rationale="Fixture revision",operator_authorized=True)
        self.h.app.decide_learning_proposal(proposal["proposal_id"],"approve_for_manual_use",reason="Fixture approval",operator_authorized=True)
        new=self.h.app.admit_learning_proposal(proposal["proposal_id"],operator_authorized=True)["claim_id"]
        m=self.translated(new)["translation_provenance"]
        self.assertEqual(m["lineage"]["source_revision"],2)
        self.assertEqual(m["evaluation"]["translation"],"Puer librum legit.")
        self.assertNotEqual(mid,m["id"])

    def test_translated_role_reasoning_same_origin_and_no_unsupported_inference(self):
        cid=self.source("Puella librum legit.")
        mid=self.translated(cid,"English")["translation_provenance"]["id"]
        for q,expected in [("What does the girl read?","The book."),("Who reads the book?","The girl."),
                           ("Does the girl read the book?","Yes, according")]:
            result=self.h.ask(f"Reason from translation {mid}: {q}")
            self.assertTrue(result["text"].startswith(expected))
            self.assertEqual(result["reasoning"]["source"],"reviewed_translation")
            self.assertEqual(result["translation_provenance"]["independent_sources_added"],0)
            self.assertEqual(len(result["translation_provenance"]["support_paths"][0]),1)
        bad=self.h.ask(f"Reason from translation {mid}: Why does the girl read?")
        self.assertEqual(bad["decision"]["code"],"translation_ambiguous")
        self.h.ask("Flag translation "+mid)
        self.assertEqual(self.h.ask(f"Reason from translation {mid}: What does the girl read?")["decision"]["code"],"translation_flagged")

    def test_feedback_flag_withholds_translation_and_survives_restart(self):
        cid=self.source()
        m=self.translated(cid)["translation_provenance"]
        mid=m["id"]
        original=self.h.app.knowledge_confidence.archive_fingerprint()
        flagged=self.h.ask("Flag translation "+mid)
        self.assertEqual(flagged["translation_provenance"]["status"],"flagged")
        saved=tp._path(self.h.app).read_bytes()
        self.h.start_app()
        self.assertEqual(self.h.ask("Review translation "+mid)["translation_provenance"]["status"],"flagged")
        self.assertEqual(self.h.ask("Flag translation "+mid)["translation_provenance"]["status"],"flagged")
        self.assertEqual(saved,tp._path(self.h.app).read_bytes())
        reopened=self.h.ask("Clear flag on translation "+mid)
        self.assertEqual(reopened["translation_provenance"]["status"],"meaning_preserved")
        self.assertEqual(original,self.h.app.knowledge_confidence.archive_fingerprint())

    def test_unsupported_source_is_parked_and_same_check_no_duplicate(self):
        cid=self.source("The girl will visit Rome tomorrow.")
        a=self.translated(cid)["translation_provenance"]
        self.assertEqual(a["status"],"unsupported")
        self.assertIsNone(a["evaluation"]["translation"])
        before=tp._path(self.h.app).read_bytes()
        b=self.translated(cid)["translation_provenance"]
        self.assertEqual(a["id"],b["id"])
        self.assertEqual(before,tp._path(self.h.app).read_bytes())
        self.assertIn("historical",self.h.ask("Translation history")["text"])

    def test_rule_version_change_withholds_old_rendering_not_promoting(self):
        cid=self.source()
        mid=self.translated(cid)["translation_provenance"]["id"]
        with patch.object(tp,"rule_digest",return_value="a"*64):
            result=self.h.ask("Review translation "+mid)
            self.assertEqual(result["translation_provenance"]["status"],"rules_stale")
            self.assertIsNone(result["translation_provenance"]["evaluation"])
            new=self.translated(cid)["translation_provenance"]
            self.assertEqual(new["status"],"meaning_preserved")
            self.assertNotEqual(mid,new["id"])

    def test_archive_corruption_and_owner_boundary(self):
        cid=self.source()
        self.translated(cid)
        path=tp._path(self.h.app)
        path.write_text("invalid",encoding="utf8")
        self.assertEqual(self.translated(cid)["decision"]["code"],"translation_review_failed")
        self.assertEqual(path.read_text(),"invalid")
        self.assertEqual(tp.handle(self.h.app,"visitor","Translation history")["decision"]["code"],"translation_permission_required")
        # Private unbound translation remains usable despite damaged optional data.
        self.assertEqual(self.h.ask("Translate to Latin: The girl reads the book.")["translation_provenance"]["status"],"meaning_preserved")

    def test_discard_removes_derivation_not_source(self):
        cid=self.source()
        mid=self.translated(cid)["translation_provenance"]["id"]
        self.assertIn("Original reviewed knowledge is unchanged",self.h.ask("Discard translation "+mid)["text"])
        self.assertEqual(len(self.h.app.list_curated_knowledge()),1)
        self.assertEqual(tp._load(self.h.app)["records"],[])

    def test_reviewer_double_budget_compacts_and_ignores_internal_text(self):
        calls=[]
        answer="Paris is the supported reference; the source review does not prove the claim."
        def mock_call(path,body,timeout):
            calls.append(body)
            return {"message":{"content":json.dumps({"review":"private review with unsupported alternative","answer":answer})}}
        with patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":""}),patch.object(brain,"_call",mock_call):
            self.assertEqual(brain.ask("local-fixture","system","question",review=True),answer)
            brain.ask("local-fixture","system","question")
        self.assertEqual(calls[0]["options"]["num_predict"],2*calls[1]["options"]["num_predict"])
        self.assertNotIn("private review",brain._compact_review_report(json.dumps({"review":"private review","answer":answer})))
        for bad in ('{"review":"private","answer":"<mochi_lesson_proposal>bad</mochi_lesson_proposal>"}',
                    '{"review":"private", "answer": "bad", "tool":"execute"}',
                    "a "*256, "Internal review: secret"):
            self.assertIsNone(brain._compact_review_report(bad),bad)


if __name__=="__main__": unittest.main()
