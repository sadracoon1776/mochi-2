"""Normalized note routing preserves distinct assertions and raw guards."""
import unittest
from unittest.mock import patch

from mochi import consolidation as c


class NoteSignatureFastPathTests(unittest.TestCase):
    def test_exact_frames_and_raw_guards(self):
        cases = {
            "  On WEEKDAYS,\tI STORE my keys in the bowl. ": ("stored-at-scope", "on weekdays", "my keys", "in the bowl"),
            "At night, I left my keys under the bed.": ("reported-placement", "at night", "my keys", "under the bed"),
            "I put my keys on the shelf at work.": ("reported-placement", "at work", "my keys", "on the shelf"),
            "I worked at a cafe, but I changed jobs on 2020-02-29 and now I work at a shop.": ("work-transition", "at", "a cafe", "2020-02-29", "at", "a shop"),
            "I’m really into astronomy.": ("liking", "astronomy"),
            "I quite enjoy astronomy.": ("liking", "astronomy"),
            "I keep my keys in the bowl.": ("stored-at", "my keys", "in the bowl"),
            "My keys are in the bowl.": ("reported-location", "", "my keys", "in the bowl"),
            "I do not like astronomy.": ("not-liking", "astronomy"),
            "I really\n like astronomy.": ("literal", "i really like astronomy"),
            "I really like astronomy?": ("literal", "i really like astronomy?"),
            "I worked at a cafe, but I changed jobs on 2020-02-30 and now I work at a shop.": ("literal", "i worked at a cafe, but i changed jobs on 2020-02-30 and now i work at a shop"),
            "The tale says I left my keys in the bowl.": ("literal", "the tale says i left my keys in the bowl"),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(c.note_signature(text), expected)

    def test_single_normalization_and_public_wrappers(self):
        cases = [
            (c.scoped_storage_note, "On weekends, I keep my notebook in the drawer."),
            (c.placement_note, "In the evening, I put my keys on the desk."),
            (c.work_transition_note, "I used to work in a cafe, but in 2020 I started working in a shop and still work there."),
        ]
        for parser, phrase in cases:
            expected = parser(phrase)
            self.assertIsNotNone(expected)
            with patch.object(c, "statement_normalized", wraps=c.statement_normalized) as normalize:
                self.assertEqual(c.note_signature(phrase), expected)
                normalize.assert_called_once_with(phrase)
        with patch.object(c, "statement_normalized", wraps=c.statement_normalized) as normalize:
            self.assertEqual(c.note_signature("The sky is bright."), ("literal", "the sky is bright"))
            normalize.assert_called_once_with("The sky is bright.")
        self.assertIsNone(c.explicit_interest_target("I really\nlike astronomy."))
        self.assertIsNone(c.explicit_interest_target("I really like astronomy?"))
        self.assertEqual(c.explicit_interest_target("I’m fond of astronomy."), "astronomy")


if __name__ == "__main__":
    unittest.main()
