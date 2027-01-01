import unittest
from fractions import Fraction
from mochi_model.notes import arithmetic_proof
class PowerRoot(unittest.TestCase):
    def test_exact_powers_and_precedence(self):
        for q,v in (("2^3 + 5^2",33),("2 to the power of negative three",Fraction(1,8)),("five squared",25),("3³",27),("(-3)^2",9),("-3^2",-9),("(2^3)^4",4096),("5^2 / 2",Fraction(25,2))):
            ans,proof=arithmetic_proof(q)
            self.assertEqual(Fraction(ans),v,q)
            self.assertEqual(proof["status"],"supported")
        self.assertIn("= -9",arithmetic_proof("-3^2")[1]["explanation"].replace("−","-"))
    def test_exact_and_approximate_roots(self):
        self.assertEqual(arithmetic_proof("square root of 144")[0],"12")
        self.assertEqual(Fraction(arithmetic_proof("square root of 2.25")[0]),Fraction(3,2))
        ans,proof=arithmetic_proof("square root of 2")
        self.assertIn("1.41421356",ans);self.assertIn("truncated",ans);self.assertIsNone(proof)
        self.assertIn("no real",arithmetic_proof("square root of -4")[0])
    def test_bounded_and_no_python_execution(self):
        for q in ("2^9999","2^0.5","0^0","0^-2","(999999999999^12)^12","5 to the power of 99"):
            result=arithmetic_proof(q);self.assertIsNotNone(result,q);self.assertIsNone(result[1],q)
        for q in ("2**3","2//3","square root of my homework","do not calculate 3^2","what is 2^3 meters"):
            self.assertIsNone(arithmetic_proof(q),q)
