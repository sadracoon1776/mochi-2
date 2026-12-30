"""Independent semantic reviewer and evidence-bound, replay-resistant outcomes."""
import json
import unittest
from unittest.mock import patch
import re

from mochi_model import distinction, deferred_recall
from mochi_model.model import pathway_routing as rewards
import test_reviewed_chat_reasoning as fixture
import test_task_memory_panel as task_fixture


class DistinctionRewardTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.owner="mochi-local"

    def test_contrastive_diagnostics_are_advisory_not_claims(self):
        before=self.h.app.runtime.memory.records_for_agent(self.owner)
        archive=self.h.app.knowledge_confidence.archive_fingerprint()
        for left,right,expected in (
            ("car","automobile","lexical_equivalent"),("bus","car","context_difference"),
            ("observation","inference","related_distinct"),("The door is open","The door is closed","incompatible_values"),
            ("the light is on","the light is not on","polarity_difference"),
            ("seven buttons","eight buttons","related_uncertain"),
            ("7 buttons","8 buttons","quantity_difference"),("2 + 3","2 - 3","operator_difference"),
            ("35.0 bolts","35 bolts","same_numeric_value"),("10 cm ribbon","100 mm ribbon","same_numeric_value"),
            ("10 cm ribbon","10 g ribbon","dimension_difference"),("chilly room","cold room","related_distinct"),
            ("the room is warm today","the room is warm yesterday","temporal_difference"),
            ("key opens lock","lock is opened by key","same_typed_demand"),
            ("key opens lock","lock opens key","role_direction_difference"),
            ("key opens lock","key unlocks lock","predicate_difference"),
            ("river bank erosion","bank savings rate","context_difference"),
            ("envelope seal","wax seal","related_uncertain"),
            ("hello","saturn","uncertain")):
            with self.subTest(left=left,right=right):
                result=self.h.ask(f"Distinguish: {left} | {right}")
                self.assertEqual(result["distinction"]["classification"],expected)
                self.assertEqual(result["distinction"]["authority"],"none")
        self.assertEqual(before,self.h.app.runtime.memory.records_for_agent(self.owner))
        self.assertEqual(archive,self.h.app.knowledge_confidence.archive_fingerprint())
        self.assertEqual(self.h.adapter.calls,0)

    def test_reward_dedup_revision_and_stale_session(self):
        text="Distinguish: automobile | car"
        self.h.ask(text)
        result=self.h.ask("Distinction feedback: correct")
        self.assertEqual(result["outcome_reward"]["status"],"recorded")
        self.assertIn("No eligible",self.h.ask("Distinction feedback: correct")["text"])
        self.h.ask("Distinguish: car. | automobile!")
        self.assertEqual(self.h.ask("Distinction feedback: correct")["outcome_reward"]["status"],"duplicate")
        self.assertEqual(rewards._reward_stats(self.h.app)["distinction"],{"points":2,"events":1})
        self.h.ask(text)
        self.assertIn("No eligible",self.h.ask("Distinction feedback: wrong","other-reward-session")["text"])
        self.assertEqual(self.h.ask("Distinction feedback: wrong")["outcome_reward"]["status"],"updated")
        self.assertEqual(rewards._reward_stats(self.h.app)["distinction"],{"points":-3,"events":1})
        self.h.ask(text)
        self.h.start_app()
        self.assertIn("No eligible",self.h.ask("Distinction feedback: correct")["text"])
        self.assertIn("-3 points",self.h.ask("Outcome rewards")["text"])

    def test_reviewed_reasoning_reward_is_separate_and_never_changes_answer(self):
        prompt="The gem is inside the jar. The jar is inside the box. Where is the gem?"
        first=self.h.ask(prompt)
        self.assertEqual(first["reasoning"]["status"],"supported")
        self.assertEqual(self.h.ask("Reasoning feedback: useful")["outcome_reward"]["status"],"recorded")
        self.h.ask(prompt)
        self.assertEqual(self.h.ask("Reasoning feedback: useful")["outcome_reward"]["status"],"duplicate")
        operation=first["reasoning"].get("pattern_path",first["reasoning"]["operation"])
        self.assertEqual(rewards._reward_stats(self.h.app)[operation],{"points":2,"events":1})
        self.assertTrue(rewards.preferred_routes(self.h.app,self.owner))
        self.h.ask(prompt)
        self.assertEqual(self.h.ask("Reasoning feedback: wrong")["outcome_reward"]["status"],"updated")
        self.assertEqual(rewards._reward_stats(self.h.app)[operation],{"points":-3,"events":1})
        self.assertEqual(self.h.ask(prompt)["reasoning"],first["reasoning"])
        self.assertNotIn(b"gem",rewards._reward_path(self.h.app).read_bytes())

    def test_distinct_reward_scores_reorder_only_proposals_and_evidence_order_dedups(self):
        app=self.h.app
        for route in ("containment","transitive_order"):
            self.assertTrue(rewards.record_feedback(app,self.owner,route,"useful"))
        a={"operation":"containment","status":"supported","evidence":["A inside B","B inside C"]}
        self.assertEqual(rewards.reward_fingerprint(a),
                         rewards.reward_fingerprint({**a,"evidence":list(reversed(a["evidence"]))}))
        akey=rewards.reward_fingerprint(a)
        bkey=rewards.reward_fingerprint({"operation":"transitive_order","status":"supported","evidence":["A taller than B"]})
        self.assertEqual(rewards.record_outcome_reward(app,self.owner,"containment",akey,"wrong","owner_rated_supported_path"),"recorded")
        self.assertEqual(rewards.record_outcome_reward(app,self.owner,"transitive_order",bkey,"correct","owner_rated_supported_path"),"recorded")
        self.assertEqual(rewards.preferred_routes(app,self.owner)[0],"_ordering")
        candidate=self.h.ask("The gem is inside the jar. The jar is inside the chest. Where is the gem?")
        self.assertEqual(candidate["reasoning"]["status"],"supported")
        self.assertIn("inside the jar in the chest",candidate["text"].lower())
        with patch.object(rewards,"_REWARD_LIMIT",2):
            self.assertEqual(rewards.record_outcome_reward(app,self.owner,"containment","c"*64,"correct","owner_rated_supported_path"),"full")
        self.assertEqual(sum(r["events"] for r in rewards._reward_stats(app).values()),2)

    def test_legacy_reward_migrates_atomically_and_preserves_exact_replay_identity(self):
        import hashlib
        proof="e"*64
        event_id=hashlib.sha256(("outcome-v1|distinction|owner_rated_distinction|"+proof).encode()).hexdigest()
        legacy=rewards._legacy_reward_path(self.h.app)
        row={"route":"distinction","basis":"owner_rated_distinction","outcome":"correct","points":2}
        legacy.write_text(json.dumps({"schema":1,"events":{event_id:row}}),encoding="utf-8")
        before=legacy.read_bytes()
        self.assertEqual(rewards._reward_stats(self.h.app)["distinction"],{"points":2,"events":1})
        self.assertEqual(rewards.record_outcome_reward(self.h.app,self.owner,"distinction",proof,"correct","owner_rated_distinction"),"duplicate")
        self.assertTrue(rewards._reward_path(self.h.app).is_file())
        self.assertEqual(legacy.read_bytes(),before)
        self.assertEqual(rewards._reward_stats(self.h.app)["distinction"],{"points":2,"events":1})

    def test_reward_archive_corruption_and_report_capacity_fail_closed(self):
        self.h.ask("Distinguish: car | bus")
        self.h.ask("Distinction feedback: correct")
        path=rewards._reward_path(self.h.app)
        path.write_bytes(b"{bad")
        self.assertIn("could not be read safely",self.h.ask("Reward status")["text"])
        self.h.ask("Distinguish: car | truck")
        self.assertEqual(self.h.ask("Distinction feedback: correct")["outcome_reward"]["status"],"rejected")
        self.assertEqual(path.read_bytes(),b"{bad")
        self.h.ask("Park report: test rain = A garden bed received rain.")
        report=deferred_recall._report_path(self.h.app,self.owner)
        before=report.read_bytes()
        with patch.object(deferred_recall,"REPORT_MAX_BYTES",len(before)+20):
            self.assertIn("could not be safely",self.h.ask("Park report: another rain = A different rain report. ")["text"])
        self.assertEqual(report.read_bytes(),before)

    def test_sensitive_and_unresolved_comparison_never_persists_text(self):
        self.h.ask("Distinguish: my password is synthetic | my password is different")
        self.assertIn("No eligible",self.h.ask("Distinction feedback: correct")["text"])
        self.assertFalse(rewards._reward_path(self.h.app).exists())


