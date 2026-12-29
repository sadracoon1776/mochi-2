"""Tests for operator-gated host evidence acquisition."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mochi.evidence_acquisition import EvidenceAcquirer
from mochi.evidence_store import EvidenceStore
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore


class EvidenceAcquirerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = AgentWorkspace(
            AgentWorkspaceStore(Path(self.temp.name) / "workspace.json"), "evidence-agent",
        )
        self.calls = []
        def resolver(uri):
            self.calls.append(uri)
            return {
                "content": "The source explicitly states the acceptance requirement.",
                "canonical_uri": "https://example.test/requirements",
                "source_type": "web_page",
                "title": "Acceptance requirements",
            }
        self.acquirer = EvidenceAcquirer(self.workspace, {"approved-web": resolver})

    def tearDown(self):
        self.temp.cleanup()

    def test_acquires_and_persists_exact_resolver_content(self):
        result = self.acquirer.acquire(
            "approved-web", "https://example.test/request",
            operator_authorized=True,
        )
        self.assertEqual(self.calls, ["https://example.test/request"])
        self.assertEqual(result["source_trust"], "unverified")
        self.assertEqual(result["title"], "Acceptance requirements")
        snapshot = EvidenceStore(self.workspace).resolve(result["evidence_id"])
        self.assertEqual(snapshot["content"], "The source explicitly states the acceptance requirement.")
        self.assertEqual(snapshot["source_uri"], "https://example.test/requirements")
        self.assertEqual(snapshot["captured_by"], "approved-web")
        self.assertEqual(snapshot["sha256"], result["sha256"])

    def test_operator_approval_precedes_resolver_invocation(self):
        with self.assertRaises(PermissionError):
            self.acquirer.acquire(
                "approved-web", "https://example.test/request",
                operator_authorized=False,
            )
        self.assertEqual(self.calls, [])

    def test_unconfigured_resolver_is_rejected(self):
        with self.assertRaises(PermissionError):
            self.acquirer.acquire(
                "unapproved-web", "https://example.test/request",
                operator_authorized=True,
            )
        self.assertEqual(self.calls, [])

    def test_empty_or_malformed_source_is_rejected(self):
        bad = EvidenceAcquirer(
            self.workspace,
            {"empty": lambda uri: {"content": " ", "source_type": "web_page"}},
        )
        with self.assertRaises(ValueError):
            bad.acquire("empty", "https://example.test", operator_authorized=True)


if __name__ == "__main__":
    unittest.main()
