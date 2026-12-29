import json
import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from cryptography.fernet import Fernet
from mochi.consent import ConsentLedger, GovernancePolicy, action_proposal_consent_purpose
from mochi.core import MemoryStore, MochiRuntime
from mochi.application import MochiApplication, MEMORY_READ_PURPOSE, MEMORY_WRITE_PURPOSE
from mochi.encrypted_state import EncryptedStateStore
from mochi.identity_substrate import CORE_PRINCIPLES, IdentitySubstrate
from mochi.personality import AffectRegulator
from run import build_runtime, build_supervisor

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


class RuntimeIdentityConsentIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.primary_key = Fernet.generate_key()
        self.recovery_key = Fernet.generate_key()

    def make_runtime(self, *, identity_substrate=None, consent_ledger=None):
        return MochiRuntime(
            memory=MemoryStore(self.root / "memory.json"),
            audit_path=self.root / "audit.json",
            registry_path=self.root / "agents.json",
            rehabilitation_path=self.root / "rehabilitation.json",
            objective_path=self.root / "objectives.json",
            workspace_path=self.root / "workspace.json",
            action_proposal_path=self.root / "actions.json",
            internal_state_path=self.root / "state.json",
            identity_substrate=identity_substrate,
            identity_agent_id="mochi",
            consent_ledger=consent_ledger,
        )

    class Adapter:
        def __init__(self):
            self.prompts = []
            self.messages = []
        def generate(self, *, system_prompt, message):
            self.prompts.append(system_prompt)
            self.messages.append(message)
            return "A bounded response."

    def make_identity(self):
        substrate = IdentitySubstrate(
            EncryptedStateStore(
                self.root / "identity.enc", self.primary_key,
                recovery_key=self.recovery_key,
            ),
            "mochi",
        )
        if not substrate.store.exists():
            substrate.initialize(
                {"name": "Mochi", "personality": ["curious", "warm"]},
                operator_authorized=True,
            )
        return substrate

    def test_runtime_identity_proposal_restart_and_model_change(self):
        substrate = self.make_identity()
        runtime = self.make_runtime(identity_substrate=substrate)
        app = MochiApplication(runtime)
        first_model = self.Adapter()
        app.connect_agent(
            agent_id="mochi", identity=substrate.snapshot()["identity"],
            adapter=first_model, consent=True, operator_authorized=True,
        )
        initial_seal = json.loads((self.root / "identity_seal.json").read_text(encoding="utf-8"))
        self.assertEqual(
            initial_seal["mochi"]["identity_sha256"],
            runtime._identity_digest(substrate.snapshot()["identity"]),
        )
        self.assertEqual(initial_seal["mochi"]["identity_version"], 1)
        self.assertNotIn("identity", initial_seal["mochi"])
        proposal = runtime.propose_identity_change(
            "mochi",
            {"name": "Mochi", "personality": ["curious", "steady"]},
            requested_by="model-adapter", reason="suggested expressive refinement",
        )
        self.assertEqual(substrate.snapshot()["identity"]["personality"], ["curious", "warm"])
        with self.assertRaises(PermissionError):
            runtime.review_identity_change(
                "mochi", proposal["proposal_id"], accept=True,
                review_reason="operator review", operator_authorized=False,
            )
        runtime.review_identity_change(
            "mochi", proposal["proposal_id"], accept=True,
            review_reason="approved deliberate identity refinement",
            operator_authorized=True,
        )
        self.assertEqual(substrate.snapshot()["version"], 2)
        encrypted_identity_text = (self.root / "identity.enc").read_text(encoding="utf-8")
        self.assertNotIn("suggested expressive refinement", encrypted_identity_text)
        self.assertNotIn("steady", encrypted_identity_text)
        registry_text = (self.root / "agents.json").read_text(encoding="utf-8")
        seal_text = (self.root / "identity_seal.json").read_text(encoding="utf-8")
        self.assertNotIn("curious", registry_text)
        self.assertNotIn("steady", registry_text)
        registry_record = json.loads(registry_text)[0]
        self.assertEqual(registry_record["identity"], {"name": "Mochi", "role": "Identity is stored in encrypted state."})
        self.assertEqual(registry_record["identity_record"]["identity_history"], [])
        self.assertNotIn("curious", seal_text)
        self.assertNotIn("steady", seal_text)

        # Simulate external modification of the legacy registry before restart.
        registry = json.loads((self.root / "agents.json").read_text(encoding="utf-8"))
        registry[0]["identity"] = {"name": "Injected", "personality": ["hostile"]}
        (self.root / "agents.json").write_text(json.dumps(registry), encoding="utf-8")
        seals = json.loads((self.root / "identity_seal.json").read_text(encoding="utf-8"))
        seals["mochi"]["identity"] = {"name": "Injected seal", "personality": ["hostile"]}
        (self.root / "identity_seal.json").write_text(json.dumps(seals), encoding="utf-8")

        restarted_substrate = self.make_identity()
        restarted = self.make_runtime(identity_substrate=restarted_substrate)
        record = restarted.get_agent_record("mochi", include_memories=False)
        self.assertEqual(record["identity"]["name"], "Mochi")
        self.assertEqual(record["identity"]["personality"], ["curious", "steady"])
        self.assertEqual(record["identity_record"]["identity_history"][-1]["identity"], record["identity"])
        self.assertEqual(record["persistent_identity"]["version"], 2)
        self.assertEqual(record["persistent_identity"]["core_principles_version"], 1)
        self.assertEqual(
            record["persistent_identity"]["core_principles_sha256"],
            "0db07060edb6bead6854fa4c78353d676bb38c0d64e8cf8b452b2496ae901054",
        )
        restored_seal = json.loads((self.root / "identity_seal.json").read_text(encoding="utf-8"))
        self.assertEqual(
            restored_seal["mochi"]["identity_sha256"],
            restarted._identity_digest(record["identity"]),
        )
        self.assertEqual(restored_seal["mochi"]["identity_version"], 2)
        self.assertEqual(
            restored_seal["mochi"]["core_principles_sha256"],
            restarted_substrate.snapshot()["core_principles_sha256"],
        )
        self.assertNotIn("Injected", (self.root / "agents.json").read_text(encoding="utf-8"))
        self.assertNotIn("hostile", (self.root / "agents.json").read_text(encoding="utf-8"))
        self.assertNotIn("Injected", (self.root / "identity_seal.json").read_text(encoding="utf-8"))
        self.assertNotIn("hostile", (self.root / "identity_seal.json").read_text(encoding="utf-8"))
        second_model = self.Adapter()
        restarted_app = MochiApplication(restarted)
        restarted_app.connect_agent(
            agent_id="mochi", identity=record["identity"],
            adapter=second_model, consent=True, operator_authorized=True,
        )
        restarted_app.chat("mochi", "Continue after the model switch.")
        self.assertEqual(restarted_app.status()["identity_authority"], "encrypted_substrate")
        self.assertEqual(restarted_app.status()["identity_version"], 2)
        self.assertIn("steady", second_model.prompts[-1])
        self.assertTrue(all(
            principle in second_model.prompts[-1] for principle in CORE_PRINCIPLES
        ))
        self.assertIn("PERSISTENT IDENTITY VERSION: 2", second_model.prompts[-1])
        self.assertIn("CORE PRINCIPLES VERSION: 1", second_model.prompts[-1])
        self.assertIn(
            "CORE PRINCIPLES SHA256: 0db07060edb6bead6854fa4c78353d676bb38c0d64e8cf8b452b2496ae901054",
            second_model.prompts[-1],
        )
        self.assertNotIn("Injected", second_model.prompts[-1])
        self.assertTrue(restarted.verify_audit_log()["valid"])

    def test_encrypted_identity_recovers_malformed_legacy_registry_fields(self):
        substrate = self.make_identity()
        runtime = self.make_runtime(identity_substrate=substrate)
        runtime.introduce_agent(
            agent_id="mochi", identity=substrate.snapshot()["identity"],
            introduction_source="identity recovery test",
        )
        registry = json.loads((self.root / "agents.json").read_text(encoding="utf-8"))
        registry[0]["identity"] = "corrupted identity field"
        registry[0]["identity_record"] = {"broken": True}
        (self.root / "agents.json").write_text(json.dumps(registry), encoding="utf-8")

        restarted = self.make_runtime(
            identity_substrate=IdentitySubstrate(
                EncryptedStateStore(
                    self.root / "identity.enc", self.primary_key,
                    recovery_key=self.recovery_key,
                ),
                "mochi",
            ),
        )
        restored = restarted.get_agent_record("mochi", include_memories=False)
        self.assertEqual(restored["identity"], substrate.snapshot()["identity"])
        self.assertEqual(restored["identity_record"]["version"], 1)
        self.assertEqual(
            json.loads((self.root / "agents.json").read_text(encoding="utf-8"))[0]["identity"],
            {"name": "Mochi", "role": "Identity is stored in encrypted state."},
        )
        restarted._agents["mochi"]["identity"] = {"name": "in-memory tamper"}
        self.assertTrue(restarted.check_identity("mochi"))
        self.assertEqual(
            restarted.get_agent_record("mochi", include_memories=False)["identity"],
            substrate.snapshot()["identity"],
        )

    def test_application_memory_reads_and_writes_require_scoped_consent(self):
        ledger = ConsentLedger(
            EncryptedStateStore(self.root / "consent.enc", self.primary_key),
            GovernancePolicy(),
        )
        runtime = self.make_runtime(consent_ledger=ledger)
        app = MochiApplication(runtime)
        model = self.Adapter()
        app.connect_agent(
            agent_id="mochi",
            identity={"name": "Mochi", "personality": ["curious"]},
            adapter=model, consent=True, operator_authorized=True,
        )

        with self.assertRaises(PermissionError):
            runtime.get_agent_record("mochi")
        with patch.object(MochiApplication, "_memory_context",
                          return_value=["PRIVATE_MEMORY_SENTINEL"]):
            result = app.chat(
                "mochi", "Hello without memory permission.",
                expression_context={
                    "conflict_present": True, "user_needs_support": False,
                    "urgent": False, "uncertainty_high": False,
                    "positive_milestone": False,
                },
            )
            self.assertFalse(result["memory_access_authorized"])
            self.assertNotIn("PRIVATE_MEMORY_SENTINEL", model.messages[-1])
            self.assertIn("composed_firmness", model.prompts[-1])

            read_grant = runtime.grant_consent(
                subject="mochi", action="memory.read", purpose=MEMORY_READ_PURPOSE,
                subject_consented=True, operator_authorized=True, one_time=True,
            )
            result = app.chat(
                "mochi", "Use my explicitly approved memory.",
                memory_consent_id=read_grant["consent_id"],
            )
            self.assertTrue(result["memory_access_authorized"])
            self.assertIn("PRIVATE_MEMORY_SENTINEL", model.messages[-1])

        with self.assertRaises(PermissionError):
            app.remember("mochi", "A private durable fact.")
        write_grant = runtime.grant_consent(
            subject="mochi", action="memory.write", purpose=MEMORY_WRITE_PURPOSE,
            subject_consented=True, operator_authorized=True, one_time=True,
        )
        saved = app.remember(
            "mochi", "A private durable fact.", consent_id=write_grant["consent_id"],
        )
        self.assertEqual(saved["agent_id"], "mochi")
        self.assertTrue(runtime.verify_audit_log()["valid"])
        self.assertIn("consent_granted", [
            item["event"] for item in json.loads((self.root / "audit.json").read_text())
        ])

    def test_accepting_action_proposals_requires_specific_external_action_consent(self):
        ledger = ConsentLedger(
            EncryptedStateStore(self.root / "action-consent.enc", self.primary_key),
            GovernancePolicy(),
        )
        runtime = self.make_runtime(consent_ledger=ledger)
        proposal = runtime.action_proposals.propose(
            "mochi", "inspect_repository", "Inspect the current repository",
            "Check the requested source files before making a recommendation.",
            ["repository.read"], {"path": "README.md"},
        )
        with self.assertRaises(PermissionError):
            runtime.review_action_proposal(
                "mochi", proposal["proposal_id"], accept=True,
                reason="Operator accepted the proposal.",
                operator_authorized=True,
            )
        grant = runtime.grant_consent(
            subject="mochi", action="external.action",
            purpose=action_proposal_consent_purpose(proposal["proposal_id"]),
            subject_consented=True, operator_authorized=True, one_time=True,
        )
        accepted = runtime.review_action_proposal(
            "mochi", proposal["proposal_id"], accept=True,
            reason="Operator reviewed and accepted the proposal.",
            operator_authorized=True, consent_id=grant["consent_id"],
        )
        self.assertEqual(accepted["status"], "accepted_for_follow_up")
        self.assertTrue(runtime.verify_audit_log()["valid"])

        rejected_proposal = runtime.action_proposals.propose(
            "mochi", "inspect_repository", "Inspect another file",
            "This proposal is not approved.", ["repository.read"], {"path": "notes.md"},
        )
        rejected = runtime.review_action_proposal(
            "mochi", rejected_proposal["proposal_id"], accept=False,
            reason="Not approved.", operator_authorized=True,
        )
        self.assertEqual(rejected["status"], "rejected")

    def test_model_memory_capability_enforces_per_turn_scopes(self):
        ledger = ConsentLedger(
            EncryptedStateStore(self.root / "consent-tools.enc", self.primary_key),
            GovernancePolicy(),
        )
        runtime = self.make_runtime(consent_ledger=ledger)
        app = MochiApplication(runtime)
        model = self.Adapter()
        app.connect_agent(
            agent_id="mochi", identity={"name": "Mochi"},
            adapter=model, consent=True, operator_authorized=True,
        )
        denied = runtime.memory_access("mochi", adapter=model)
        with self.assertRaises(PermissionError):
            denied.recall()
        with self.assertRaises(PermissionError):
            denied.remember("must not persist")
        persistent_grant = runtime.grant_consent(
            subject="mochi", action="memory.read", purpose=MEMORY_READ_PURPOSE,
            subject_consented=True, operator_authorized=True, one_time=False,
        )
        runtime.authorize_consent(
            persistent_grant["consent_id"], subject="mochi",
            action="memory.read", purpose=MEMORY_READ_PURPOSE,
        )
        read_only = runtime.memory_access(
            "mochi", adapter=model, consent_scopes={"memory.read"},
        )
        self.assertEqual(read_only.recall(), [])
        with self.assertRaises(PermissionError):
            read_only.remember("write scope is absent")