class TaskRewardTests(unittest.TestCase):
    def setUp(self):
        self.h=task_fixture.TaskMemoryHTTPTests("test_passed_review_explicit_hash_save_dedup_and_live_recall")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)

    def test_independently_verified_task_outcome_awards_once(self):
        task_id,planner,_=self.h.task()
        shown=self.h.say("Task review "+task_id)
        digest=re.search(r"Reference SHA-256: ([a-f0-9]{64})",shown)[1]
        before=self.h.records()
        self.assertIn("No reward recorded",self.h.say("Task reward "+task_id+" "+"0"*64))
        self.assertIn("reward recorded",self.h.say("Task reward "+task_id+" "+digest))
        self.assertIn("reward duplicate",self.h.say("Task reward "+task_id+" "+digest))
        self.assertEqual(rewards._reward_stats(self.h.application)["verified_task"],{"points":2,"events":1})
        self.assertEqual(self.h.records(),before)
        plan=planner.get_plan(task_id.split(":")[0])
        plan["steps"][0]["details"]="Changed requirement"
        planner._save(plan)
        self.assertIn("not currently verified",self.h.say("Task reward "+task_id+" "+digest))
        self.assertEqual(rewards._reward_stats(self.h.application)["verified_task"],{"points":2,"events":1})

    def test_failed_review_cannot_earn_reward(self):
        task_id,_,_=self.h.task(passed=False)
        self.assertIn("not independently verified",self.h.say("Task reward "+task_id+" "+"f"*64))
        self.assertFalse(rewards._reward_path(self.h.application).exists())

if __name__=="__main__":
    unittest.main()
