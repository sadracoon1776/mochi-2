"""Owner confirmation for conflicting memories, session binding and consent."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, memory, memory_conflicts, talk
from run import build_runtime


class NoAnswer:
    def generate(self, **kwargs):
        return talk.UNKNOWN


class ConflictTests(unittest.TestCase):
    owner = "mochi-local"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        env = patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"})
        env.start(); self.addCleanup(env.stop)
        fake = patch.object(brain, "_call", side_effect=AssertionError("No remote provider"))
        fake.start(); self.addCleanup(fake.stop)
        talk.STATES.clear()
        self.start()

    def start(self):
        self.app = MochiApplication(build_runtime(self.root))
        self.app.connect_agent(agent_id=self.owner,identity={"name":"Mochi"},
            adapter=brain.BrainAdapter(NoAnswer()),consent=True,operator_authorized=True,
            declared_capabilities=["text_generation"])

    def say(self,prompt,sid="session-conflict"):
        return talk.respond(self.app,self.owner,prompt,session_id=sid)

    def text(self,prompt,sid="session-conflict"):
        return self.say(prompt,sid)["text"]

    def active(self):
        return [r["content"] for r in memory.notes(self.app,self.owner)]

    def prompt(self,prompt,sid="session-conflict"):
        result = self.say(prompt,sid)
        self.assertIn("Is that still true?",result["text"])
        self.assertIn("memory_conflict",result)
        return result["memory_conflict"]["code"]

    def test_yes_keeps_prior_no_accepts_new_and_preserves_original_history(self):
        self.text("I like coffee.")
        self.text("I enjoy coffee.")
        code = self.prompt("I dislike coffee.")
        self.assertEqual(self.active(),["I like coffee","I enjoy coffee"])
        self.assertIn("keep the previous", self.text(f"Memory conflict {code} yes"))
        self.assertEqual(self.active(),["I like coffee","I enjoy coffee"])
        code2 = self.prompt("I dislike coffee.")
        self.assertNotEqual(code,code2)
        self.assertIn("updated the active memory",self.text(f"Memory conflict {code2} no"))
        self.assertEqual(self.active(),["I dislike coffee"])
        rows=self.app.runtime.memory.records_for_agent(self.owner)
        self.assertEqual({r["content"] for r in rows if r["category"]=="superseded"},{"I like coffee","I enjoy coffee"})
        self.assertIn("no longer current",self.text(f"Memory conflict {code2} no"))

    def test_own_control_id_cannot_be_mistaken_for_numeric_credential(self):
        from uuid import UUID
        from mochi_model import consent
        self.text("I like coffee.")
        # Force a source UUID whose random tail is entirely numeric; no
        # probabilistic retries and no exemption to the credential scanner.
        with patch.object(memory_conflicts, "uuid4", return_value=UUID("12345678123442348123456712345678")):
            code = self.prompt("I dislike coffee.")
        self.assertEqual(len(code), 16)
        self.assertTrue(code.startswith("a"))
        command = f"Memory conflict {code} yes"
        self.assertFalse(consent.credential_disclosure(command))
        self.assertTrue(consent.credential_disclosure("card number is 1234567812345678"))
        self.assertIn("keep the previous", self.text(command))
        self.assertEqual(self.active(), ["I like coffee"])

    def test_guard_collision_receipt_is_bound_to_a_single_actual_issued_control(self):
        from mochi_model import consent, rehab_panel
        c = self.app.runtime.telemetry
        self.text("I like coffee.")
        self.prompt("I dislike coffee.")
        # Recreate the previous format in the pending control only. An exact
        # currently issued ID is diagnostic evidence; arbitrary text is not.
        code = "1234567812345678"
        talk.STATES[(self.owner, "session-conflict")]["memory_conflict"]["code"] = code
        before = self.active()
        command = f"Memory conflict {code} yes"
        self.assertTrue(consent.credential_disclosure(command))
        self.assertIn("credential", self.text(command, "different-session"))
        self.assertEqual(c.internal_fault_snapshot(self.owner)["memory_control_guard_collision"], 0)
        blocked = self.say(command)
        self.assertEqual(blocked["decision"]["code"], "credential_protected")
        self.assertTrue(blocked["private_turn"])
        self.assertEqual(self.active(), before)
        self.assertEqual(c.internal_fault_snapshot(self.owner)["memory_control_guard_collision"], 1)
        self.say(command)  # replay is not another issued control
        self.assertEqual(c.internal_fault_snapshot(self.owner)["memory_control_guard_collision"], 1)
        report = rehab_panel.self_check(self.app, self.owner).text
        self.assertIn("credential guard: 1", report)
        self.assertIn("calibration: PASS", report)
        self.assertNotIn(code, report)
        self.assertNotIn("coffee", report)
        self.assertEqual(self.active(), before)

    def test_fault_observation_failure_does_not_change_guard_or_memory(self):
        from mochi_model import consent
        self.text("I like coffee.")
        self.prompt("I dislike coffee.")
        code = "1234567812345678"
        talk.STATES[(self.owner, "session-conflict")]["memory_conflict"]["code"] = code
        before = self.active()
        with patch.object(self.app.runtime.telemetry, "record_internal_fault", side_effect=OSError("observer unavailable")):
            result = self.say(f"Memory conflict {code} no")
        self.assertEqual(result["text"], consent.CREDENTIAL_REPLY)
        self.assertEqual(result["decision"]["code"], "credential_protected")
        self.assertEqual(self.active(), before)

    def test_negative_preference_prior_and_typed_yes_no(self):
        self.text("I dislike tea.")
        result=self.say("I like tea.")
        self.assertIn("I thought you didn't like tea",result["text"])
        self.assertIn("memory_conflict",result)
        self.assertIn("keep the previous",self.text("yes"))
        self.assertEqual(self.active(),["I dislike tea"])
        self.prompt("I enjoy tea.")
        self.assertIn("updated",self.text("no"))
        self.assertEqual(self.active(),["I enjoy tea"])

    def test_single_slot_conflict_and_explicit_correction(self):
        self.text("My favorite color is teal.")
        self.prompt("My favourite colour is amber.")
        self.assertIn("keep the previous",self.text("yes"))
        self.assertEqual(self.active(),["My favorite color is teal"])
        self.prompt("My favourite colour is amber.")
        self.text("no")
        self.assertEqual(self.active(),["My favourite colour is amber"])
        self.assertIn("Replaced:",self.text("Actually, my favorite color is violet."))
        self.assertEqual(self.active(),["my favorite color is violet"])

    def test_generic_explicit_fact_negation_requires_confirmation(self):
        self.text("Remember The lantern is red.")
        self.prompt("Remember The lantern is not red.")
        self.text("no")
        self.assertEqual(self.active(),["The lantern is not red."])

    def test_known_slot_negation_checks_existing_wording(self):
        self.text("My favourite colour is amber.")
        self.prompt("Remember My favorite color is not amber.")
        self.text("yes")
        self.assertEqual(self.active(),["My favourite colour is amber"])

    def test_legacy_conflict_queries_offer_actions_and_reversible_resolution(self):
        self.app.remember(self.owner,"I like coffee",category="note")
        self.app.remember(self.owner,"I enjoy coffee",category="note")
        self.app.remember(self.owner,"I dislike coffee",category="note")
        self.app.remember(self.owner,"My preferred time for coffee is after lunch",category="note")
        result=self.say("Recall: coffee")
        self.assertIn("2 wordings, not independent proof",result["text"])
        self.assertIn("after lunch",result["text"])
        self.assertIn("memory_conflict",result)
        self.assertEqual(len(self.active()),4)
        result=self.say("What do I like?")
        self.assertIn("conflicting saved preferences",result["text"])
        self.assertIn("memory_conflict",result)
        self.assertIn("previous memory",self.text("yes"))
        self.assertEqual(self.active(),["I like coffee","I enjoy coffee","My preferred time for coffee is after lunch"])

    def test_stale_or_cross_session_button_does_not_commit(self):
        self.text("I like tea.")
        code=self.prompt("I dislike tea.")
        self.assertIn("no longer current",self.text(f"Memory conflict {code} no","session-other"))
        self.assertEqual(self.active(),["I like tea"])
        self.text("Remember a new record.","session-other")
        self.assertIn("changed since I asked",self.text(f"Memory conflict {code} no"))
        self.assertNotIn("I dislike tea",self.active())

    def test_expiry_restart_and_unrelated_chat_cancel(self):
        self.text("I like tea.")
        code=self.prompt("I dislike tea.")
        with patch.object(memory_conflicts.time,"monotonic",return_value=1e20):
            self.assertIn("expired",self.text(f"Memory conflict {code} no"))
        code=self.prompt("I dislike tea.")
        self.assertIn("left the earlier memory conflict unresolved",self.text("What is 2 + 2?"))
        self.assertIn("no longer current",self.text(f"Memory conflict {code} no"))
        code=self.prompt("I dislike tea.")
        self.start()
        self.assertIn("expired",self.text(f"Memory conflict {code} no"))
        self.assertEqual(self.active(),["I like tea"])

    def test_refresh_cancel_rejects_old_button_and_bare_yes(self):
        self.text("I like tea.")
        code = self.prompt("I dislike tea.")
        self.assertIn("Nothing changed", self.text("Memory conflict cancel"))
        self.assertIn("no longer current", self.text(f"Memory conflict {code} no"))
        self.text("yes")
        self.assertEqual(self.active(), ["I like tea"])
        self.assertIn("Save it?", self.text("I enjoy therapy"))
        self.text("Memory conflict cancel")
        self.text("yes")
        self.assertEqual(self.active(), ["I like tea"])

    def test_sensitive_new_conflict_needs_consent_before_decision(self):
        self.assertIn("Save it?",self.text("I enjoy therapy."))
        self.text("yes")
        result=self.say("I dislike therapy.")
        self.assertIn("Save it?",result["text"])
        self.assertNotIn("memory_conflict",result)
        self.assertIn("didn't save",self.text("no"))
        self.assertEqual(self.active(),["I enjoy therapy"])
        self.assertIn("Save it?",self.text("I dislike therapy."))
        result=self.say("yes")
        self.assertIn("memory_conflict",result)
        self.assertIn("I thought you liked therapy",result["text"])
        self.text("no")
        self.assertEqual(self.active(),["I dislike therapy"])

    def test_multiple_pets_and_explicit_retraction_unchanged(self):
        self.text("Remember my dog is Rex")
        result=self.say("Remember my dog is Max")
        self.assertNotIn("memory_conflict",result)
        self.text("I like tea.")
        self.assertIn("no longer remember",self.text("I don't like tea anymore"))
        self.assertEqual(self.active(),["my dog is Rex","my dog is Max"])

    def test_nonconflict_and_strict_consent_gate(self):
        self.text("I like coffee")
        self.assertNotIn("memory_conflict",self.say("I like tea"))
        self.assertNotIn("memory_conflict",self.say("I enjoy coffee"))
        with patch.object(self.app.runtime,"consent_ledger",object()):
            self.assertIsNone(memory_conflicts.propose_new(self.app,self.owner,"session-conflict","I dislike coffee"))
        self.assertIsNone(memory_conflicts.propose_new(self.app,"other","session-other","I dislike coffee"))


if __name__ == "__main__":
    unittest.main()
