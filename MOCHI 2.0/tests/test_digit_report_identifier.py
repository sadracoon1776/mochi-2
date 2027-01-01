"""Report identifiers are identifiers, never quantity qualifiers."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from mochi_model import deferred_recall
from mochi.knowledge_reconciliation import reviewed_relation
import test_reviewed_chat_reasoning as fixture

class DigitReportIdentityTests(unittest.TestCase):
    def test_exact_report_identifier_with_digits_only(self):
        for ident in ("123456789012","000000000001","101010101010","ab12cd34ef56"):
            self.assertEqual(reviewed_relation(f"Report {ident} is fictional."),("report-kind",ident,"fictional"))
            self.assertEqual(reviewed_relation(f"Report {ident} is a real incident."),("report-kind",ident,"real"))
        for text in ("Report 123456789012 is maybe fictional.","Report 123456789012 is fictional today.","Report 1234567890123 is fictional."):
            self.assertIsNone(reviewed_relation(text))
    def test_actual_digit_only_report_source_revalidation(self):
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups)
        owner="mochi-local";ident="123456789012"
        with patch.object(deferred_recall,"uuid4",return_value=SimpleNamespace(hex=ident+"abcdef"*4)):
            shown=h.ask("Oh that kid got hit by a bus.")["text"]
        self.assertIn(ident,shown)
        x=f"Report {ident} is fictional."
        h.admit(x,"https://fixture.example/fiction")
        self.assertIn("supported_reference",deferred_recall.source_update(h.app,owner,x))
        y=f"Report {ident} is a real incident."
        h.admit(y,"https://other.example/real")
        self.assertIn("conflicting_reference",h.ask(f"Recheck report {ident}")["text"])
