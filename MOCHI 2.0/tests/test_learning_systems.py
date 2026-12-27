import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mochi import continuity, links, skills
from mochi.core import MemoryStore
from mochi.governance import Registry
from mochi.temporary_state import TemporaryState


def plan(number, status="completed", steps=("inspect", "fix", "test")):
    return {"plan_id": str(number), "title": "Repo fix", "status": status,
            "steps": [{"title": s, "status": "completed" if status == "completed" else "blocked",
                       "note": "no access"} for s in steps]}


class LearningSystemsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = MemoryStore(Path(folder.name) / "memory.json")

    def note(self, text, owner="a"):
        return self.store.remember(text, category="note", agent_id=owner)["memory_id"]

    def test_links_need_approval_stay_owned_and_vanish_with_their_memory(self):
        a, b, other = self.note("uses UHD 620"), self.note("game is demanding"), self.note("x", "b")
        with self.assertRaises(ValueError):
            links.add(self.store, "a", a, other, "supports", by="owner", why="")
        item = links.add(self.store, "a", a, b, "related_to", by="mochi", why="test")
        self.assertEqual(links.active(self.store, "a"), [])
        Registry(self.store).set_status("a", item["id"], "approved")
        self.assertEqual(len(links.neighbours(self.store, "a", a)), 1)
        self.store.forget(b, agent_id="a")
        self.assertEqual(links.active(self.store, "a"), [])

    def test_contradiction_is_proposed_and_both_notes_kept(self):
        self.note("my dog is friendly")
        self.note("my dog is not friendly")
        self.assertEqual(links.find_contradictions(self.store, "a"), 1)
        self.assertEqual(links.find_contradictions(self.store, "a"), 0)
        self.assertEqual(len(self.store.recall_agent("a")), 2)

    def test_link_context_keeps_provenance_and_drops_superseded_endpoints(self):
        a = self.store.remember("My GPU is Intel UHD 620.", category="note",
                                agent_id="a", source="owner correction")
        b = self.store.remember("The game is demanding.", category="note",
                                agent_id="a", source="benchmark")
        item = links.add(self.store, "a", a["memory_id"], b["memory_id"],
                         "related_to", by="mochi", why="same performance topic")
        Registry(self.store).set_status("a", item["id"], "approved")
        context = links.context(self.store, "a", "Intel GPU performance")
        self.assertEqual(len(context), 1)
        self.assertIn("owner correction", context[0])
        self.assertIn("benchmark", context[0])
        self.assertIn("not proof", context[0])
        from mochi import retrieval
        replacement = self.store.remember("GPU changed.", category="note", agent_id="a")
        retrieval.supersede(self.store, a, replacement)
        self.assertEqual(links.active(self.store, "a"), [])
        self.assertEqual(links.context(self.store, "a", "Intel GPU performance"), [])

    def test_contradiction_normalizes_common_contractions_and_no_longer(self):
        self.note("my dog isn't friendly")
        self.note("my dog is friendly")
        self.note("the old rule is no longer active")
        self.note("the old rule is active")
        self.assertEqual(links.find_contradictions(self.store, "a"), 2)

    def test_skill_lifecycle(self):
        self.assertEqual(skills.from_plans(self.store, "a", [plan(1)]), 0)
        self.assertEqual(skills.from_plans(self.store, "a", [plan(1), plan(2)]), 1)
        first = Registry(self.store).items("a", "skill")[0]
        self.assertEqual(first["data"]["permissions"], [])
        self.assertEqual(skills.context(self.store, "a", "repo fix"), [])
        skills.approve(self.store, "a", first["id"])
        second = skills.propose(self.store, "a", "Repo fix", ["inspect", "test"], by="owner", why="shorter")
        skills.approve(self.store, "a", second["id"])
        self.assertEqual(skills.rollback(self.store, "a", "repo fix")["data"]["version"], 1)
        self.assertTrue(skills.retire(self.store, "a", "Repo fix"))
        self.assertEqual(skills.context(self.store, "a", "repo fix"), [])
        self.assertEqual(skills.from_plans(self.store, "a", [plan(1), plan(2)]), 0)

    def test_skill_proposal_carries_failures_corrections_and_evidence_without_permissions(self):
        good1, good2 = plan(1), plan(2)
        for item in (good1, good2):
            item["created_at"] = "2026-01-01T00:00:00Z"
            item["steps"][0]["revision_history"] = [{
                "before": {"title": "inspect", "details": ""},
                "after": {"title": "inspect safely", "details": "read-only first"},
                "at": "2026-01-01T00:00:00Z",
            }]
        failed = plan(3, "active")
        failed["steps"][0]["outcome_history"] = [{
            "from": "in_progress", "to": "blocked", "note": "missing credentials",
            "at": "2026-01-02T00:00:00Z",
        }]
        self.assertEqual(skills.from_plans(self.store, "a", [good1, good2, failed]), 1)
        item = Registry(self.store).items("a", "skill", "proposed")[0]
        data = item["data"]
        self.assertEqual(data["permissions"], [])
        self.assertIn("missing credentials", data["failures"][0])
        self.assertEqual(len(data["evidence_details"]), 2)
        self.assertTrue(data["corrections"])
        self.assertEqual(data["confidence"], "low")

    def test_rejected_stays_rejected(self):
        item = skills.propose(self.store, "a", "X", ["1", "2"], by="mochi", why="")
        Registry(self.store).set_status("a", item["id"], "rejected")
        self.assertIsNone(skills.propose(self.store, "a", "x", ["1", "2"], by="mochi", why=""))
        with self.assertRaises(ValueError):
            Registry(self.store).set_status("a", item["id"], "approved")
        with self.assertRaises(KeyError):
            Registry(self.store).set_status("b", item["id"], "approved")

    def test_temporary_state_respects_explicit_negation(self):
        now = [0.0]
        state = TemporaryState(self.store, clock=lambda: now[0])
        self.assertEqual(state.observe("a", "I'm not frustrated or confused."), {})
        observed = state.observe("a", "Ugh, this is still broken.")
        self.assertEqual(observed.get("frustration"), 0.5)
        self.assertEqual(state.read("b"), {})
    def test_temporary_state_fades(self):
        now = [0.0]
        state = TemporaryState(self.store, clock=lambda: now[0])
        state.observe("a", "ugh, still broken")
        self.assertEqual(state.hint("a"), "be calm and considerate")
        self.assertEqual(state.read("b"), {})
        now[0] = 3600
        self.assertEqual(state.read("a"), {})

    def test_handoff_exposes_recent_corrections_and_outcomes_without_execution(self):
        from mochi import continuity
        class RecoveryApp:
            def __init__(self, store):
                self.runtime = SimpleNamespace(
                    memory=store,
                    objectives=SimpleNamespace(
                        current=lambda owner: {"objective": "Improve reliability", "version": 2},
                        proposals_for=lambda owner: [],
                    ),
                    action_proposals=SimpleNamespace(list_for_agent=lambda owner: []),
                )
            def recovery_plans(self, owner):
                item = plan(9, "active")
                item["steps"][0]["outcome_history"] = [{
                    "from": "in_progress", "to": "blocked", "note": "test failed",
                    "at": "2026-12-27T10:00:00Z",
                }]
                item["steps"][0]["revision_history"] = [{
                    "before": {"title": "inspect", "details": ""},
                    "after": {"title": "inspect logs", "details": "read-only"},
                    "at": "2026-12-27T11:00:00Z",
                }]
                return [item]
        snapshot = continuity.handoff(RecoveryApp(self.store), "a")
        self.assertEqual(snapshot["objective_version"], 2)
        self.assertEqual({event["kind"] for event in snapshot["recent_events"]}, {"outcome", "correction"})
        self.assertEqual(snapshot["recovery_policy"], "read_only_confirm_before_resuming")

    def test_handoff_reports_blockers(self):
        app = SimpleNamespace(
            runtime=SimpleNamespace(
                memory=self.store,
                objectives=SimpleNamespace(
                    current=lambda owner: None, proposals_for=lambda owner: [],
                ),
                action_proposals=SimpleNamespace(list_for_agent=lambda owner: []),
            ),
            recovery_plans=lambda owner: [plan(1, "active"), plan(2)])
        record = continuity.handoff(app, "a")
        self.assertEqual(len(record["tasks"]), 1)
        self.assertEqual(record["tasks"][0]["blockers"][0], {"step": "inspect", "reason": "no access"})
