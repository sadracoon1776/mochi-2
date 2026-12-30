"""Event-driven report rehabilitation, independent from ordinary chat proofs."""
import re
import unittest
from unittest.mock import patch

import test_reviewed_chat_reasoning as fixture
from mochi_model import deferred_recall


class DeferredReportTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.owner="mochi-local"

    def records(self):
        return deferred_recall._report_records(self.h.app,self.owner)["reports"]

    def park(self, text="Oh that kid got hit by a bus."):
        result=self.h.ask(text)["text"]
        self.assertIn("unverified",result)
        return re.search(r"Parked report ([a-f0-9]{12})",result)[1]

    def test_anonymous_report_parks_then_reopens_after_a_month_without_assuming_truth(self):
        memory=self.h.app.runtime.memory.records_for_agent(self.owner)
        with patch.object(deferred_recall,"utc_now",return_value="2026-12-30T19:00:00+00:00"):
            ident=self.park()
        initial=self.records()[0]["initial"]
        self.assertIn("context and outcome are unknown",initial)
        self.assertEqual(self.records()[0]["history"][-1]["state"],"parked")
        self.h.start_app()
        with patch.object(deferred_recall,"utc_now",return_value="2027-01-30T19:00:00+00:00"):
            reply=self.h.ask("We found out what happened to that boy, it was just a story after all, and nobody got hurt.")["text"]
            self.assertIn(ident,reply)
            self.assertIn("won't guess",reply)
            self.assertEqual(self.records()[0]["history"][-1]["state"],"parked")
            update=self.h.ask(f"Update report {ident}: fictional because it was a story and nobody got hurt")["text"]
            self.assertIn("not independent verification",update)
            self.assertIn("owner_clarified",update)
        self.assertEqual(self.records()[0]["initial"],initial)
        self.assertEqual(self.records()[0]["history"][-1]["kind"],"fictional")
        self.assertEqual(self.h.app.runtime.memory.records_for_agent(self.owner),memory)

    def test_keyword_relevance_only_recommends_and_does_not_touch_infinity_chess(self):
        ident=self.park()
        before=deferred_recall._report_path(self.h.app,self.owner).read_bytes()
        result=self.h.ask("What happened to the boy after the bus collision?")
        self.assertEqual(result["deferred_report_candidates"][0]["id"],ident)
        self.assertEqual(result["deferred_report_candidates"][0]["authority"],"none")
        self.assertEqual(deferred_recall._report_path(self.h.app,self.owner).read_bytes(),before)
        self.assertFalse(deferred_recall.report_candidates(self.h.app,self.owner,"Tell me about trees and gardens"))
        ordinary=self.h.ask("The bus ticket is inside the box. The box is inside the cabinet. Where is the bus ticket?")
        self.assertEqual(ordinary["reasoning"]["status"],"supported")
        self.assertEqual(deferred_recall._report_path(self.h.app,self.owner).read_bytes(),before)

    def test_exact_reviewed_sources_support_conflict_and_retraction(self):
        ident=self.park()
        initial=self.records()[0]["initial"]
        source="https://fixture.example/fiction"
        statement=f"Report {ident} is fictional."
        self.h.admit(statement,source)
        notice=deferred_recall.source_update(self.h.app,self.owner,statement)
        self.assertIn("supported_reference",notice)
        self.assertIn("not proof of truth",notice)
        other=f"Report {ident} is a real incident."
        self.h.admit(other,"https://other.example/real")
        report=self.h.ask(f"Recheck report {ident}")["text"]
        self.assertIn("conflicting_reference",report)
        self.assertIn("will not choose",report)
        # Both previously reviewed versions become stale.
        self.h.app.knowledge_ledger.ingest(source_url=source,content="Revised source needs review.")
        self.h.app.knowledge_ledger.ingest(source_url="https://other.example/real",content="Revised report needs review.")
        report=self.h.ask(f"Recheck report {ident}")["text"]
        self.assertIn("reference_missing",report)
        self.assertEqual(self.records()[0]["initial"],initial)

    def test_user_clarification_does_not_override_reviewed_conflict(self):
        ident=self.park()
        self.h.admit(f"Report {ident} is a real incident.","https://fixture.example/incident")
        response=self.h.ask(f"Update report {ident}: fictional because it was a story")["text"]
        self.assertIn("conflicting_reference",response)
        self.assertIn("Owner-reported classification: fictional",response)
        self.assertEqual(self.records()[0]["owner_classification"]["kind"],"fictional")

    def test_generic_classification_words_and_numbered_labels_do_not_cross_activate(self):
        first=self.park("Park report: silver compass 01 = Report of a fictional silver compass.")
        second=self.park("Park report: silver compass 02 = Another fictional silver compass report.")
        path=deferred_recall._report_path(self.h.app,self.owner)
        before=path.read_bytes()
        unrelated=self.h.ask("Could you explain a fictional orchid color 01?")
        self.assertFalse(unrelated.get("deferred_report_candidates"))
        candidates=deferred_recall.report_candidates(self.h.app,self.owner,"What happened to silver compass 02?")
        self.assertEqual([row["id"] for row in candidates],[second])
        self.assertNotEqual(first,second)
        self.assertEqual(path.read_bytes(),before)

    def test_synonyms_preserve_subtype_and_unrelated_context(self):
        bus=self.park("Park report: child school bus collision = A child was reportedly struck by a school bus.")
        car=self.park("Park report: child automobile collision = A child was reportedly struck by a car.")
        truck=self.park("Park report: truck highway collision = A truck was involved in a crash.")
        for query, expected in (("What happened to the kid struck by a bus?",bus),
                                ("Was the boy hit by an automobile?",car),
                                ("What happened with the lorry crash?",truck)):
            self.assertEqual([r["id"] for r in deferred_recall.report_candidates(self.h.app,self.owner,query)],[expected])
        for query in ("The child wrote a story about a dragon.", "What about a girl's school homework?",
                      "Actually the bus timetable changed.", "The car battery needs charging."):
            self.assertFalse(deferred_recall.report_candidates(self.h.app,self.owner,query),query)

    def test_polysemous_words_and_unqualified_draft_do_not_make_report_candidates(self):
        river=self.park("Park report: river bank erosion = A river bank was eroding.")
        bus=self.park("Park report: child bus collision = A child was reportedly struck by a bus.")
        truck=self.park("Park report: truck collision = A truck was involved in a crash.")
        self.park("Park report: window cold draft = A cold draft from the window.")
        self.park("Park report: written letter draft = A letter draft was prepared.")
        for query in ("Bank of fog rolled across the river.", "Draft a report about a cold drink.",
                      "Why would the window letter be a draft?"):
            self.assertFalse(deferred_recall.report_candidates(self.h.app,self.owner,query),query)
        self.assertEqual([r["id"] for r in deferred_recall.report_candidates(self.h.app,self.owner,
                         "Was the youngster involved in a motorcoach collision?")],[bus])
        self.assertNotEqual(bus,truck)
        self.assertEqual([r["id"] for r in deferred_recall.report_candidates(self.h.app,self.owner,
                         "Did the riverbank suffer erosion?")],[river])

    def test_candidate_ties_are_ordered_by_context_not_random_ids(self):
        from types import SimpleNamespace
        labels=("zinc bus collision","cedar bus collision","amber bus collision","olive bus collision","maple bus collision")
        with patch.object(deferred_recall,"uuid4",side_effect=[
                SimpleNamespace(hex=f"{i:012x}"+"0"*20) for i in range(5)]):
            for label in labels:
                self.park("Park report: "+label+" = A bus collision was reported.")
        first=deferred_recall.report_candidates(self.h.app,self.owner,"What happened in the bus collision?")
        self.assertEqual([row["label"] for row in first],sorted(labels)[:3])
        self.assertTrue(all(row["total_matches"]==5 and row["additional_matches"]==2 for row in first))
        self.h.start_app()
        again=deferred_recall.report_candidates(self.h.app,self.owner,"What happened in the bus collision?")
        self.assertEqual(first,again)

    def test_unrelated_event_and_quoted_metalinguistic_example_do_not_merge(self):
        first=self.park()
        second=self.park("A person was hit by a car.")
        self.assertNotEqual(first,second)
        self.h.ask("What if someone said that kid got hit by a bus?")
        self.assertEqual(len(self.records()),2)
        before=deferred_recall._report_path(self.h.app,self.owner).read_bytes()
        self.assertIn("No exact",self.h.ask("Update report 000000000000: fictional")["text"])
        self.assertEqual(deferred_recall._report_path(self.h.app,self.owner).read_bytes(),before)
        self.assertFalse(deferred_recall.report_candidates(self.h.app,"visitor","child struck by bus"))
        self.assertIn("authorized",deferred_recall.handle(self.h.app,"visitor","Deferred reports"))

if __name__=="__main__":
    unittest.main()
