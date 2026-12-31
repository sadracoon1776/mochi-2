"""Read only a bounded copy of the single-owner observation history."""
import json
import tempfile
import unittest
from pathlib import Path
from mochi.runtime_telemetry import RuntimeTelemetryCollector, MAX_EVENTS

class BoundedTelemetryView(unittest.TestCase):
    def test_single_owner_exact_order_after_ring_wrap_and_owner_addition(self):
        collector=RuntimeTelemetryCollector()
        for i in range(MAX_EVENTS//2+10):
            collector.task_started("a",i)
            collector.task_finished("a",outcome="completed")
        self.assertEqual(len(collector._events),MAX_EVENTS)
        def check(owner):
            for limit in (1,2,17,50,200):
                expected=[dict(x) for x in collector._events if x["agent_id"]==owner][-limit:]
                actual=collector.recent_events(owner,limit=limit)
                self.assertEqual(actual,expected)
                if actual:
                    actual[-1]["agent_id"]="changed-copy"
                    self.assertEqual(collector.recent_events(owner,limit=limit),expected)
        check("a");check("missing")
        collector.task_started("b",123)
        collector.task_finished("b",outcome="failed")
        check("a");check("b");check("missing")

    def test_single_owner_restart_exact_no_durable_write(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"telemetry.json"
            collector=RuntimeTelemetryCollector(path)
            for i in range(8):
                collector.task_started("a",i)
                collector.task_finished("a",outcome="completed")
            before=path.read_bytes()
            restarted=RuntimeTelemetryCollector(path)
            expected=json.loads(before)["events"]
            for n in (1,3,50,200):
                self.assertEqual(restarted.reflection_snapshot("a",limit=n)["recent_events"],expected[-n:])
                self.assertEqual(restarted.recent_events("not-a",limit=n),[])
            self.assertEqual(path.read_bytes(),before)

    def test_full_single_owner_history_not_iterated_for_small_view(self):
        class ObservedList(list):
            def __init__(self, events):
                super().__init__(events)
                self.items_seen=0
            def __iter__(self):
                for item in super().__iter__():
                    self.items_seen+=1
                    yield item
        collector=RuntimeTelemetryCollector()
        for i in range(50):
            collector.task_started("a",i)
            collector.task_finished("a",outcome="completed")
        history=ObservedList(collector._events)
        collector._events=history
        expected=history[-3:]
        self.assertEqual(collector.recent_events("a",limit=3),expected)
        self.assertEqual(history.items_seen,0)
        self.assertEqual(collector.recent_events("other",limit=3),[])
        self.assertEqual(history.items_seen,0)
