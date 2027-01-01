"""Connect live local route observations to readiness without extra probes.

All providers are synthetic. Exercise the real HTTP readiness endpoint and
independent provider-turn boundaries without owner state or network access.
"""
import os
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO

from mochi_model import brain
import test_capability_map as readiness_fixture


OWNER = "mochi-local"
MODEL = "fixture-local:latest"
ROSTER = {"models": [{"name": MODEL, "size": 100}]}
ANSWER = {"done_reason": "stop", "message": {"content": "Hello."}}


class CapabilityRoutingIntegration(unittest.TestCase):
    def setUp(self):
        self.fixture = readiness_fixture.CapabilityMapTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.app = self.fixture.app
        self.adapter = self.fixture.adapter
        self.adapter.choice = ("local", MODEL)
        env = patch.dict(os.environ, {
            "MOCHI_OFFLINE_LOCK": "0", "MOCHI_BRAIN": "ollama",
            "MOCHI_OLLAMA_MODEL": MODEL, "MOCHI_PROVIDER_MAX_CALLS": "4",
            "MOCHI_PROVIDER_MAX_INPUT_BYTES": "100000",
            "MOCHI_PROVIDER_MAX_OUTPUT_TOKENS": "3000",
            "MOCHI_PROVIDER_CHAT_MAX_TOKENS": "500",
        })
        env.start()
        self.addCleanup(env.stop)
        for var, value in ((brain._provider_budget, None), (brain._turn_roster, None),
                           (brain._native_foreground, False)):
            self.addCleanup(var.reset, var.set(value))

    def state(self):
        snapshot, _ = self.fixture.get("/capabilities")
        return snapshot["capabilities"]["local_ollama"]["state"]

    def test_explicit_model_selection_probes_once_and_readiness_never_probes(self):
        before = self.fixture.capture()
        with patch.object(brain, "_call", return_value=ROSTER) as call:
            text = brain.select(self.app, OWNER, MODEL)
            self.assertIn(MODEL, text)
            self.assertEqual(self.state(), "ready")
            call.assert_called_once_with("/api/tags")
        self.assertEqual(before, self.fixture.capture())

    def test_ordinary_roster_failure_and_recovery_update_hud_without_polling_provider(self):
        before = self.fixture.capture()
        with patch.object(brain, "_call", side_effect=[ROSTER, OSError("fixture offline"), ROSTER]) as call:
            self.assertEqual(self.state(), "unknown")
            for model, expected in ((MODEL, "ready"), (None, "unavailable"), (MODEL, "ready")):
                with brain.provider_turn():
                    self.assertEqual(brain.model(self.app, OWNER), model)
                    self.assertEqual(brain.model(self.app, OWNER), model)
                self.assertEqual(self.state(), expected)
            self.assertEqual(call.call_count, 3, "one fresh roster per turn")
        self.assertEqual(before, self.fixture.capture())

    def test_invalid_or_policy_disabled_selection_cannot_reuse_a_green_receipt(self):
        self.adapter.choice = ("local", "fixture-cloud:cloud")
        self.adapter._local_connection = ("fixture-cloud:cloud", True)
        with patch.object(brain, "_call", side_effect=AssertionError("must not probe")):
            self.assertIsNone(brain.model(self.app, OWNER))
            self.assertEqual(self.state(), "disabled")
            with patch.dict(os.environ, {"MOCHI_OFFLINE_LOCK": "1", "MOCHI_ALLOW_LOCAL_OLLAMA": "0"}):
                self.assertIsNone(brain.model(self.app, OWNER))
                self.assertEqual(self.state(), "disabled")

    def test_configured_limits_are_shared_and_read_only(self):
        with patch.dict(os.environ, {"MOCHI_PROVIDER_MAX_CALLS": "2",
                                     "MOCHI_PROVIDER_MAX_INPUT_BYTES": "1234",
                                     "MOCHI_PROVIDER_MAX_OUTPUT_TOKENS": "invalid"}):
            expected = {"calls": 2, "input_bytes": 1234, "output_tokens": 0}
            with patch.object(brain, "_call", side_effect=AssertionError("must not probe")):
                status, _ = self.fixture.get("/capabilities")
                connector, _ = self.fixture.get("/connectors")
            self.assertEqual(status.get("provider_turn_limits"), expected)
            self.assertEqual(connector.get("provider_turn_limits"), expected)
            with brain.provider_turn():
                self.assertEqual(brain._provider_budget.get(), expected)

    def test_independent_calls_do_not_inherit_exhausted_turn_budget(self):
        with patch.dict(os.environ, {"MOCHI_PROVIDER_MAX_CALLS": "1"}), \
                patch.object(brain, "_call", return_value=ANSWER) as call:
            self.assertEqual(brain.ask(MODEL, "System", "Hello"), "Hello.")
            self.assertIsNone(brain._provider_budget.get())
            self.assertEqual(brain.ask(MODEL, "System", "Hello"), "Hello.")
            self.assertEqual(call.call_count, 2)
        self.assertIsNone(brain._provider_budget.get())

    def test_nested_turn_cannot_refill_budget_and_exception_restores_parent(self):
        with patch.dict(os.environ, {"MOCHI_PROVIDER_MAX_CALLS": "1"}), \
                patch.object(brain, "_call", return_value=ANSWER) as call, redirect_stdout(StringIO()):
            with brain.provider_turn():
                outer = brain._provider_budget.get()
                self.assertEqual(brain.ask(MODEL, "System", "Hello"), "Hello.")
                with self.assertRaises(RuntimeError):
                    with brain.provider_turn():
                        self.assertIsNone(brain.ask(MODEL, "System", "Hello"))
                        raise RuntimeError("synthetic failure")
                self.assertIs(brain._provider_budget.get(), outer)
                self.assertIsNone(brain.ask(MODEL, "System", "Hello"))
            self.assertEqual(call.call_count, 1)
        self.assertIsNone(brain._provider_budget.get())

    def test_native_foreground_cannot_be_relaxed_by_nested_helpers(self):
        with patch.object(brain, "_call", side_effect=AssertionError("provider forbidden")):
            with brain.provider_turn(native_only=True):
                with brain.provider_turn():
                    self.assertIsNone(brain.model(self.app, OWNER))
                    self.assertIsNone(brain.ask(MODEL, "System", "Hello"))
        self.assertFalse(brain._native_foreground.get())

    def test_ordinary_generation_and_fallback_share_live_readiness(self):
        class Fallback:
            def generate(self, **kwargs):
                return "Hello."
        self.adapter.fallback = Fallback()
        def provider(path, body=None, timeout=2):
            return ROSTER if path == "/api/tags" else ANSWER
        with patch.object(brain, "_call", side_effect=provider) as call:
            with brain.provider_turn():
                self.assertEqual(self.adapter.generate(system_prompt="System", message="Hello"), "Hello.")
            self.assertEqual(self.state(), "ready")
            self.assertEqual([c.args[0] for c in call.call_args_list], ["/api/tags", "/api/chat"])
        with patch.object(brain, "_call", side_effect=OSError("fixture offline")) as call:
            with brain.provider_turn():
                self.assertEqual(self.adapter.generate(system_prompt="System", message="Hello"), "Hello.")
            self.assertEqual(self.state(), "unavailable")
            call.assert_called_once_with("/api/tags")

    def test_policy_change_during_probe_cannot_return_local_route(self):
        def change(_path):
            os.environ["MOCHI_OFFLINE_LOCK"] = "1"
            os.environ["MOCHI_ALLOW_LOCAL_OLLAMA"] = "0"
            return ROSTER
        with brain.provider_turn(), patch.object(brain, "_call", side_effect=change):
            self.assertIsNone(brain.model(self.app, OWNER))
        self.assertEqual(self.state(), "disabled")

    def test_selection_change_during_probe_cannot_attach_old_receipt(self):
        def change(_path):
            self.adapter.choice = ("local", "different:latest")
            return ROSTER
        with brain.provider_turn(), patch.object(brain, "_call", side_effect=change):
            self.assertIsNone(brain.model(self.app, OWNER))
        self.assertEqual(self.state(), "unknown")


if __name__ == "__main__":
    unittest.main()
