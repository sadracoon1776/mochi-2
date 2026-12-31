"""Fresh bounded natural arithmetic and relation frames, not learned answers."""
import unittest
from fractions import Fraction
from mochi_model.notes import arithmetic_proof, percentage_proof, _number_operand
from mochi_model.offline_reasoning import solve


class NaturalMathPaths(unittest.TestCase):
    def test_verb_operand_roles_and_exactness(self):
        for question, expected in (
            ("Could you add one hundred and six to thirteen?", 119),
            ("Please subtract negative six from nine.", 15),
            ("Work out the product of 1,005 and 12.", 12060),
            ("Can you divide 45 by 11?", Fraction(45,11)),
            ("Tell me the sum of twenty-two and nineteen", 41),
            ("What is two point zero nine times eight?", Fraction(1672,100)),
        ):
            with self.subTest(question=question):
                answer, proof=arithmetic_proof(question)
                self.assertEqual(Fraction(answer),Fraction(expected))
                self.assertEqual(proof["status"],"supported")
                self.assertEqual(len(proof["operand_twins"]),2)

    def test_percentages_are_exact(self):
        for question, expected in (
            ("What percent of 60 is 7?", Fraction(35,3)),
            ("19 is what percentage of 80?", Fraction(95,4)),
            ("19 is what percent of 80?", Fraction(95,4)),
            ("Increase 120 by one point five percent", Fraction(609,5)),
            ("Reduce 90 by .5%", Fraction(1791,20)),
            ("What is .5 percent of 60?", Fraction(3,10)),
        ):
            with self.subTest(question=question):
                answer,proof=percentage_proof(question)
                self.assertEqual(Fraction(answer.rstrip("%")),expected)
                self.assertEqual(proof["status"],"supported")
                self.assertEqual(len(proof["operand_twins"]),2)
        self.assertIsNone(percentage_proof("increase 90 by negative five percent"))
        self.assertIsNone(percentage_proof("increase -90 by five percent"))

    def test_strict_boundaries(self):
        self.assertIsNone(_number_operand("two point forty-five"))
        for prompt in ("Do not add 8 to 9", "Add 8 kg to 4 kg", "One hundred and six apples",
                       "Subtract 15 from 20 if safe", "She said multiply 7 by 4",
                       "one point zero zero point nine times 2"):
            self.assertIsNone(arithmetic_proof(prompt),prompt)
        self.assertIsNone(arithmetic_proof("Divide 3 by zero")[1])
        self.assertIsNone(percentage_proof("What percentage of 0 is 80?")[1])

    def test_story_complete_and_chronological(self):
        for question,expected in (
            ("Pax started with 34 tickets. They received 7 more. They sold 13. How many tickets do they have left?",28),
            ("I had 22 stamps. I bought 8 and gave away 5. How many stamps do I have now?",25),
            ("Nia has 18 buttons. Nia gets 6. Nia loses 3. How many buttons remain?",21),
        ):
            result=solve(question)
            self.assertEqual(result.status,"supported")
            self.assertEqual(result.answer,str(expected))
        for question in (
            "Pax had 34 tickets. They bought 8 pencils. They gave away 2 tickets. How many tickets remain?",
            "Pax had 34 tickets. They bought 8. We gave away 2. How many tickets remain?",
            "Pax had 34 tickets. They bought 8. They gave away 2. How many pencils remain?",
            "Pax had 3 tickets. They lost 4. They got 7. How many tickets remain?",
            "Pax had 34 tickets. They did not buy 8. They gave away 2. How many tickets remain?",
        ):
            result=solve(question)
            self.assertTrue(result is None or result.status!="supported",question)

    def test_relative_clauses_reuse_graph(self):
        for prompt,answer in (
            ("Nova is faster than Kai, who is faster than Zed. Who is slowest?","Zed"),
            ("The bead is inside a pouch, which is inside the desk. Where is the bead?","Inside the pouch in the desk"),
        ):
            result=solve(prompt)
            self.assertEqual(result.status,"supported")
            self.assertEqual(result.answer,answer)
            self.assertEqual(result.evidence,(prompt,))
        result=solve("Nova is faster than Kai, who is faster than Nova. Who is slowest?")
        self.assertNotEqual(result.status,"supported")
        result=solve("Nova is faster than him, who is faster than Zed. Who is slowest?")
        self.assertNotEqual(result.status,"supported")


if __name__=="__main__":
    unittest.main()
