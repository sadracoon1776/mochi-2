from fractions import Fraction
import unittest
from mochi_model import notes

class LinearEquationTests(unittest.TestCase):
    def test_exact_affine_proofs(self):
        for q,x in (("Solve for x: 2(x+1)=12",5),("Solve for x: 3x - 7 = 8",5),
                    ("Solve for x: (x+1)/4=3",11),("Solve for x: 4x+5=3x+11",6),
                    ("Solve for x: .5x=1.25",Fraction(5,2)),("Solve for x: 3x=2",Fraction(2,3)),
                    ("Solve for x: -(x-2)=4",-2),("Solve for x: 2=x",2)):
            with self.subTest(q=q):
                text,proof=notes.arithmetic_proof(q)
                self.assertEqual(Fraction(proof["solution"]),Fraction(x))
                self.assertEqual(proof["substitution"]["left"],proof["substitution"]["right"])
                self.assertIn("Substitution",text)

    def test_metamorphic_scale_swap_and_offset(self):
        for a in range(1,6):
            for x in (-7,0,5,13):
                b=4-a;c=a*x+b
                exprs=(f"{a}x+({b})={c}",f"{c}={a}x+({b})",f"3({a}x+({b}))=3({c})",f"{a}x+({b})+7={c}+7")
                for expr in exprs:
                    q="Solve for x: "+expr
                    with self.subTest(q=q):
                        _,proof=notes.arithmetic_proof(q)
                        self.assertEqual(Fraction(proof["solution"]),x)
                        self.assertEqual(proof["substitution"]["left"],proof["substitution"]["right"])

    def test_unsupported_never_runs_code_or_cancels_domain(self):
        for q in ("Solve for x: x*x=4","Solve for x: x/x=1","Solve for x: 1/x=2",
                  "Solve for x: x**2=4","Solve for x: x+__import__('os')=0","Solve for x: x+y=3"):
            with self.subTest(q=q):
                self.assertIsNone(notes.linear_equation_proof(q))
        self.assertIn("division by zero",notes.linear_equation_proof("Solve for x: x/0=2")[0])
        for q,kind in (("Solve for x: x+2=x+3","none"),("Solve for x: 2x=2x","all")):
            self.assertEqual(notes.arithmetic_proof(q)[1]["solution_kind"],kind)

if __name__=="__main__":unittest.main()
