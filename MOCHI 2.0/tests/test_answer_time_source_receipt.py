"""Answer-time pack receipts do not relabel old answers after file changes."""
import hashlib
import json
import unittest
import test_bundled_packs as fixtures
from mochi_model import packs, server


class AnswerTimeSourceReceipt(unittest.TestCase):
    def setUp(self):
        self.h = fixtures.BundledPackTests()
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)

    def test_installed_edition_survives_external_revision(self):
        self.assertIn("I added", self.h.ask("Install bundled pack star-trek-data"))
        target = packs.folder(self.h.app) / "star-trek-data.json"
        original = json.loads(target.read_text())
        entry = next(e for e in original["knowledge"] if e["topic"] == "Datalore")
        digest = hashlib.sha256(entry["text"].encode()).hexdigest()
        first = self.h.ask_payload("Study star trek data: Datalore", session="receipt-old")
        self.assertIn(entry["text"], first["text"])
        original_bytes = self.h.app.runtime.memory.export_archive(agent_id=server.AGENT_ID)
        # Simulate an out-of-band editor. Normal pack installation already
        # clears session references and cannot produce this stale label.
        original["about"]["version"] = "2.0"
        entry["text"] = "Synthetic revised edition body."
        target.write_text(json.dumps(original))
        revised_bytes = target.read_bytes()
        receipt = self.h.ask_payload("where did that come from", session="receipt-old")["text"]
        self.assertIn("version 1.0", receipt)
        self.assertIn(digest, receipt)
        self.assertNotIn("version 2.0", receipt)
        self.assertNotIn("Synthetic revised edition body", receipt)
        self.assertIn("not a claim about the current file", receipt)
        self.assertNotIn(digest, self.h.ask_payload("where did that come from", session="other-receipt")["text"])
        self.h.ask_payload("Study star trek data: Datalore", session="receipt-new")
        new = self.h.ask_payload("where did that come from", session="receipt-new")["text"]
        self.assertIn("version 2.0", new)
        self.assertIn(hashlib.sha256(entry["text"].encode()).hexdigest(), new)
        self.assertNotIn(digest, new)
        self.assertEqual(target.read_bytes(), revised_bytes)
        self.assertEqual(self.h.app.runtime.memory.export_archive(agent_id=server.AGENT_ID), original_bytes)
        self.h.calls.assert_not_called()

    def test_bundled_hash_and_passage_only_on_source_request(self):
        pack = packs._bundled_pack("star-trek-data")
        entry = next(e for e in pack["knowledge"] if e["topic"] == "The Quality of Life")
        digest = hashlib.sha256(entry["text"].encode()).hexdigest()
        p = self.h.ask_payload("Study star trek data: The Quality of Life", session="bundled-receipt")
        self.assertNotIn(digest, p["display_text"])
        self.assertNotIn("SHA-256", p["display_text"])
        self.assertEqual(packs.saved(self.h.app), [])
        reply = self.h.ask_payload("where did that come from", session="bundled-receipt")["text"]
        self.assertIn(digest, reply)
        self.assertIn(packs.BUNDLED_PACKS["star-trek-data"][2], reply)
        self.h.ask_payload("Study star trek data: nonexistent episode 9999", session="bundled-receipt")
        self.assertNotIn(digest, self.h.ask_payload("where did that come from", session="bundled-receipt")["text"])
        self.h.calls.assert_not_called()


if __name__ == "__main__":
    unittest.main()
