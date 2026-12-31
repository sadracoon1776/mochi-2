"""Storage pressure is isolated from durable knowledge and owner identity."""
import errno
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from mochi_model import dictionary, reference_cache


class StorageBalanceTest(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root=Path(folder.name)/"cache"
        root.mkdir(mode=0o700)
        fixture=patch.object(reference_cache,"_root",return_value=root)
        fixture.start()
        self.addCleanup(fixture.stop)
        dictionary._database.cache_clear()
        dictionary._pressure = False
        dictionary._balance_turns = 0

    def tearDown(self):
        dictionary._database.cache_clear()
        dictionary._pressure = False
        dictionary._balance_turns = 0

    def test_preflight_blocks_write(self):
        with patch.object(dictionary, "_available", return_value=1), patch.object(dictionary, "unpack") as unpack:
            self.assertIn("Not enough temporary storage", dictionary.handle("Define: meticulous"))
            unpack.assert_not_called()

    def test_race_during_write_is_actionable(self):
        with patch.object(dictionary, "_available", return_value=2**30), patch.object(dictionary, "unpack", side_effect=OSError(errno.ENOSPC, "full")):
            self.assertIn("Not enough temporary storage", dictionary.handle("Define: meticulous"))

    def test_healthy_cache_under_pressure_is_retained(self):
        expected = dictionary.lookup("meticulous")
        _, path = dictionary._database()
        with patch.object(dictionary, "_available", return_value=0), patch.object(dictionary, "unpack") as unpack:
            self.assertEqual(dictionary.balance_snapshot()["pressure"], "low")
            self.assertEqual(dictionary.lookup("meticulous"), expected)
            unpack.assert_not_called()
            self.assertTrue(path.is_file())

    def test_missing_copy_recovers_only_on_demand(self):
        expected = dictionary.lookup("meticulous")
        _, path = dictionary._database()
        path.unlink()  # This test owns this temporary copy, never the source.
        with patch.object(dictionary, "unpack", wraps=dictionary.unpack) as unpack:
            self.assertEqual(dictionary.balance_snapshot()["cache"], "invalidated")
            unpack.assert_not_called()
            self.assertEqual(dictionary.lookup("meticulous"), expected)
            unpack.assert_called_once()

    def test_changed_copy_rebuilds_verified_source(self):
        expected = dictionary.lookup("meticulous")
        _, path = dictionary._database()
        with path.open("ab") as stream:
            stream.write(b"test-only corruption")
        self.assertEqual(dictionary.lookup("meticulous"), expected)

    def test_rehab_observer_does_not_refresh(self):
        with patch.object(dictionary, "_available", return_value=0):
            dictionary.balance_snapshot()
        with patch.object(dictionary, "_available", side_effect=AssertionError("observer did filesystem work")):
            self.assertEqual(dictionary.last_balance()["pressure"], "low")

    def test_periodic_cold_check_does_not_unpack(self):
        with patch.object(dictionary, "unpack") as unpack:
            for _ in range(dictionary.BALANCE_INTERVAL - 1):
                self.assertIsNone(dictionary.tick_balance())
            self.assertEqual(dictionary.tick_balance()["cache"], "cold")
            unpack.assert_not_called()

    def test_pressure_hysteresis(self):
        required = dictionary._manifest()["database_bytes"] + dictionary.SPACE_RESERVE
        with patch.object(dictionary, "_available", side_effect=[0, required + 1, required * 2]):
            statuses = [dictionary.balance_snapshot()["pressure"] for _ in range(3)]
        self.assertEqual(statuses, ["low", "low", "normal"])
