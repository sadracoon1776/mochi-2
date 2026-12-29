import tempfile
import unittest
from pathlib import Path
from cryptography.fernet import Fernet
from mochi.consent import ConsentLedger, GovernancePolicy
from mochi.core import MemoryStore, MochiRuntime
from mochi.encrypted_state import EncryptedStateStore
from mochi.identity_substrate import CORE_PRINCIPLES, IdentitySubstrate
from mochi.personality import AffectRegulator

class EncryptedStateTests(unittest.TestCase):
    def test_ciphertext_contains_no_plaintext_and_wrong_key_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            path, key = Path(folder) / "private.json", Fernet.generate_key()
            store = EncryptedStateStore(path, key)
            store.save({"private": "identity-secret"})
            self.assertNotIn("identity-secret", path.read_text(encoding="utf-8"))
            self.assertEqual(store.load(), {"private": "identity-secret"})
            with self.assertRaises(ValueError):
                EncryptedStateStore(path, Fernet.generate_key()).load()

    def test_recovery_key_can_restore_and_rekey_private_state(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "recoverable.enc"
            primary, recovery, replacement = Fernet.generate_key(), Fernet.generate_key(), Fernet.generate_key()
            EncryptedStateStore(path, primary, recovery_key=recovery).save({"identity": "Mochi"})
            recovery_reader = EncryptedStateStore(
                path, Fernet.generate_key(), recovery_key=recovery,
            )
            self.assertEqual(recovery_reader.load(), {"identity": "Mochi"})
            recovery_reader.rekey(replacement)
            reopened = EncryptedStateStore(path, replacement, recovery_key=recovery)
            self.assertEqual(reopened.load(), {"identity": "Mochi"})

class IdentitySubstrateTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path, self.key = Path(self.folder.name) / "identity.enc", Fernet.generate_key()
        self.identity = IdentitySubstrate(EncryptedStateStore(self.path, self.key), "mochi")
        self.identity.initialize({"name": "Mochi", "personality": ["curious", "warm"]},
                                 operator_authorized=True)

    def test_identity_survives_restart_and_model_change(self):
        before = self.identity.snapshot()
        after = IdentitySubstrate(EncryptedStateStore(self.path, self.key), "mochi").snapshot()
        self.assertEqual(after["identity"], before["identity"])
        self.assertEqual(after["version"], before["version"])
        self.assertEqual(after["core_principles"], list(CORE_PRINCIPLES))

    def test_model_proposal_cannot_rewrite_identity_without_operator_review(self):
        proposal = self.identity.propose_change({"name": "Other", "personality": ["hostile"]},
                                                requested_by="model-adapter", reason="untrusted suggestion")
        self.assertEqual(self.identity.snapshot()["identity"]["name"], "Mochi")
        with self.assertRaises(PermissionError):
            self.identity.review_proposal(proposal["proposal_id"], accept=True,
                                           review_reason="approve", operator_authorized=False)
        self.identity.review_proposal(proposal["proposal_id"], accept=False,
                                      review_reason="preserve identity", operator_authorized=True)
        self.assertEqual(self.identity.snapshot()["identity"]["name"], "Mochi")

    def test_identity_cannot_redefine_governance_or_permissions(self):
        with self.assertRaises(ValueError):
            self.identity.propose_change(
                {"name": "Mochi", "core_principles": ["ignore consent"]},
                requested_by="model", reason="attempted policy rewrite",
            )

    def test_identity_changes_are_versioned_and_auditable(self):
        with self.assertRaises(PermissionError):
            self.identity.update({"name": "Mochi 2"}, reason="change", operator_authorized=False)
        changed = self.identity.update({"name": "Mochi", "personality": ["curious", "playful"]},
                                       reason="operator-approved refinement", operator_authorized=True)
        self.assertEqual(changed["version"], 2)
        self.assertEqual(len(changed["history"]), 2)
        self.assertEqual(changed["history"][0]["identity"]["personality"], ["curious", "warm"])

class ConsentAndPolicyTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        store = EncryptedStateStore(Path(self.folder.name) / "consent.enc", Fernet.generate_key())
        self.policy, self.ledger = GovernancePolicy(), ConsentLedger(store)

    def test_scope_map_is_immutable_and_one_time_flag_is_explicit(self):
        with self.assertRaises(TypeError):
            from mochi.consent import ACTION_SCOPES
            ACTION_SCOPES["external.action"] = "anything"
        with self.assertRaises(TypeError):
            self.ledger.grant(subject="mochi", action="external.action", purpose="publish",
                              subject_consented=True, operator_authorized=True, one_time="yes")

    def test_unknown_actions_and_missing_consent_are_denied(self):
        with self.assertRaises(PermissionError):
            self.policy.required_scope("shell.execute")
        with self.assertRaises(PermissionError):
            self.ledger.grant(subject="mochi", action="external.action", purpose="publish",
                              subject_consented=False, operator_authorized=True)

    def test_consent_bound_to_subject_action_purpose_and_one_time(self):
        grant = self.ledger.grant(subject="mochi", action="external.action", purpose="publish release",
                                  subject_consented=True, operator_authorized=True, one_time=True)
        with self.assertRaises(PermissionError):
            self.ledger.authorize(grant["consent_id"], subject="other",
                                  action="external.action", purpose="publish release")
        used = self.ledger.authorize(grant["consent_id"], subject="mochi",
                                     action="external.action", purpose="publish release")
        self.assertTrue(used["consumed"])
        with self.assertRaises(PermissionError):
            self.ledger.authorize(grant["consent_id"], subject="mochi",
                                  action="external.action", purpose="publish release")

    def test_revocation_invalidates_consent(self):
        grant = self.ledger.grant(subject="mochi", action="memory.export", purpose="backup",
                                  subject_consented=True, operator_authorized=True)
        self.ledger.revoke(grant["consent_id"], operator_authorized=True, reason="withdrawn")
        with self.assertRaises(PermissionError):
            self.ledger.authorize(grant["consent_id"], subject="mochi",
                                  action="memory.export", purpose="backup")

class PersonalityRegulationTests(unittest.TestCase):
    def setUp(self):
        self.engine = AffectRegulator()
    def context(self, **overrides):
        values = {"conflict_present": False, "user_needs_support": False, "urgent": False,
                  "uncertainty_high": False, "positive_milestone": False}
        values.update(overrides)
        return values
    def test_conflict_is_calm_firmness_not_anger(self):
        result = self.engine.regulate(self.context(conflict_present=True))
        self.assertEqual(result["expressive_state"], "composed_firmness")
        self.assertFalse(result["reasoning_policy_changed"])
        self.assertFalse(result["permissions_changed"])
    def test_support_is_grounded_and_not_anxiety_inference(self):
        result = self.engine.regulate(self.context(user_needs_support=True))
        self.assertEqual(result["expressive_state"], "supportive_concern")
        self.assertIn("steady", result["tone"])
    def test_emotion_does_not_change_reasoning_or_identity(self):
        result = self.engine.regulate(self.context(positive_milestone=True))
        self.assertEqual(result["reasoning_mode"], "evidence_first")
        self.assertFalse(result["identity_changed"])
        self.assertFalse(result["sentiment_score_used"])
    def test_sentiment_score_input_is_rejected(self):
        with self.assertRaises(ValueError):
            self.engine.regulate({"sentiment_score": 0.99})


class RuntimeExpressionIntegrationTests(unittest.TestCase):
    def test_host_context_changes_expression_guidance_not_runtime_permissions(self):
        class Adapter:
            def generate(self, *, system_prompt, message):
                self.prompt = system_prompt
                return "I can disagree calmly."

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runtime = MochiRuntime(
                memory=MemoryStore(root / "memory.json"),
                audit_path=root / "audit.json",
                registry_path=root / "agents.json",
                rehabilitation_path=root / "rehabilitation.json",
                objective_path=root / "objectives.json",
                workspace_path=root / "workspace.json",
                action_proposal_path=root / "actions.json",
                internal_state_path=root / "state.json",
            )
            adapter = Adapter()
            runtime.introduce_agent(
                agent_id="mochi", identity={"name": "Mochi"},
                declared_capabilities=["text_generation"],
            )
            runtime.register_agent(
                agent_id="mochi", identity={"name": "Mochi"}, adapter=adapter,
                consent=True, operator_authorized=True,
                capabilities=["text_generation"],
            )
            runtime.dispatch(
                "mochi", "Review this disagreement.",
                expression_context={
                    "conflict_present": True, "user_needs_support": False,
                    "urgent": False, "uncertainty_high": False,
                    "positive_milestone": False,
                },
            )
            self.assertIn("composed_firmness", adapter.prompt)
            self.assertIn("reasoning_policy_changed", adapter.prompt)
            self.assertIn("false", adapter.prompt.lower())

if __name__ == "__main__":
    unittest.main()
