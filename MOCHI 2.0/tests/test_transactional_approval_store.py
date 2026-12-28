"""Tests for atomic SQLite approval consumption and staging."""
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mochi.transactional_approval_store import TransactionalApprovalStore


class TransactionalApprovalStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = TransactionalApprovalStore(Path(self.temp.name) / "approval.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def stage(self, nonce="nonce-0123456789abcdef", quarantine_id="agent-a:lesson:one"):
        return self.store.stage_once(
            nonce=nonce,
            reviewer_id="operator-1",
            quarantine_id=quarantine_id,
            lesson="A lesson to review.",
            evidence="Signed approval.",
        )

    def test_legacy_schema_migrates_without_losing_pending_lessons(self):
        path = Path(self.temp.name) / "legacy.sqlite3"
        db = sqlite3.connect(path)
        try:
            db.execute("""CREATE TABLE pending_lessons (
                lesson_id TEXT PRIMARY KEY, lesson TEXT NOT NULL, category TEXT NOT NULL,
                source TEXT NOT NULL UNIQUE, evidence TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status = 'pending_review'),
                created_at TEXT NOT NULL, reviewed_at TEXT
            )""")
            db.execute(
                """INSERT INTO pending_lessons
                (lesson_id, lesson, category, source, evidence, status, created_at, reviewed_at)
                VALUES (?, ?, ?, ?, ?, 'pending_review', ?, NULL)""",
                ("legacy-lesson", "Keep this lesson.", "general", "legacy:source", "legacy evidence", "2026-01-01T00:00:00+00:00"),
            )
            db.commit()
        finally:
            db.close()

        migrated = TransactionalApprovalStore(path)
        lesson = migrated.get("legacy-lesson")
        self.assertEqual(lesson["lesson"], "Keep this lesson.")
        self.assertEqual(lesson["origin"], "operator_approval")
        self.assertEqual(lesson["proposed_by"], "operator")
        self.assertEqual(lesson["trust"], "untrusted")

    def test_nonce_and_pending_lesson_are_committed_together(self):
        item = self.stage()
        self.assertEqual(item["status"], "pending_review")
        self.assertTrue(self.store.has_nonce("nonce-0123456789abcdef"))
        self.assertEqual(len(self.store.list()), 1)

    def test_replay_is_rejected_without_duplicate_lesson(self):
        self.stage()
        with self.assertRaises(PermissionError):
            self.stage()
        self.assertEqual(len(self.store.list()), 1)

    def test_duplicate_candidate_rolls_back_new_nonce(self):
        self.stage()
        with self.assertRaises(ValueError):
            self.stage(nonce="nonce-abcdef0123456789")
        self.assertFalse(self.store.has_nonce("nonce-abcdef0123456789"))
        self.assertEqual(len(self.store.list()), 1)

    def test_concurrent_replay_allows_exactly_one_commit(self):
        def attempt():
            try:
                self.stage()
                return "committed"
            except PermissionError:
                return "rejected"
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: attempt(), range(2)))
        self.assertEqual(sorted(outcomes), ["committed", "rejected"])
        self.assertEqual(len(self.store.list()), 1)

    def test_agent_proposal_is_untrusted_and_pending(self):
        item = self.store.propose_lesson(proposal_id="proposal-001", proposed_by="mochi", lesson="Check assumptions against evidence.", category="reasoning", evidence="Bounded interaction.")
        self.assertEqual(item["status"], "pending_review")
        self.assertEqual(item["trust"], "untrusted")
        self.assertEqual(item["origin"], "agent_proposal")
        self.assertEqual(self.store.accepted_lessons(), [])
        self.assertFalse(self.store.has_nonce("proposal-001"))

    def test_duplicate_agent_proposal_is_rejected(self):
        args = dict(proposal_id="proposal-duplicate", proposed_by="mochi", lesson="A candidate lesson.")
        self.store.propose_lesson(**args)
        with self.assertRaises(ValueError): self.store.propose_lesson(**args)
        self.assertEqual(len(self.store.list(status="pending_review")), 1)

    def test_proposal_fields_are_bounded(self):
        with self.assertRaises(ValueError): self.store.propose_lesson(proposal_id="too-long", proposed_by="mochi", lesson="x" * 20001)
        with self.assertRaises(ValueError): self.store.propose_lesson(proposal_id="", proposed_by="mochi", lesson="A lesson.")
        self.assertEqual(self.store.list(), [])

    def test_proposal_needs_human_decision_before_acceptance(self):
        item = self.store.propose_lesson(proposal_id="proposal-review", proposed_by="mochi", lesson="A proposed lesson.")
        self.assertEqual(self.store.accepted_lessons(), [])
        self.store.review_once(nonce="signed-review-nonce-123", reviewer_id="operator-1", lesson_id=item["lesson_id"], decision="accepted", note="Reviewed.")
        self.assertEqual(len(self.store.accepted_lessons()), 1)
    def test_human_decision_is_recorded_once(self):
        item = self.stage()
        result = self.store.review_once(nonce="decision-nonce-012345", reviewer_id="operator-1", lesson_id=item["lesson_id"], decision="accepted", note="Reviewed.")
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(self.store.list()[0]["status"], "accepted")
        self.assertEqual(len(self.store.list(status="pending_review")), 0)

    def test_decision_failure_rolls_back_consumed_nonce(self):
        item = self.stage()
        db = self.store._connect()
        try:
            db.execute("""
                CREATE TRIGGER reject_test_decision
                BEFORE INSERT ON lesson_decisions
                BEGIN
                    SELECT RAISE(ABORT, 'simulated interrupted decision write');
                END
            """)
        finally:
            db.close()

        with self.assertRaisesRegex(sqlite3.IntegrityError, "simulated interrupted"):
            self.store.review_once(
                nonce="decision-failure-nonce",
                reviewer_id="operator-1",
                lesson_id=item["lesson_id"],
                decision="accepted",
                note="Must not partially commit.",
            )

        self.assertFalse(self.store.has_nonce("decision-failure-nonce"))
        self.assertEqual(self.store.list()[0]["status"], "pending_review")

    def test_staging_failure_rolls_back_consumed_nonce(self):
        db = self.store._connect()
        try:
            db.execute("""
                CREATE TRIGGER reject_test_lesson
                BEFORE INSERT ON pending_lessons
                BEGIN
                    SELECT RAISE(ABORT, 'simulated interrupted staging write');
                END
            """)
        finally:
            db.close()

        with self.assertRaisesRegex(sqlite3.IntegrityError, "simulated interrupted"):
            self.stage(nonce="staging-failure-nonce", quarantine_id="candidate-failure")

        self.assertFalse(self.store.has_nonce("staging-failure-nonce"))
        self.assertEqual(self.store.list(), [])

    def test_second_decision_is_rejected_and_nonce_rolls_back(self):
        item = self.stage()
        self.store.review_once(nonce="decision-nonce-012345", reviewer_id="operator-1", lesson_id=item["lesson_id"], decision="rejected", note="Not supported.")
        with self.assertRaises(PermissionError):
            self.store.review_once(nonce="decision-nonce-abcdef", reviewer_id="operator-1", lesson_id=item["lesson_id"], decision="accepted", note="Changed mind.")
        self.assertFalse(self.store.has_nonce("decision-nonce-abcdef"))
        self.assertEqual(self.store.list()[0]["status"], "rejected")

    def test_proposal_export_restore_round_trip_is_idempotent(self):
        self.store.propose_lesson(
            proposal_id="round-trip-001",
            proposed_by="mochi",
            lesson="Preserve proposal metadata.",
            category="reasoning",
            evidence="Observed test case.",
        )
        exported = self.store.export_pending_proposals()
        self.assertEqual(len(exported), 1)
        self.assertEqual(self.store.restore_pending_proposals(exported), {"imported": 0, "skipped": 1})

        restored_store = TransactionalApprovalStore(Path(self.temp.name) / "restored.sqlite3")
        self.assertEqual(restored_store.restore_pending_proposals(exported), {"imported": 1, "skipped": 0})
        self.assertEqual(restored_store.export_pending_proposals(), exported)
        restored = restored_store.list(status="pending_review")
        self.assertEqual(len(restored), 1)
        self.assertEqual(restored[0]["origin"], "agent_proposal")
        self.assertEqual(restored[0]["trust"], "untrusted")

    def test_proposal_import_rolls_back_earlier_rows_on_conflict(self):
        self.store.propose_lesson(
            proposal_id="already-here",
            proposed_by="mochi",
            lesson="Original content.",
            category="general",
            evidence="Original evidence.",
        )
        conflict = self.store.export_pending_proposals()[0]
        conflict["lesson"] = "Tampered content."
        fresh = {
            "proposal_id": "must-rollback",
            "proposed_by": "mochi",
            "lesson": "This must not remain imported.",
            "category": "reasoning",
            "evidence": "Fresh evidence.",
            "created_at": "2026-12-27T00:00:00+00:00",
        }

        with self.assertRaisesRegex(ValueError, "conflicting content or provenance"):
            self.store.restore_pending_proposals([fresh, conflict])

        remaining = self.store.list(status="pending_review")
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["lesson"], "Original content.")
        self.assertFalse(any(item["lesson"] == fresh["lesson"] for item in remaining))

    def test_approval_state_survives_store_reopen(self):
        staged = self.stage(
            nonce="reopen-stage-nonce",
            quarantine_id="reopen-candidate",
        )
        proposal = self.store.propose_lesson(
            proposal_id="reopen-proposal",
            proposed_by="mochi",
            lesson="A proposal must remain untrusted after restart.",
            category="continuity",
            evidence="Restart regression test.",
        )
        self.store.review_once(
            nonce="reopen-decision-nonce",
            reviewer_id="operator-1",
            lesson_id=staged["lesson_id"],
            decision="accepted",
            note="Approved before restart.",
        )

        reopened = TransactionalApprovalStore(self.store.path)

        self.assertTrue(reopened.has_nonce("reopen-stage-nonce"))
        self.assertTrue(reopened.has_nonce("reopen-decision-nonce"))
        self.assertEqual(reopened.get(staged["lesson_id"])["status"], "accepted")
        self.assertEqual(
            reopened.get(staged["lesson_id"])["decision_note"],
            "Approved before restart.",
        )
        restored_proposal = reopened.get(proposal["lesson_id"])
        self.assertEqual(restored_proposal["status"], "pending_review")
        self.assertEqual(restored_proposal["trust"], "untrusted")
        self.assertEqual(
            reopened.export_pending_proposals()[0]["proposal_id"],
            "reopen-proposal",
        )
        with self.assertRaises(PermissionError):
            reopened.stage_once(
                nonce="reopen-stage-nonce",
                reviewer_id="operator-1",
                quarantine_id="another-candidate",
                lesson="Replay must remain blocked.",
                evidence="After reopening.",
            )


    def test_lesson_listing_rejects_corrupted_persisted_content(self):
        item = self.stage(
            nonce="corrupt-list-nonce",
            quarantine_id="corrupt-list-candidate",
        )
        self.store.review_once(
            nonce="corrupt-list-decision",
            reviewer_id="operator-1",
            lesson_id=item["lesson_id"],
            decision="accepted",
            note="Reviewed.",
        )
        db = self.store._connect()
        try:
            db.execute(
                "UPDATE pending_lessons SET lesson = ? WHERE lesson_id = ?",
                (sqlite3.Binary(b"corrupted lesson"), item["lesson_id"]),
            )
        finally:
            db.close()

        with self.assertRaisesRegex(ValueError, "fields must be text"):
            self.store.accepted_lessons()

    def test_proposal_export_rejects_tampered_trust_and_review_state(self):
        for column, value in (("trust", "trusted"), ("origin", "operator_approval")):
            with self.subTest(column=column):
                store = TransactionalApprovalStore(Path(self.temp.name) / (column + ".sqlite3"))
                store.propose_lesson(
                    proposal_id="tampered-" + column,
                    proposed_by="mochi",
                    lesson="A proposal must not disappear silently.",
                )
                db = store._connect()
                try:
                    db.execute(
                        f"UPDATE pending_lessons SET {column} = ? WHERE source = ?",
                        (value, "agent_proposal:mochi:tampered-" + column),
                    )
                finally:
                    db.close()
                with self.assertRaisesRegex(ValueError, "trust or review state"):
                    store.export_pending_proposals()

        reviewed = TransactionalApprovalStore(Path(self.temp.name) / "reviewed.sqlite3")
        proposal = reviewed.propose_lesson(
            proposal_id="reviewed-proposal",
            proposed_by="mochi",
            lesson="A reviewed proposal must not be exported.",
        )
        db = reviewed._connect()
        try:
            db.execute(
                "INSERT INTO lesson_decisions(lesson_id, decision, reviewer_id, note, decided_at) "
                "VALUES (?, 'accepted', 'operator-1', 'Reviewed.', '2026-12-27T00:00:00+00:00')",
                (proposal["lesson_id"],),
            )
        finally:
            db.close()
        self.assertEqual(reviewed.export_pending_proposals(), [])

    def test_proposal_export_rejects_non_text_persisted_fields(self):
        self.store.propose_lesson(
            proposal_id="corrupt-evidence",
            proposed_by="mochi",
            lesson="A valid proposal.",
            evidence="Valid evidence.",
        )
        db = self.store._connect()
        try:
            db.execute(
                "UPDATE pending_lessons SET evidence = ? WHERE source = ?",
                (sqlite3.Binary(b"not text"), "agent_proposal:mochi:corrupt-evidence"),
            )
        finally:
            db.close()

        with self.assertRaisesRegex(ValueError, "fields must be text"):
            self.store.export_pending_proposals()

    def test_proposal_export_rejects_invalid_persisted_timestamp(self):
        self.store.propose_lesson(
            proposal_id="corrupt-time",
            proposed_by="mochi",
            lesson="A valid proposal.",
        )
        db = self.store._connect()
        try:
            db.execute(
                "UPDATE pending_lessons SET created_at = ? WHERE source = ?",
                ("not-a-timestamp", "agent_proposal:mochi:corrupt-time"),
            )
        finally:
            db.close()

        with self.assertRaisesRegex(ValueError, "timestamp is invalid"):
            self.store.export_pending_proposals()

    def test_proposal_restore_rejects_changed_creation_timestamp(self):
        self.store.propose_lesson(
            proposal_id="timestamp-conflict",
            proposed_by="mochi",
            lesson="Same lesson.",
            category="general",
            evidence="Same evidence.",
        )
        exported = self.store.export_pending_proposals()
        changed = [dict(exported[0], created_at="2026-01-01T00:00:00+00:00")]
        with self.assertRaisesRegex(ValueError, "conflicting content or provenance"):
            self.store.restore_pending_proposals(changed)

    def test_approval_identity_fields_are_bounded(self):
        oversized = "x" * 257
        with self.assertRaisesRegex(ValueError, "identity fields"):
            self.store.stage_once(
                nonce=oversized,
                reviewer_id="operator-1",
                quarantine_id="candidate-1",
                lesson="A valid lesson.",
                evidence="Evidence.",
            )
        with self.assertRaisesRegex(ValueError, "identity fields"):
            self.store.stage_once(
                nonce="bounded-stage-nonce",
                reviewer_id="operator-1",
                quarantine_id=oversized,
                lesson="A valid lesson.",
                evidence="Evidence.",
            )
        staged = self.stage(
            nonce="bounded-review-stage",
            quarantine_id="bounded-review-candidate",
        )
        for nonce, reviewer_id, lesson_id in (
            ("y" * 257, "operator-1", staged["lesson_id"]),
            ("bounded-review-nonce", "r" * 129, staged["lesson_id"]),
            ("bounded-review-nonce-2", "operator-1", "l" * 129),
        ):
            with self.subTest(nonce_length=len(nonce), reviewer_length=len(reviewer_id), lesson_id_length=len(lesson_id)):
                with self.assertRaisesRegex(ValueError, "identity fields"):
                    self.store.review_once(
                        nonce=nonce,
                        reviewer_id=reviewer_id,
                        lesson_id=lesson_id,
                        decision="accepted",
                        note="Reviewed.",
                    )
        self.assertEqual(self.store.list()[0]["status"], "pending_review")
        self.assertFalse(self.store.has_nonce("bounded-review-nonce"))

    def test_invalid_content_is_rejected_before_transaction(self):
        with self.assertRaises(ValueError):
            self.store.stage_once(
                nonce="nonce-invalid-content",
                reviewer_id="operator-1",
                quarantine_id="candidate-1",
                lesson=" ",
                evidence="",
            )
        self.assertFalse(self.store.has_nonce("nonce-invalid-content"))


if __name__ == "__main__":
    unittest.main()