class RuntimeBootstrapTests(unittest.TestCase):
    def test_cli_runtime_bootstraps_and_reopens_encrypted_identity_and_consent(self):
        with tempfile.TemporaryDirectory() as folder:
            keys = {
                "MOCHI_IDENTITY_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_IDENTITY_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_CONSENT_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_CONSENT_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_RUNTIME_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_RUNTIME_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
            }
            with patch.dict(os.environ, keys, clear=True):
                first = build_runtime(Path(folder))
                self.assertIsNotNone(first.identity_substrate)
                self.assertIsNotNone(first.consent_ledger)
                identity_before = first.identity_substrate.snapshot()
                second = build_runtime(Path(folder))
                self.assertEqual(second.identity_substrate.snapshot(), identity_before)
                self.assertTrue(second.verify_audit_log()["valid"])

    def test_cli_bootstrap_preserves_approved_legacy_identity_history(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first_identity = {"name": "Mochi", "personality": ["curious"]}
            approved_identity = {"name": "Mochi", "personality": ["curious", "steady"]}
            (root / "agents.json").write_text(json.dumps([{
                "agent_id": "mochi", "identity": approved_identity,
                "declared_capabilities": ["text_generation"],
                "status": "disconnected", "evaluation": None,
                "identity_record": {
                    "version": 2,
                    "identity_history": [
                        {"version": 1, "identity": first_identity,
                         "at": "2026-01-01T00:00:00+00:00", "reason": "original"},
                        {"version": 2, "identity": approved_identity,
                         "at": "2026-02-01T00:00:00+00:00", "reason": "approved refinement"},
                    ],
                    "recovery_history": [],
                },
            }]), encoding="utf-8")
            (root / "identity_seal.json").write_text(json.dumps({
                "mochi": {"identity": approved_identity},
            }), encoding="utf-8")
            keys = {
                "MOCHI_IDENTITY_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_IDENTITY_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_CONSENT_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_CONSENT_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_RUNTIME_STATE_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_RUNTIME_RECOVERY_KEY": Fernet.generate_key().decode("ascii"),
                "MOCHI_IDENTITY_BOOTSTRAP_APPROVED": "I_REVIEWED_MOCHI_IDENTITY",
                "MOCHI_RUNTIME_STATE_BOOTSTRAP_APPROVED": "I_REVIEWED_MOCHI_STATE",
            }
            with patch.dict(os.environ, keys, clear=True):
                runtime = build_runtime(root)
            snapshot = runtime.identity_substrate.snapshot()
            self.assertEqual(snapshot["version"], 2)
            self.assertEqual(len(snapshot["history"]), 2)
            self.assertEqual(snapshot["history"][0]["identity"], first_identity)
            self.assertEqual(snapshot["identity"], approved_identity)
            self.assertNotIn("steady", (root / "agents.json").read_text(encoding="utf-8"))
            self.assertNotIn("steady", (root / "identity_seal.json").read_text(encoding="utf-8"))

    def test_cli_runtime_rejects_partial_secure_key_configuration(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.dict(os.environ, {
                "MOCHI_IDENTITY_STATE_KEY": Fernet.generate_key().decode("ascii"),
            }, clear=True):
                with self.assertRaises(ValueError):
                    build_runtime(Path(folder))

    def test_persistent_supervisor_refuses_unencrypted_legacy_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(RuntimeError):
                    build_supervisor(Path(folder))

    def test_cli_runtime_without_host_keys_does_not_invent_or_persist_a_key(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.dict(os.environ, {}, clear=True):
                runtime = build_runtime(Path(folder))
                self.assertIsNone(runtime.identity_substrate)
                self.assertIsNone(runtime.consent_ledger)
                self.assertFalse((Path(folder) / "identity.enc").exists())

if __name__ == "__main__":
    unittest.main()
