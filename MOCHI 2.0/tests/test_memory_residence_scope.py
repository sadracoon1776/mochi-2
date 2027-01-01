"""New multi-session memory holdout: temporally scoped residence is not a move.

All locations, owners and addresses are synthetic. The source records are
assertions, not physical presence. Uses real chat and new runtime per case.
"""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain,memory,talk
from run import build_runtime


class NoAnswer:
    def generate(self,**kwargs):return talk.UNKNOWN


class ResidenceScopeHoldout(unittest.TestCase):
    owner="mochi-local"
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.addCleanup(patch.stopall)
        patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"}).start()
        patch.object(brain,"_call",side_effect=AssertionError("No external provider")).start()
        self.addCleanup(talk.STATES.clear)
        self.start()

    def start(self):
        talk.STATES.clear()
        self.app=MochiApplication(build_runtime(self.root))
        self.app.connect_agent(agent_id=self.owner,identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoAnswer()),
            consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
    def ask(self,prompt,session="scope-session-first"):
        return talk.respond(self.app,self.owner,prompt,session_id=session)
    def active(self):
        return [r["content"] for r in memory.notes(self.app,self.owner)]
    def verify_home(self,place,prompt="Where do I live?"):
        before=self.app.runtime.memory.path.read_bytes()
        r=self.ask(prompt,"scope-session-after-restart")
        self.assertIn(place.casefold(),r["text"].casefold())
        self.assertEqual(before,self.app.runtime.memory.path.read_bytes())
        return r

    def scope_case(self,scoped):
        self.ask("I live in Alderbay.")
        self.ask(scoped,"scope-session-new")
        # Do not require the user to answer a false conflict or let one
        # differently scoped report replace an unqualified residence record.
        self.assertEqual(len(self.active()),2)
        self.assertTrue(any("Alderbay" in v for v in self.active()))
        self.start()
        self.verify_home("Alderbay")
        self.verify_home("Alderbay","Where is my home?")

    def test_weekend_does_not_replace_main_home(self):
        self.scope_case("Actually, I live in Brackenport on weekends.")
    def test_weekday_does_not_conflict(self):
        self.scope_case("Remember: I live in Brackenport on weekdays.")
    def test_during_season_does_not_replace_main_home(self):
        self.scope_case("Actually, I live in Brackenport during winter.")
    def test_temporary_does_not_replace_main_home(self):
        self.scope_case("Actually, I live in Brackenport temporarily.")
    def test_scoped_earlier_report_survives_explicit_move(self):
        self.ask("Remember: I live in Birchford on weekends.")
        self.ask("Actually, I live in Cedarhaven.","scope-session-new")
        self.assertEqual(len(self.active()),2)
        self.start();self.verify_home("Cedarhaven")
        self.assertTrue(any("weekends" in v for v in self.active()))

    def test_explicit_unqualified_move_replaces_prior_home(self):
        self.ask("I live in Dovewick.")
        self.ask("Actually, I live in Elmside.","scope-session-new")
        self.start()
        self.assertEqual(len(self.active()),1)
        reply=self.verify_home("Elmside")
        self.assertNotIn("Dovewick",reply["text"])
        self.assertEqual(len([r for r in self.app.runtime.memory.records_for_agent(self.owner) if r["category"]=="superseded"]),1)

    def test_ordinary_conflict_does_not_pick_newer_legacy_record(self):
        for place in ("Fableton","Groveham"):
            self.app.runtime.memory.remember("I live in "+place,agent_id=self.owner,category="note",trust="local")
        self.start()
        reply=self.verify_home("more than one")
        self.assertIn("which",reply["text"].casefold())
        self.assertFalse(reply.get("history_retained",True))

    def test_only_scoped_note_abstains_on_unqualified_query(self):
        self.ask("Remember: I live in Hillmere on weekends.")
        self.start()
        reply=self.ask("Where do I live?","scope-session-after-restart")["text"]
        self.assertIn("don't have",reply.casefold())

    def test_exact_address_not_repeated_on_broad_query(self):
        self.app.runtime.memory.remember("I live at 54 Fixture Lane",agent_id=self.owner,category="note",trust="local")
        self.start()
        reply=self.ask("Where do I live?","scope-session-after-restart")["text"]
        self.assertIn("private address",reply.casefold());self.assertNotIn("54",reply)

    def test_current_suffix_explicit_correction(self):
        self.ask("I live in Firwick.")
        self.ask("Actually, I live in Cedarhaven now.","scope-session-new")
        self.start();self.verify_home("Cedarhaven")
        self.verify_home("Cedarhaven","Where is my home?")
        self.assertEqual(len(self.active()),1)
        self.assertIn("now",self.active()[0])

    def test_current_prefix_is_recognized_and_compared(self):
        self.ask("I live in Fernmere.")
        proposal=self.ask("I currently live in Alderwick.","scope-session-new")
        self.assertIn("memory_conflict",proposal)
        self.ask("no","scope-session-new")
        self.start();self.verify_home("Alderwick")
        self.assertEqual(len(self.active()),1)

    def test_capitalized_now_is_not_a_time_modifier(self):
        self.ask("I live in Now.")
        self.start();self.verify_home("in Now")
        self.verify_home("in Now","Where is my home?")
        self.assertEqual(self.active(),["I live in Now"])

    def test_capitalized_only_is_not_a_scope_modifier(self):
        self.ask("I live in Only.")
        self.start();self.verify_home("in Only")
        self.verify_home("in Only","Where is my home?")
        self.assertEqual(self.active(),["I live in Only"])

    def test_owner_and_untrusted_notes_stay_distinct(self):
        self.app.runtime.memory.remember("I live in Juniperford",agent_id="other-owner",category="note",trust="local")
        self.app.runtime.memory.remember("I live in Kestrelby",agent_id=self.owner,category="note",trust="untrusted")
        self.ask("I live in Larchmere.")
        self.start()
        reply=self.verify_home("Larchmere")
        self.assertNotIn("Juniperford",reply["text"]);self.assertNotIn("Kestrelby",reply["text"])

    def test_current_whereabouts_never_inferred(self):
        self.ask("I live in Maplecross.");self.start()
        reply=self.ask("Where am I right now?","scope-session-after-restart")["text"]
        self.assertIn("can't see",reply.casefold());self.assertNotIn("Maplecross",reply)

    def test_other_session_conflict_button_cannot_change_active_home(self):
        self.ask("I live in Northfir.")
        proposal=self.ask("I live in Oakhaven.")
        code=proposal["memory_conflict"]["code"]
        self.ask(f"Memory conflict {code} no","scope-session-other")
        self.start();self.verify_home("Northfir")
        self.assertEqual(len(self.active()),1)


if __name__=="__main__":unittest.main()
