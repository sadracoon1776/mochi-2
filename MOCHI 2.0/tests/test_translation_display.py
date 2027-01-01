"""Read-only display projections preserve full typed English meaning."""
import unittest
from mochi_model.translation_display import preview,preview_italian_to_english
class TranslationDisplay(unittest.TestCase):
    def test_existing_latin_and_held_italian_grammar(self):
        for text,target,expected in (
            ("The girl reads the book.","italian","La ragazza legge il libro."),
            ("The girls read the books.","italian","Le ragazze leggono i libri."),
            ("The boys eat the apples.","italian","I ragazzi mangiano le mele."),
            ("The woman visits the temple.","italian","La donna visita il tempio."),
            ("The girl reads the book.","latin","Puella librum legit."),
            ("How are you?","latin","Quid agis?"),
            ("How are you?","italian","Come stai?"),
            ("Thank you!","italian","Grazie!"),
        ):
            r=preview(text,target);self.assertEqual(r["status"],"meaning_preserved",text);self.assertEqual(r["translation"],expected)
    def test_missing_grammar_and_uncertain_gender_never_guess(self):
        for t,target in (
            ("My cat is sleeping.","italian"),("The farmer reads the book.","italian"),
            ("The girl reads the book?","italian"),("The girl reads the book?","latin"),
            ("The girl reads the book. The moon is made of waffles.","latin"),("The girl doesn't read the book.","latin"),
            ("The girl reads the book.","sumerian"),("How are you.","italian"),
            ("Remember my password is sample.","italian"),("Hello\nthere","latin")
        ):
            r=preview(t,target);self.assertEqual(r["status"],"unavailable",t);self.assertIsNone(r["translation"])
    def test_role_number_mismatch_refused_by_existing_or_new_review(self):
        for text,target,kw in (
            ("The girl reads the book.","italian",dict(italian_proposer=lambda *_:"La ragazza legge i libri.")),
            ("The girl reads the book.","latin",dict(latin_proposer=lambda *_:"Puella libros legit.")),
            ("The girls read the book.","italian",dict(italian_proposer=lambda *_:"La ragazza legge il libro.")),
        ):
            self.assertIsNone(preview(text,target,**kw)["translation"])
    def test_invalid_target(self):
        with self.assertRaises(ValueError):preview("hello","klingon")

    def test_italian_to_english_bounded_input(self):
        for text,expected in (
            ("Ci siamo ?","Are we all set?"),("Buon anno !","Happy New Year!"),
            ("Ci siamo ? Buon anno !","Are we all set? Happy New Year!"),
            ("Ci siamo ?\nBuon anno !","Are we all set?\nHappy New Year!"),
            ("La ragazza legge il libro.","The girl reads the book."),
        ):
            r=preview_italian_to_english(text)
            self.assertEqual((r["status"],r["translation"]),("meaning_preserved",expected))
        for text in ("Ci siamo.","Ieri ho perso il treno.","Buon anno! Non conosco questa parola."):
            self.assertEqual(preview_italian_to_english(text)["status"],"unavailable")
        self.assertEqual(preview("Buon anno!","english")["translation"],"Buon anno!")
