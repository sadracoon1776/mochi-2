"""Independent finite truth-table oracle for explicit unary implications.

Evaluation only; no data training, live claims or external provider.
"""
import itertools
import random
import re
import unittest

from mochi_model import offline_reasoning


def oracle_cases(seed,count):
    rng=random.Random(seed)
    names=list("ABCDE")
    for _ in range(count):
        def lit():return (rng.choice(names),rng.choice([True,False]))
        rules=[(lit(),lit()) for _ in range(rng.randint(1,8))]
        facts=[lit() for _ in range(rng.randint(0,4))]
        target=lit()
        def word(pair):return ("" if pair[1] else "not ")+pair[0]
        prompt=". ".join(["If "+word(a)+" then "+word(b) for a,b in rules]+
            [f"{a} is {str(b).lower()}" for a,b in facts]+
            [f"Is {target[0]} {str(target[1]).lower()}?"])
        outcomes=set()
        for flags in itertools.product((False,True),repeat=len(names)):
            assignment=dict(zip(names,flags))
            def value(pair):return assignment[pair[0]]==pair[1]
            if all(map(value,facts)) and all(not value(a) or value(b) for a,b in rules):
                outcomes.add(value(target))
        expected=("contradictory","") if not outcomes else ("insufficient","") if len(outcomes)==2 else ("supported","Yes." if True in outcomes else "No.")
        yield prompt,expected


def certificate_valid(question,result):
    """Independently reconstruct allowed implications from synthetic oracle text.

    Validate each exact edge and the conclusion/contradiction witness endpoints;
    this checks the explanation as well as the truth-table verdict.
    """
    clauses=question.split(". ")
    def lit(raw):return (raw.removeprefix("not ").lower(),not raw.startswith("not "))
    def neg(pair):return pair[0],not pair[1]
    allowed=set()
    for clause in clauses[:-1]:
        if clause.startswith("If "):
            a,b=map(lit,clause[3:].split(" then "))
            allowed.update(((a,b),(neg(b),neg(a))))
        else:
            a,v=clause.split(" is ")
            fact=(a.lower(),v=="true")
            allowed.add((neg(fact),fact))
    match=re.fullmatch(r"Is ([A-Z]) (true|false)\?",clauses[-1])
    target=(match[1].lower(),match[2]=="true")
    if result.status=="insufficient":
        return not result.certificate
    chains=[]
    for statement in result.certificate:
        chain=[(a,b=="true") for a,b in re.findall(r"([a-z0-9_-]+)=(true|false)",statement)]
        if len(chain)<2 or any(edge not in allowed for edge in zip(chain,chain[1:])):
            return False
        chains.append(chain)
    if result.status=="supported":
        return (len(chains)==1 and
                (chains[0][0],chains[0][-1])==((neg(target),target) if result.answer=="Yes." else (target,neg(target))))
    return (len(chains)==2 and chains[0][0]==chains[1][-1] and
            chains[0][-1]==chains[1][0] and chains[0][0]==neg(chains[0][-1]))


class UnaryProofTests(unittest.TestCase):
    def test_truth_table_oracle(self):
        for prompt,expected in oracle_cases(9321701,1500):
            with self.subTest(prompt=prompt):
                result=offline_reasoning.solve(prompt)
                self.assertIsNotNone(result)
                self.assertEqual((result.status,result.answer),expected)
                self.assertTrue(certificate_valid(prompt,result),result.certificate)

    def test_unrooted_obligations_and_conflicts(self):
        examples=(
            ("If A then not A. Is A false?","supported","Yes."),
            ("If not A then A. Is A false?","supported","No."),
            ("If A then not A. If not A then A. Is B true?","contradictory",""),
            ("If A then B. Is B true?","insufficient",""),
            ("If A then B. If B then A. Is A true?","insufficient",""),
            ("If A then B. If B then not A. Is A false?","supported","Yes."),
        )
        for text,status,answer in examples:
            verdict=offline_reasoning.solve(text)
            self.assertEqual((verdict.status,verdict.answer),(status,answer))
            if status=="insufficient":self.assertFalse(verdict.certificate)
            else:
                self.assertTrue(verdict.certificate)
                self.assertIn(" -> ",verdict.detail())
        proof=offline_reasoning.solve(examples[2][0])
        self.assertEqual(len(proof.certificate),2)
        self.assertIn("a=true -> a=false",proof.certificate[0])
        self.assertIn("a=false -> a=true",proof.certificate[1])

    def test_bounded_long_chain_preserves_original_capacity(self):
        clauses=[f"If X{i} then X{i+1}" for i in range(29)]
        text=". ".join([*clauses,"X0 is true","Is X29 true?"])
        result=offline_reasoning.solve(text)
        self.assertEqual((result.status,result.answer),("supported","Yes."))
        self.assertLessEqual(len(result.detail()),2000)

if __name__=="__main__":unittest.main()
