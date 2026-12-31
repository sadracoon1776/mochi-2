"""Tests for privacy-minimal runtime task telemetry."""

import json
import tempfile
import unittest
from pathlib import Path

from mochi.runtime_telemetry import RuntimeTelemetryCollector, performance_turn, provider_observation, _zero_turn


class RuntimeTelemetryCollectorTests(unittest.TestCase):
    def setUp(self):
        self.collector = RuntimeTelemetryCollector()

    def test_tracks_task_lifecycle_without_storing_content(self):
        started = self.collector.task_started("agent-a", 123)
        self.assertEqual(started["active_tasks"], 1)
        self.assertEqual(started["started_tasks"], 1)
        self.assertEqual(started["total_input_characters"], 123)
        self.assertNotIn("task", started)
        completed = self.collector.task_finished("agent-a", outcome="completed")
        self.assertEqual(completed["active_tasks"], 0)
        self.assertEqual(completed["completed_tasks"], 1)

    def test_tracks_concurrency_and_failure_separately(self):
        self.collector.task_started("agent-a", 10)
        self.collector.task_started("agent-a", 20)
        self.collector.task_finished("agent-a", outcome="failed")
        state = self.collector.snapshot("agent-a")
        self.assertEqual(state["active_tasks"], 1)
        self.assertEqual(state["max_concurrent_tasks"], 2)
        self.assertEqual(state["failed_tasks"], 1)
        self.assertEqual(state["completed_tasks"], 0)

    def test_agents_are_isolated(self):
        self.collector.task_started("agent-a", 10)
        self.assertEqual(self.collector.snapshot("agent-b")["active_tasks"], 0)

    def test_rejects_invalid_events(self):
        for count in (-1, True, 1.5):
            with self.subTest(count=count), self.assertRaises(ValueError):
                self.collector.task_started("agent-a", count)
        with self.assertRaises(ValueError):
            self.collector.task_finished("agent-a", outcome="completed")
        with self.assertRaises(ValueError):
            self.collector.task_started("agent-a", 1)
            self.collector.task_finished("agent-a", outcome="unknown")

    def test_persists_owner_scoped_privacy_minimal_events(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "telemetry.json"
            collector = RuntimeTelemetryCollector(path)
            collector.task_started("agent-a", 42)
            collector.task_finished("agent-a", outcome="completed")
            collector.task_started("agent-b", 9)
            restarted = RuntimeTelemetryCollector(path)

            report = restarted.reflection_snapshot("agent-a")
            self.assertEqual(report["metrics"]["completed_tasks"], 1)
            self.assertEqual(len(report["recent_events"]), 2)
            self.assertTrue(all(item["agent_id"] == "agent-a" for item in report["recent_events"]))
            self.assertEqual(
                report["privacy_policy"],
                "no_task_text_prompts_model_responses_memories_or_evidence_contents",
            )
            self.assertFalse(report["automatic_trust_change"])
            self.assertNotIn("agent-b", json.dumps(report))
            raw = path.read_text(encoding="utf-8")
            for secret in ("private prompt text", "model response", "memory contents"):
                self.assertNotIn(secret, raw)

    def test_persisted_telemetry_rejects_malformed_owner_records(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "telemetry.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "agents": {"agent-a": {"active_tasks": -1}},
                "events": [],
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                RuntimeTelemetryCollector(path)

    def test_recent_event_limit_is_bounded(self):
        with self.assertRaises(ValueError):
            self.collector.recent_events("agent-a", limit=201)

    def test_rejects_unbalanced_completion(self):
        with self.assertRaises(ValueError):
            self.collector.task_finished("agent-a", outcome="failed")

    def test_performance_counts_usage_and_retries_without_retaining_content(self):
        from unittest.mock import patch
        from mochi_model import brain
        result = {"message": {"content": "Synthetic private text"}, "prompt_eval_count": 125, "eval_count": 19,
                  "api_key": "DO_NOT_STORE"}
        with performance_turn(self.collector, "mochi-local") as observation:
            with patch.object(brain, "_locked", return_value=False), patch.object(brain, "_call", return_value=result):
                self.assertEqual(brain.ask("local-test:1b", "private instruction", "private prompt", review=False),
                                 "Synthetic private text")
                with patch.object(brain, "_call", side_effect=OSError("secret error text")):
                    self.assertIsNone(brain.ask("local-test:1b", "private instruction", "private prompt", review=True))
            observation["lane"]="local_other"
        snapshot=self.collector.performance_snapshot("mochi-local")
        self.assertEqual(snapshot["turns"], 1)
        self.assertEqual(snapshot["provider_attempts"], 2)
        self.assertEqual(snapshot["provider_transport_failures"], 1)
        self.assertEqual(snapshot["provider_input_tokens"], 125)
        self.assertEqual(snapshot["provider_output_tokens"], 19)
        self.assertEqual(snapshot["provider_usage_reported"], 1)
        self.assertEqual(snapshot["review_attempts"], 1)
        self.assertEqual(snapshot["lanes"]["provider"], 1)
        for secret in ("Synthetic private text","private prompt","private instruction","DO_NOT_STORE","secret error text","local-test"):
            self.assertNotIn(secret, json.dumps(snapshot))
        self.assertFalse(snapshot["automatic_routing_change"])
        self.assertFalse(snapshot["automatic_trust_change"])

    def test_private_and_nonowner_turns_and_missing_usage(self):
        prior=self.collector.performance_snapshot("mochi-local")
        with performance_turn(self.collector,"mochi-local") as observation:
            provider_observation({"prompt_eval_count":100,"eval_count":5}, duration_us=800)
            observation["include"]=False
        with performance_turn(self.collector,"other-agent") as observation:
            self.assertIsNone(observation)
            provider_observation({"prompt_eval_count":100,"eval_count":5}, duration_us=800)
        self.assertEqual(self.collector.performance_snapshot("mochi-local")["turns"], prior["turns"])
        with self.assertRaises(PermissionError):
            self.collector.performance_snapshot("other-agent")
        with performance_turn(self.collector,"mochi-local") as observation:
            for malformed in ({}, {"prompt_eval_count":True,"eval_count":7}, {"prompt_eval_count":-1,"eval_count":3},
                              {"prompt_eval_count":12,"eval_count":"4"}, {"prompt_eval_count":100000001,"eval_count":2}):
                provider_observation(malformed,duration_us=100)
            observation["lane"]="local_other"
        r=self.collector.performance_snapshot("mochi-local")
        self.assertEqual(r["provider_attempts"],5)
        self.assertEqual(r["provider_usage_missing"],5)
        self.assertEqual(r["provider_input_tokens"],0)
        self.assertEqual(r["provider_output_tokens"],0)

    def test_fault_receipts_are_bounded_owner_only_and_not_persisted(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "telemetry.json"
            c=RuntimeTelemetryCollector(path)
            c.task_started("mochi-local", 1);c.task_finished("mochi-local",outcome="completed")
            old=path.read_bytes()
            old_perf=c.performance_snapshot("mochi-local")["turns"]
            c.record_internal_fault("mochi-local", "memory_control_guard_collision")
            c.record_internal_fault("mochi-local", "memory_write_unverified")
            with self.assertRaises(ValueError):
                c.record_internal_fault("mochi-local", "raw private error")
            with self.assertRaises(PermissionError):
                c.record_internal_fault("visitor", "memory_write_not_saved")
            with self.assertRaises(PermissionError):
                c.internal_fault_snapshot("visitor")
            report=c.internal_fault_snapshot("mochi-local")
            self.assertEqual(report, {"memory_control_guard_collision":1, "memory_write_not_saved":0,
                                      "memory_write_unverified":1})
            self.assertEqual(path.read_bytes(),old)
            self.assertEqual(c.performance_snapshot("mochi-local")["turns"],old_perf)
            self.assertFalse(any(RuntimeTelemetryCollector(path).internal_fault_snapshot("mochi-local").values()))

    def test_performance_aggregate_never_changes_durable_task_store(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"telemetry.json"
            c=RuntimeTelemetryCollector(path)
            c.task_started("mochi-local", 10);c.task_finished("mochi-local",outcome="completed")
            initial=path.read_bytes()
            for _ in range(50):
                with performance_turn(c,"mochi-local") as observation:
                    observation["lane"]="deterministic"
            self.assertEqual(path.read_bytes(),initial)
            self.assertEqual(c.performance_snapshot("mochi-local")["lanes"]["deterministic"],50)
            self.assertEqual(RuntimeTelemetryCollector(path).performance_snapshot("mochi-local")["turns"],0)
            with self.assertRaises(ValueError):
                c.record_performance({**_zero_turn(),"secret":"content"}, lane="provider", wall_us=1,cpu_us=1)


if __name__ == "__main__":
    unittest.main()
