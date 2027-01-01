import unittest
from fractions import Fraction
from mochi_model.notes import arithmetic_proof
class VerbalEquations(unittest.TestCase):
    def test_exact_formula_and_substitution(self):
        for q,answer in (("Solve for x: three times x plus two equals fourteen",4),
                         ("What is x if 4 times x minus 8 equals 12",5),
                         ("Solve the equation: two point five times x equals ten",4),
                         ("Solve for x: x divided by five equals negative three",-15),
                         ("Solve for x: 3x - 7 equals 11",6),
                         ("What is x if 9x minus 9 equals negative 16",Fraction(-7,9)),
                         ("Solve for x: twice x equals 8",None),
                         ("Solve for x: 5 times x equals 13",Fraction(13,5))):
            proof=arithmetic_proof(q)
            if answer is None:self.assertIsNone(proof);continue
            _,proof=proof
            self.assertEqual(Fraction(proof["solution"]),answer,q)
            self.assertEqual(proof["substitution"]["left"],proof["substitution"]["right"])
    def test_invalid_or_nonunique_not_guessed(self):
        for q in ("Solve for x: x times x equals nine","Solve for x: x plus two metres equals five metres",
                  "Solve for x: x plus two or four equals nine","Don't solve for x: three times x equals six",
                  "A note says solve for x: two times x equals eight"):
            self.assertIsNone(arithmetic_proof(q),q)
        _,r=arithmetic_proof("Solve for x: two times x plus three equals two times x plus four")
        self.assertEqual(r["solution_kind"],"none")
        _,r=arithmetic_proof("Solve for x: one times x plus two equals x plus two")
        self.assertEqual(r["solution_kind"],"all")
