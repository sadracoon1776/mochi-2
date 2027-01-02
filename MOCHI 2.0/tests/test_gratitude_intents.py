"""Native gratitude recognizes explicit reports without expanding authority."""
import unittest
from mochi.personality import explicit_self_report
import test_explicit_affect as fixture

# Held out from the exploratory twelve prompts; no user data or religious rule.
TARGETS = (
    ("I feel deeply grateful for the assistance.", "acknowledge_positive_report"),
    ("I'm thankful for a quiet afternoon.", "acknowledge_positive_report"),
    ("I am grateful but very nervous.", "acknowledge_mixed_self_report"),
    ("I feel thankful, yet I am sad.", "acknowledge_mixed_self_report"),
    ("I am frustrated but grateful.", "acknowledge_mixed_self_report"),
    ("I feel unsure, but I feel thankful.", "acknowledge_mixed_self_report"),
    ("I am grateful for solving the puzzle.", "recognize_reported_milestone"),
    ("I feel thankful for submitting the form.", "recognize_reported_milestone"),
    ("I am grateful because I finally completed the display.", "recognize_reported_milestone"),
    ("I feel thankful for passing the test; I could be wrong about the grade.", "recognize_progress_and_recheck"),
    ("I feel grateful for finishing the model, but I might be wrong about the result.", "recognize_progress_and_recheck"),
    ("I am thankful because I plan to finish the display tomorrow.", "acknowledge_positive_report"),
    ("I feel grateful for completing the task next week.", "acknowledge_positive_report"),
    ("I feel glad but thankful.", "acknowledge_positive_report"),
)
CONTROLS = (
    "My brother is thankful.", "I'm not grateful.", "I feel thankful?",
    "I am grateful if the part works.", "I feel thankful when things go well.",
    '"I am grateful" is an example sentence.', "Can you define thankful?",
)

class GratitudeTests(unittest.TestCase):
    def test_native_gratitude_and_context(self):
        h=fixture.ExplicitAffectTests('test_fresh_heldout_self_reports_have_specific_local_intents')
        h.setUp();self.addCleanup(h.doCleanups)
        before=h.app.runtime.memory.records_for_agent('mochi-local')
        identity=h.app.knowledge_confidence.archive_fingerprint()
        for i,(prompt,intent) in enumerate(TARGETS):
            with self.subTest(prompt=prompt):
                answer=h.ask(prompt,f'gratitude-heldout-{i:03}')
                self.assertEqual(answer['decision']['code'],'explicit_self_report')
                self.assertEqual(answer['decision']['action'],intent)
        self.assertEqual(h.adapter.calls,0)
        self.assertEqual(h.app.runtime.memory.records_for_agent('mochi-local'),before)
        self.assertEqual(h.app.knowledge_confidence.archive_fingerprint(),identity)
        for i,prompt in enumerate(CONTROLS):
            with self.subTest(prompt=prompt):
                self.assertIsNone(explicit_self_report(prompt))
                answer=h.ask(prompt,f'gratitude-control-{i:03}')
                self.assertNotEqual(answer.get('decision',{}).get('code'),'explicit_self_report')
