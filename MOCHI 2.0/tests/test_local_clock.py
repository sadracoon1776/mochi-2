import tempfile
import unittest
from datetime import datetime,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mochi.core import MemoryStore
from mochi_model import local_clock, memory


class LocalCalendarTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path=Path(directory.name)
        self.clock=local_clock.LocalClock(self.path/"local_clock.json")

    def test_local_day_rollover_and_persistent_zone(self):
        self.assertEqual(self.clock.name(),"system")
        self.clock.configure("UTC-05:00")
        reopened=local_clock.LocalClock(self.clock.path)
        point=datetime(2026,12,30,2,30,tzinfo=timezone.utc)
        self.assertEqual(reopened.local(point).day,29)
        self.assertEqual(reopened.day("tomorrow",point).isoformat(),"2026-12-30")
        self.assertEqual(reopened.day("yesterday",point).isoformat(),"2026-12-28")
        with self.assertRaises(ValueError):reopened.configure("UTC-99:00")
        self.assertEqual(reopened.name(),"UTC-05:00")

    def test_saved_dates_use_local_day_not_utc_day(self):
        store=MemoryStore(self.path/"memory.json")
        self.clock.configure("UTC-05:00")
        app=SimpleNamespace(runtime=SimpleNamespace(memory=store,consent_ledger=None))
        owner="mochi-local"
        with patch("mochi.core.utc_now",return_value="2026-12-30T02:30:00+00:00"):
            store.remember("I normally make coffee at seven",agent_id=owner,category="note")
            store.remember("private neighbor note",agent_id="other",category="note")
        with patch("mochi.core.utc_now",return_value="2026-12-30T10:30:00+00:00"):
            store.remember("The morning coffee is espresso",agent_id=owner,category="note")
        app.runtime.memory=MemoryStore(store.path)
        result=local_clock.recall_on(app,owner,"Recall on 2026-12-29: coffee")
        self.assertIn("normally make coffee",result)
        self.assertNotIn("espresso",result);self.assertNotIn("neighbor",result)
        self.assertIn("espresso",local_clock.recall_on(app,owner,"Recall on 2026-12-30: coffee"))
        app.runtime.consent_ledger=object()
        self.assertIn("requires authorized",local_clock.recall_on(app,owner,"Recall on 2026-12-29"))

    def test_natural_self_described_routine(self):
        self.assertEqual(memory.natural_note("I usually make tea at seven."),"I usually make tea at seven")
        self.assertEqual(memory.slot_value("My morning routine is tea and music"),("my morning routine","tea and music"))
        self.assertIsNone(memory.natural_note("Do I usually make tea?"))
