"""Offline reason-maintenance replay. Explicit synthetic inputs; no runtime activation."""
from unittest import TestCase
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

from mochi.knowledge_confidence import ReviewedPremise, Justification, reason_snapshot
from mochi.application import MochiApplication
from mochi_model import brain, talk
from run import build_runtime

SCOPE = "exhibition"


def root(claim, origin, rev="v1", reviewed=True, scope=SCOPE):
    return ReviewedPremise(scope, claim, origin, rev, reviewed)


def rule(claim, *requires, scope=SCOPE):
    return Justification(scope, claim, requires)


def run(facts, versions, rules, conflicts=(), *, focus=None):
    return reason_snapshot(SCOPE, tuple(facts), versions, tuple(rules), tuple(conflicts), focus=focus)


class ReasonMaintenanceShadowTests(TestCase):
    def test_corrected_notice_replays_without_erasing_history(self):
        old = [root("cedar", "venue"), root("cedar24", "venue"),
               root("saturday", "venue"), root("saturday", "curator")]
        # Copies retain the same origin and revision, regardless of channel.
        facts = tuple(old + old[:3] + [root("maple", "venue", "v2"),
                      root("maple24", "rumour", reviewed=False),
                      root("maple32", "measurement"), root("unrelated", "other")])
        rules = [rule("seats24", "cedar", "cedar24"),
                 rule("seats24", "maple", "maple24"),
                 rule("seats32", "maple", "maple32"),
                 rule("eventready", "seats24", "saturday"),
                 rule("echo", "saturday"), rule("saturday", "echo")]
        exclusions = (("cedar", "maple"), ("maple24", "maple32"))
        initial = run(facts, {"venue": "v1", "curator": "v1", "other": "v1"},
                      rules, exclusions)
        self.assertEqual(initial.status("seats24"), "supported")
        self.assertEqual(initial.status("eventready"), "supported")
        self.assertEqual(len(initial.support["saturday"]), 2)
        revised = run(facts, {"venue": "v2", "curator": "v1", "rumour": "v1",
                             "other": "v1"}, rules, exclusions)
        self.assertEqual(revised.status("maple"), "supported")
        self.assertEqual(revised.status("cedar"), "unknown")
        self.assertEqual(revised.status("seats24"), "unknown")
        self.assertEqual(revised.status("eventready"), "unknown")
        self.assertEqual(revised.status("maple24"), "provisional")
        self.assertEqual(revised.support["saturday"], ((("curator", "v1", "saturday"),),))
        self.assertEqual(revised.support["unrelated"], initial.support["unrelated"])
        self.assertEqual(revised.support["echo"], revised.support["saturday"])
        verified = run(facts, {"venue": "v2", "curator": "v1", "rumour": "v1",
                               "measurement": "v1", "other": "v1"}, rules, exclusions)
        self.assertEqual(verified.status("seats32"), "supported")
        self.assertEqual(verified.status("seats24"), "unknown")
        # Historical replay uses an explicitly selected older version; it has
        # no side effect on the current snapshot or the original records.
        self.assertEqual(run(facts, {"venue": "v1", "curator": "v1", "other": "v1"},
                             rules, exclusions), initial)
        self.assertEqual(facts[0], old[0])

    def test_conflict_blocks_only_dependent_claims(self):
        facts = [root("a", "A"), root("not-a", "B"), root("date", "C"),
                 root("independent", "D")]
        rules = [rule("x", "a"), rule("y", "x", "date"), rule("x", "independent")]
        result = run(facts, {k: "v1" for k in "ABCD"}, rules, [("a", "not-a")])
        self.assertEqual(result.status("a"), "conflict")
        self.assertEqual(result.status("not-a"), "conflict")
        self.assertEqual(result.status("date"), "supported")
        self.assertEqual(result.status("x"), "supported")
        self.assertEqual(result.support["x"], ((("D", "v1", "independent"),),))
        self.assertEqual(result.status("y"), "supported")
        no_alternative = run(facts, {k: "v1" for k in "ABC"}, rules, [("a", "not-a")])
        self.assertEqual(no_alternative.status("x"), "unknown")
        self.assertEqual(no_alternative.status("y"), "unknown")
        self.assertEqual(no_alternative.status("date"), "supported")

    def test_cycles_without_roots_do_not_support_each_other(self):
        rules = [rule("a", "b"), rule("b", "a"), rule("c", "a", "b")]
        self.assertEqual(run([], {}, rules).support, {})
        x = root("a", "one")
        result = run([x, x, x], {"one": "v1"}, rules)
        self.assertEqual(result.support["a"], result.support["b"])
        self.assertEqual(result.support["a"], result.support["c"])
        self.assertEqual(len(result.support["a"]), 1)

    def test_missing_conjunct_and_independent_alternatives(self):
        rules = [rule("ready", "room", "capacity"), rule("ready", "fallback")]
        facts = [root("room", "rooms"), root("capacity", "measure"),
                 root("fallback", "alternative")]
        self.assertEqual(run(facts, {"rooms": "v1"}, rules).status("ready"), "unknown")
        self.assertEqual(run(facts, {"rooms": "v1", "measure": "v1"}, rules).status("ready"), "supported")
        result = run(facts, {"rooms": "v1", "measure": "v1", "alternative": "v1"}, rules)
        self.assertEqual(len(result.support["ready"]), 2)
        self.assertEqual(run(facts, {"alternative": "v1"}, rules).status("ready"), "supported")

    def test_shuffled_inputs_and_reactivated_valid_paths(self):
        # Dormant does not mean deleted. The same reviewed context reopens it.
        rows = [root("signal", "A"), root("permit", "B"), root("unrelated", "C")]
        rules = [rule("answer", "signal", "permit"), rule("answer", "unused")]
        current = {"A": "v1", "B": "v1", "C": "v1"}
        active = run(rows, current, rules, focus=("answer",))
        dormant = run(rows, current, rules, focus=("unrelated",))
        self.assertEqual(dormant.status("answer"), "not_evaluated")
        self.assertEqual(active.status("unrelated"), "not_evaluated")
        self.assertEqual(dormant.status("unrelated"), "supported")
        self.assertLess(dormant.evaluations, active.evaluations)
        self.assertEqual(active, run(list(reversed(rows)), dict(reversed(list(current.items()))),
                                     list(reversed(rules)), focus=("answer",)))
        self.assertEqual(run(rows, current, rules, focus=("answer",)), active)
        self.assertEqual(run(rows, current, rules).status("answer"), "supported")
        # A low-activation opposing branch must still be checked before
        # deriving from a disputed claim.
        conflict_rows = [*rows, root("dispute", "D")]
        disputed = run(conflict_rows, {**current, "D": "v1"}, rules,
                       [("signal", "dispute")], focus=("answer",))
        self.assertEqual(disputed.status("signal"), "conflict")
        self.assertEqual(disputed.status("answer"), "unknown")

    def test_scope_and_input_validation(self):
        with self.assertRaises(ValueError):
            run([root("secret", "other", scope="different")], {"other": "v1"}, [])
        with self.assertRaises(ValueError):
            run([], {}, [rule("output", scope="different")])
        with self.assertRaises(ValueError):
            run([], {}, [rule("unfounded")])
        with self.assertRaises(ValueError):
            run([], {}, [], [("same", "same")])
        with self.assertRaises(ValueError):
            run([], {}, [], focus=())

    def test_budget_exhaustion_fails_closed(self):
        rows = [root("a", f"source-{n}") for n in range(17)]
        result = run(rows, {r.origin: "v1" for r in rows}, [])
        self.assertFalse(result.complete)
        self.assertEqual(result.support, {})
        self.assertEqual(result.status("a"), "budget_exhausted")
        too_many = [root(str(n), "one") for n in range(129)]
        self.assertFalse(run(too_many, {"one": "v1"}, []).complete)


