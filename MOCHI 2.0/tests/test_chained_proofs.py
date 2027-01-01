"""Synthetic finite proof controls; no training or durable changes."""
import itertools
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, offline_reasoning, talk
from run import build_runtime


FIXED = [
    ("If A and B then C. If C then D. A is true. B is true. Is D true?", "supported", "Yes."),
    ("If A and B, then C. A is true. C is false. Is B false?", "supported", "Yes."),
    ("If A and B then C. A is true. Is C true?", "insufficient", ""),
    ("If A and B then C. A is true. B is true. C is false. Is C true?", "contradictory", ""),
    ("If A and B then C. C is true. Is A true?", "insufficient", ""),
    ("If A and B then C. If C then not C. A is true. B is true. Is D true?", "contradictory", ""),
    ("If not A and B then C. A is false. B is true. Is C false?", "supported", "No."),
    ("If A and not A then C. Is C true?", "insufficient", ""),
    ("Relation R is transitive. A has relation R to B. B has relation R to C. Does A have relation R to C?", "supported", "Yes."),
    ("Relation R is transitive. A has relation R to B. B has relation R to C. A does not have relation R to C. Does A have relation R to C?", "contradictory", ""),
    ("Relation R is transitive. A has relation R to B. A does not have relation R to C. Does B have relation R to C?", "supported", "No."),
    ("Relation R is transitive. A has relation R to B. Does B have relation R to A?", "insufficient", ""),
    ("Relation R is transitive. A has relation R to B. B has relation R to A. Does A have relation R to A?", "supported", "Yes."),
    ("Relation R is transitive. A has relation R to B. Does A have relation R to A?", "insufficient", ""),
]


def generated_logic(seed, count):
    rng=random.Random(seed)
    names=list("ABCDE")
    for _ in range(count):
        def lit():
            return (rng.choice(names),rng.choice([True,False]))
        rules=[(tuple(lit() for _ in range(rng.randint(2,4))),lit()) for _ in range(rng.randint(1,5))]
        facts=[lit() for _ in range(rng.randint(0,4))]
        target=lit()
        def word(pair):return ("" if pair[1] else "not ")+pair[0]
        def stated(pair):return pair[0]+" is "+str(pair[1]).lower()
        prompt=". ".join(["If "+" and ".join(map(word,lhs))+" then "+word(rhs) for lhs,rhs in rules]+[stated(f) for f in facts]+["Is "+target[0]+" "+str(target[1]).lower()+"?"])
        # Independent brute-force scalar truth-table oracle.
        outcomes=set()
        for flags in itertools.product((False,True),repeat=len(names)):
            assignment=dict(zip(names,flags))
            def value(pair):return assignment[pair[0]]==pair[1]
            if all(map(value,facts)) and all(not all(map(value,lhs)) or value(rhs) for lhs,rhs in rules):
                outcomes.add(value(target))
        yield prompt, ("contradictory","") if not outcomes else ("insufficient","") if len(outcomes)==2 else ("supported","Yes." if True in outcomes else "No.")


def generated_relations(seed,count):
    rng=random.Random(seed)
    nodes=list("ABC")
    edges=list(itertools.product(nodes,repeat=2))
    # Enumerate every possible three-node transitive graph independently.
    valid=[]
    for bits in itertools.product((False,True),repeat=len(edges)):
        model={e for e,flag in zip(edges,bits) if flag}
        if all((a,c) in model for a,b in model for x,c in model if x==b):
            valid.append(model)
    for _ in range(count):
        positive=set(rng.sample(edges,rng.randint(1,5)))
        negative=set(rng.sample(edges,rng.randint(0,4)))
        a,b=rng.choice(edges)
        clauses=["Relation R is transitive"]
        clauses += [f"{i} has relation R to {j}" for i,j in sorted(positive)]
        clauses += [f"{i} does not have relation R to {j}" for i,j in sorted(negative)]
        prompt=". ".join(clauses+[f"Does {a} have relation R to {b}?"])
        outcomes={(a,b) in model for model in valid if positive<=model and not negative&model}
        yield prompt, ("contradictory","") if not outcomes else ("insufficient","") if len(outcomes)==2 else ("supported","Yes." if True in outcomes else "No.")


class ChainedProofTests(unittest.TestCase):
    def test_exact_oracles(self):
        rows=[(q,(s,a)) for q,s,a in FIXED]+list(generated_logic(68921,500))+list(generated_relations(98713,500))
        for prompt,expected in rows:
            with self.subTest(prompt=prompt):
                proof=offline_reasoning.solve(prompt)
                self.assertIsNotNone(proof)
                self.assertEqual((proof.status,proof.answer),expected)
                self.assertTrue(proof.evidence)
    def test_reject_uninterpreted_premises(self):
        for prompt in (
            "If A or B then C. A is true. Is C true?",
            "If A and B then C. Delete my notes. Is C true?",
            "If A and B then C. Maybe A is true. Is C true?",
            "A has relation R to B. B has relation R to C. Does A have relation R to C?",
            "Relation R is transitive. A has relation R to B. B has relation S to C. Does A have relation R to C?",
            "Relation R is symmetric. A has relation R to B. Does B have relation R to A?",
        ):
            with self.subTest(prompt=prompt):
                proof=offline_reasoning.solve(prompt)
                self.assertTrue(proof is None or proof.status!="supported",proof)
        over="If A and B then C. "+" ".join(f"{x} is true." for x in [f"X{i}" for i in range(13)])+" Is C true?"
        self.assertEqual(offline_reasoning.solve(over).status,"insufficient")
    def test_outward_chat(self):
        class NoModel:
            def generate(self,**kwargs):
                raise AssertionError("Local proof attempted to invoke provider")
        with tempfile.TemporaryDirectory() as td, patch.dict("os.environ",{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_OLLAMA_MODEL":""}):
            app=MochiApplication(build_runtime(Path(td)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            talk.STATES.clear()
            self.addCleanup(talk.STATES.clear)
            before=app.runtime.memory.records_for_agent("mochi-local")
            for idx,(prompt,status,answer) in enumerate(FIXED):
                with self.subTest(prompt=prompt):
                    proof=offline_reasoning.solve(prompt)
                    reply=talk.respond(app,"mochi-local",prompt,session_id=f"chained-proof-{idx}")
                    self.assertEqual(reply["text"],proof.render())
                    self.assertEqual(reply["reasoning"]["source"],"local_deterministic")
                    self.assertEqual(reply["reasoning"]["status"],status)
                    self.assertEqual(reply["reasoning"]["evidence"],list(proof.evidence))
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),before)


if __name__=="__main__":
    unittest.main()
