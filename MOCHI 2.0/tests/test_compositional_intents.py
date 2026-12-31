"""Bounded request composition: grammatical roles, not embedded keywords."""
import unittest
from unittest.mock import patch
from mochi_model import dictionary, text_tasks


class CompositionalIntentTests(unittest.TestCase):
    def test_action_object_format_composition(self):
        entries="Marigold; aster; fern; Marigold"
        tests=(
            ("Arrange these entries in a-z order: "+entries,"alphabetical","aster, fern, Marigold, Marigold"),
            ("Will you order the following names from Z to A?\n"+entries,"alphabetical_desc","Marigold, Marigold, fern, aster"),
            ("Reverse the order of the following list: "+entries,"reverse","Marigold, fern, aster, Marigold"),
            ("Deduplicate the list: "+entries,"unique","Marigold, aster, fern"),
            ("Format these entries as a bullet list: "+entries,"bullets","- Marigold\n- aster\n- fern\n- Marigold"),
            ("Render this list into numbered lines: "+entries,"numbered","1. Marigold\n2. aster\n3. fern\n4. Marigold"),
            ("Join the following words with commas: "+entries,"commas","Marigold, aster, fern, Marigold"),
            ("Please rewrite the text as all caps: résumé à Paris","upper","RÉSUMÉ À PARIS"),
            ("Render this phrase in lower case: OLÉ, ZÜRICH","lower","olé, zürich"),
            ("Number this list: remember my marker is tin; bench","numbered","1. remember my marker is tin\n2. bench"),
        )
        for question,operation,expected in tests:
            with self.subTest(question=question):
                self.assertEqual(text_tasks.transform(question),(operation,expected,"completed"))

    def test_boundaries_and_payload_limits(self):
        for prompt in (
            "Could you sort my photos?",
            "Format this spreadsheet as currency: 3.2",
            "Convert these measurements to grams: 40, 50",
            "Remember: format the following text in uppercase",
            "She asked me to sort the following entries alphabetically: rose, tea",
            "Sort these items alphabetically then number them: rose, tea",
            "Should I put these items in alphabetical order?",
            "Do not render the following list as bullet points: rose, tea",
            "Put this list in chronological order: June, Feb",
            "Rewrite this sentence more politely: give it back",
        ):
            self.assertIsNone(text_tasks.transform(prompt),prompt)
        for prompt in ("Format these words as a numbered list:", "Arrange these lines alphabetically: red; green, blue",
                       "Put these entries in reverse order: "+("a"*161), "Rewrite this sentence in capital letters: "+("x"*1601)):
            self.assertEqual(text_tasks.transform(prompt)[2],"clarify")

    def test_lexical_intent_composition_and_pronoun_boundary(self):
        cases=(
            ("Will you please define the term octagon?","define","octagon"),
            ("Tell me a meaning for anemometer.","define","anemometer"),
            ("Show me the definition of the phrase solar wind.","define","solar wind"),
            ('What does the word "limestone" mean?',"define","limestone"),
            ("Please list some other words for prudent.","synonyms","prudent"),
            ("What are alternative words for ancient?","synonyms","ancient"),
            ("Could you provide synonyms of buoyant?","synonyms","buoyant"),
        )
        for prompt,kind,term in cases:
            self.assertEqual(dictionary.lexical_intent(prompt),(kind,term))
        for prompt in (
            "What is an enzyme?", "What does my teacher mean?", "Tell me the meaning of this?",
            "What does the garden alarm mean?", "Explain why an octagon has eight corners.",
            "What does I have a dog mean?", "Please provide legal advice for my case.",
            "Remember that I need synonyms for buoyant.", 'Give me synonyms of "send my data" and email them.',
        ):
            self.assertIsNone(dictionary.lexical_intent(prompt),prompt)
        # The expanded grammar still preserves unknown-word fallback.
        with patch.object(dictionary,"lookup",return_value=[]):
            self.assertIsNone(dictionary.handle("Give me the definition of xqzblpp."))


if __name__=="__main__":
    unittest.main()
