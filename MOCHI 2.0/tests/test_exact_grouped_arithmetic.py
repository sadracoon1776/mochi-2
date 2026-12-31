"""Exact grouped operands and bounded multi-step arithmetic on native routes."""
import unittest
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mochi_model import notes, offline_reasoning, talk
from mochi.application import MochiApplication
from run import build_runtime


class ExactGroupedArithmetic(unittest.TestCase):
    def test_exact_symbolic_reductions_and_precedence(self):
        cases = (
            ("12,500 + 3,040", 15540),
            ("(3,600 - 1,400) / 8 + 17", 292),
            ("0.12345678 + 0.00000001", Fraction(12345679,100000000)),
            ("(0.07 + 0.03) * 11", Fraction(11,10)),
            ("4 * (3 + 1) / 9", Fraction(16,9)),
            ("1/2/3/4", Fraction(1,24)),
            ("(1/2)/(3/4)", Fraction(2,3)),
            ("7 plus 3 times 9", 34),
            ("8 divided by (3 + 1)", 2),
            ("-1,005.25 + 2,050.75", Fraction(2091,2)),
            ("999,999,999,999 + 0.00000001", Fraction(99999999999900000001,100000000)),
        )
        for question,expected in cases:
            with self.subTest(question=question):
                text,proof=notes.arithmetic_proof(question)
                self.assertEqual(Fraction(text),Fraction(expected))
                self.assertEqual(proof["source"],"local_deterministic")
                self.assertTrue(proof["calculation_steps"])
        steps=notes.arithmetic_proof("2+3*4")[1]["calculation_steps"]
        self.assertEqual(steps,["3 × 4 = 12","2 + 12 = 14"])
        self.assertEqual(notes.arithmetic_proof("1/2 divided by 3/4")[0],"2/3")

    def test_preserve_integral_symbolic_decimal_presentation(self):
        for q,expected in (("What is 20 ÷ 5?","4.0"),("12 / 3","4.0"),
                           ("1.5 + 2.5","4.0"),("(0.1 + 0.2) * 10","3.0"),
                           ("1,000 / 5","200.0"),("5+7","12"),
                           ("1/3","1/3"),("five divided by five","1"),
                           ("(1/2)/(3/4)","2/3")):
            with self.subTest(q=q):
                self.assertEqual(notes.arithmetic_proof(q)[0],expected)

    def test_grouped_percent_fraction_equality_and_affine(self):
        for q,value in (("7.25 percent of 2,000",145),("Calculate 1,500 percent of 2",30),
                        ("Five percent of 1,000",50),("2/5 of 3,500",1400),
                        ("١٠ percent of ٢٥٠",25)):
            proof=notes.percentage_proof(q) or notes.arithmetic_proof(q)
            self.assertEqual(Fraction(proof[0]),Fraction(value))
        for q,correct in (("4,500 + 500 = 5,000",True),("4+5*6=54",False),("2*(3+4)=14",True),
                          ("3+5*4=99. Is that correct?",False)):
            self.assertIs(notes.arithmetic_proof(q)[1]["equality_correct"],correct)
        result,proof=notes.linear_equation_proof("Solve for x: 1,200x+1,400=9,800")
        self.assertEqual(Fraction(proof["solution"]),7)
        self.assertEqual(proof["substitution"]["left"],proof["substitution"]["right"])

    def test_numeric_grouping_and_scope_rejections(self):
        invalid = ("1,24 + 3", "1,234,56 / 8", "1, 234 + 5", "1 234 + 5",
                   "000,500 + 8", "1,234.5,6 + 7", "1'234 + 2",
                   "27.4 kg + 3 kg", "I have 5 plus 3 pencils.",
                   "2**7","9//2","1234567890123 + 1","6+__import__('os')",
                   "1/0 equals bananas","2026/10/17","2026-10-17",
                   "4,000x+1,23=6", "12 34x=3", "1,000/(2-2)=giraffe")
        for question in invalid:
            with self.subTest(question=question):
                self.assertIsNone(notes.arithmetic_proof(question))
                self.assertIsNone(notes.percentage_proof(question))
                self.assertIsNone(notes._tools(question))
        self.assertIn("divide by zero",notes.arithmetic_proof("1,000/(3-3)")[0])
        self.assertIsNone(notes.percentage_proof("8% of 12,30"))
        self.assertIsNone(notes.arithmetic_proof("Solve for x: x/1,23=4"))

    def test_grouped_discrete_counts_and_multi_step_changes(self):
        reply=notes.arithmetic_proof("A tray holds 1,500 blue beads and 250 wooden blocks. How many objects are in the tray altogether?")
        self.assertEqual(reply[0],"1750")
        expected = (
            ("We have 2,300 paper cards and 700 red cards. How many cards?",3000),
            ("If I have 7,000 pears and remove 1,400, how many are left?",5600),
            ("Zara has 4,100 beads. She receives 1,500, then removes 600 and adds 320. How many beads remain?",5320),
        )
        for q,value in expected:
            deduction=offline_reasoning.solve(q)
            self.assertEqual(deduction.status,"supported")
            self.assertEqual(int(deduction.answer),value)
        for q in ("We have 2,30 paper cards and 700 red cards. How many cards?",
                  "If I have 7,000 pears and remove 1,400 apples, how many pears remain?",
                  "Zara has 4,100 beads. She receives 1,500 and loses 6,000. How many beads remain?"):
            deduction=offline_reasoning.solve(q)
            self.assertTrue(deduction is None or deduction.status!="supported")

    def test_native_entrypoint_proof_and_no_memory_or_model_calls(self):
        class NoModel:
            def generate(self,**kwargs):
                raise AssertionError("Exact arithmetic has no need for language generation")
        with TemporaryDirectory() as tmp:
            a=MochiApplication(build_runtime(Path(tmp)))
            a.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=NoModel(),
                            consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            before=a.runtime.memory.records_for_agent("mochi-local")
            with patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"}):
                q="Calculate (9,600 - 300) / 9"
                r=talk.respond(a,"mochi-local",q,session_id="math-proof-test")
                self.assertEqual(Fraction(r["text"]),Fraction(3100,3))
                self.assertEqual(r["reasoning"]["source"],"local_deterministic")
                why=talk.respond(a,"mochi-local","Show your work.",session_id="math-proof-test")
                self.assertIn("9300 ÷ 9",why["text"])
                self.assertEqual(why["reasoning"]["source"],"prior_local_deterministic")
                r=talk.respond(a,"mochi-local","Teach: (1,500 + 300) / 6 = 400",session_id="math-teach-test")
                self.assertIn("Nothing saved",r["text"])
            self.assertEqual(before,a.runtime.memory.records_for_agent("mochi-local"))


if __name__=="__main__":
    unittest.main()
