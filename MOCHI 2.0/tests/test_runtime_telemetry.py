"""Tests for privacy-minimal runtime task telemetry."""

import json
import tempfile
import unittest
from pathlib import Path

from mochi.runtime_telemetry import RuntimeTelemetryCollector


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


if __name__ == "__main__":
    unittest.main()
