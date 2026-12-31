"""Regression tests for bounded, provenance-preserving memory archive imports."""
from __future__ import annotations

import hashlib
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from mochi.core import MAX_ARCHIVE_RECORDS, MAX_MEMORY_CONTENT_CHARS, MemoryStore, atomic_json_write


class MemoryArchiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="mochi-memory-test-")
        self.store = MemoryStore(Path(self.temporary.name) / "memory.json")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_conflicting_source_id_cannot_suppress_local_memory(self) -> None:
        local = self.store.remember(
            "The original local memory.", agent_id="local-agent", source="local"
        )
        incoming = [{
            "memory_id": local["memory_id"],
            "content": "A different imported memory.",
            "agent_id": "remote-agent",
            "source": "remote-archive",
        }]
        self.assertEqual(self.store.import_archive(incoming), 1)
        records = self.store.export_archive()
        imported = next(item for item in records if item["agent_id"] == "remote-agent")
        self.assertNotEqual(imported["memory_id"], "mem-shared")
        self.assertEqual(imported["source_memory_id"], local["memory_id"])
        self.assertEqual(imported["trust"], "untrusted")
        self.assertEqual(self.store.import_archive(incoming), 0)
        self.assertEqual(
            [item["content"] for item in self.store.recall_agent("local-agent")],
            ["The original local memory."],
        )

    def test_identical_archive_import_is_idempotent(self) -> None:
        incoming = [{
            "memory_id": "mem-remote",
            "content": "Remote memory.",
            "agent_id": "remote-agent",
            "source": "remote",
        }]
        self.assertEqual(self.store.import_archive(incoming), 1)
        self.assertEqual(self.store.import_archive(incoming), 0)

    def test_import_outer_whitespace_is_idempotent_without_extra_write(self) -> None:
        original = {
            "memory_id": "  padded-id  ", "content": "  A note. \n",
            "agent_id": "  remote-owner  ", "source": "\t remote-source  ",
        }
        canonical = {
            "memory_id": "padded-id", "content": "A note.",
            "agent_id": "remote-owner", "source": "remote-source",
        }
        # Both forms in the same archive are a single note, too.
        self.assertEqual(self.store.import_archive([original, canonical]), 1)
        first = self.store.export_archive()
        before = self.store.path.read_bytes()
        with patch("mochi.core.atomic_json_write") as writer:
            self.assertEqual(self.store.import_archive([original, canonical]), 0)
            writer.assert_not_called()
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertEqual(self.store.export_archive(), first)
        self.assertEqual({k:first[0][k] for k in canonical}, canonical)
        self.assertEqual(first[0]["trust"], "untrusted")

    def test_collision_alias_is_canonical_but_never_merges_distinct_identity(self) -> None:
        local=self.store.remember("Local note.",agent_id="local",source="local-src")
        note={"memory_id":local["memory_id"],"content":"  Imported note.  ",
              "agent_id":" remote ", "source":" source "}
        self.assertEqual(self.store.import_archive([note]),1)
        imported=next(r for r in self.store.export_archive() if r["agent_id"]=="remote")
        material="\0".join((local["memory_id"],"remote","source","Imported note."))
        self.assertEqual(imported["memory_id"],"mem-import-"+hashlib.sha256(material.encode()).hexdigest()[:24])
        self.assertEqual(imported["source_memory_id"],local["memory_id"])
        before=self.store.path.read_bytes()
        variants=[note,{"memory_id":local["memory_id"],"content":"Imported note.",
                        "agent_id":"remote","source":"source"}]
        with patch("mochi.core.atomic_json_write") as writer:
            self.assertEqual(self.store.import_archive(variants),0)
            writer.assert_not_called()
        self.assertEqual(self.store.path.read_bytes(),before)
        # Same original ID but a genuinely distinct owner, source, case or
        # internal wording remains a separate untrusted note.
        distinct=(
            {**note,"agent_id":"another-owner"},
            {**note,"source":"another-source"},
            {**note,"agent_id":"Remote"},
            {**note,"content":"Imported  note."},
            {**note,"memory_id":"another-note-id"},
        )
        self.assertEqual(self.store.import_archive(list(distinct)),len(distinct))
        self.assertEqual(self.store.import_archive(list(distinct)),0)
        found=self.store.export_archive()
        self.assertEqual(len(found),2+len(distinct))
        self.assertEqual(len({r["memory_id"] for r in found}),len(found))
        self.assertEqual(self.store.records_for_agent("local"),[local])
        self.assertEqual(self.store.records_for_agent("another-owner")[0]["trust"],"untrusted")
        self.assertTrue(any(r["memory_id"]=="another-note-id" for r in found))
        self.assertTrue(any(r["content"]=="Imported  note." for r in found))

    def test_exact_repeat_of_legacy_raw_alias_is_preserved(self) -> None:
        local=self.store.remember("Local note.",agent_id="local",source="local-src")
        raw={"memory_id":local["memory_id"],"content":" Imported legacy note. ",
             "agent_id":" remote ", "source":" legacy-source "}
        material="\0".join((raw["memory_id"],raw["agent_id"],raw["source"],raw["content"]))
        legacy_id="mem-import-"+hashlib.sha256(material.encode()).hexdigest()[:24]
        # Reproduce the previous release's persisted alias: old raw hash,
        # normalized fields. Preserve identity, timestamps and lineage.
        legacy={"memory_id":legacy_id,"source_memory_id":local["memory_id"],
                "content":"Imported legacy note.","agent_id":"remote","source":"legacy-source",
                "category":"general","trust":"untrusted","tags":[],
                "created_at":"2026-01-01T00:00:00Z","updated_at":"2026-01-01T00:00:00Z",
                "imported_at":"2026-01-01T00:00:00Z"}
        atomic_json_write(self.store.path,[local,legacy])
        before=self.store.path.read_bytes()
        with patch("mochi.core.atomic_json_write") as writer:
            self.assertEqual(self.store.import_archive([raw]),0)
            writer.assert_not_called()
        self.assertEqual(self.store.path.read_bytes(),before)
        self.assertEqual(self.store.export_archive(),[local,legacy])

    def test_archive_record_count_is_bounded(self) -> None:
        incoming = [{
            "memory_id": f"mem-{index}",
            "content": "x",
            "agent_id": "remote",
            "source": "test",
        } for index in range(MAX_ARCHIVE_RECORDS + 1)]
        with self.assertRaises(ValueError):
            self.store.import_archive(incoming)

    def test_total_archive_size_is_bounded(self) -> None:
        incoming = [{
            "memory_id": f"mem-{index}",
            "content": "x" * 3_000,
            "agent_id": "remote",
            "source": "test",
        } for index in range(800)]
        with self.assertRaises(ValueError):
            self.store.import_archive(incoming)

    def test_individual_memory_size_is_bounded(self) -> None:
        incoming = [{
            "memory_id": "mem-large",
            "content": "x" * (MAX_MEMORY_CONTENT_CHARS + 1),
            "agent_id": "remote",
            "source": "test",
        }]
        with self.assertRaises(ValueError):
            self.store.import_archive(incoming)


if __name__ == "__main__":
    unittest.main()