class NoModel:
    def generate(self, **kwargs):
        raise AssertionError("Shadow replay must not invoke a model")


class ShadowBaselineTests(TestCase):
    def test_real_chat_baseline_vs_scoped_conflict_replay(self):
        # Compare identical explicit atomic premises and implications in the
        # existing chat grammar vs. their structured shadow representation.
        # This tests only conflict isolation, not freeform understanding.
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {
                "MOCHI_OFFLINE_LOCK": "1", "MOCHI_BRAIN": "off"}):
            application = MochiApplication(build_runtime(Path(tmp)))
            application.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"},
                adapter=brain.BrainAdapter(NoModel()), consent=True,
                operator_authorized=True, declared_capabilities=["text_generation"])
            talk.STATES.clear()
            before = application.runtime.memory.records_for_agent("mochi-local")
            # Three separate toy domains; same inference structure.
            for issue, stable, consequence in (("Venue", "Date", "Capacity"),
                                               ("Valve", "Label", "Flow"),
                                               ("Shelf", "Catalogue", "Storage")):
                with self.subTest(issue=issue):
                    facts = [root(issue, "A"), root("not-"+issue, "B"), root(stable, "C")]
                    rules = [rule(consequence, issue)]
                    candidate = run(facts, {k:"v1" for k in "ABC"}, rules,
                                    [(issue, "not-"+issue)])
                    prefix = (f"{issue} is true. {issue} is false. {stable} is true. "
                              f"If {issue} then {consequence}. ")
                    # Both sides must recognize uncertainty on disputed/derived claims.
                    for target in (issue, consequence):
                        result = talk.respond(application, "mochi-local",
                            f"Analyze text: {prefix}|| Question: Is {target} true?",
                            session_id="shadow-replay")
                        self.assertEqual(result["reasoning"]["status"], "contradictory")
                        self.assertIn(candidate.status(target), ("conflict", "unknown"))
                    # The current solver globally abstains: shadow can retain
                    # the disjoint supported claim without resolving the conflict.
                    result = talk.respond(application, "mochi-local",
                        f"Analyze text: {prefix}|| Question: Is {stable} true?",
                        session_id="shadow-replay")
                    self.assertEqual(result["reasoning"]["status"], "contradictory")
                    self.assertEqual(candidate.status(stable), "supported")
            self.assertEqual(application.runtime.memory.records_for_agent("mochi-local"), before)
