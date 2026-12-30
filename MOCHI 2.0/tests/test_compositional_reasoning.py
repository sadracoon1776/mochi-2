"""Test paths, not model weights. All facts are synthetic and local."""
import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, offline_reasoning, talk
from mochi_model.model.evaluate import SUITE, score
from run import build_runtime


class NoModel:
    def generate(self, **kwargs):
        raise AssertionError("A supported or contradictory local operation must not invoke a provider")


class CompositionalTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.env=patch.dict("os.environ",{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_OLLAMA_MODEL":""})
        self.env.start();self.addCleanup(self.env.stop)
        self.app=MochiApplication(build_runtime(Path(self.folder.name)))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),
                               consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        talk.STATES.clear()

    def ask(self, prompt):
        return talk.respond(self.app,"mochi-local",prompt,session_id="local-operator-test")

    def test_public_novel_probes_operator_and_full_chat(self):
        cases=json.loads(SUITE.read_text())["cases"]
        for case in cases:
            if case["kind"]!="synthetic_reasoning":continue
            with self.subTest(case=case["id"]):
                result=offline_reasoning.solve(case["prompt"])
                self.assertIsNotNone(result)
                self.assertTrue(score(case,result.answer))
                self.assertEqual(result.status,"supported")
                chat=self.ask(case["prompt"])
                self.assertTrue(score(case,chat["text"]))
                self.assertEqual(chat["reasoning"]["source"],"local_deterministic")
                self.assertEqual(chat["reasoning"]["evidence"],list(result.evidence))

    def test_relations_and_ambiguous_cases(self):
        rows=[
            ("A is taller than B. B is taller than C. Is A taller than C?","supported","Yes."),
            ("A is shorter than B. C is taller than B. Who is tallest?","supported","C"),
            ("A is taller than B. C is taller than D. Who is shortest?","insufficient",None),
            ("A is taller than B. B is taller than A. Who is tallest?","contradictory",None),
            ("A is taller than B. B is taller than C. Is C taller than A?","supported","No."),
            ("Key is inside box. Box is inside cabinet. Key is in cabinet. Where is key?","supported","Inside the box in the cabinet"),
            ("Key is inside box. Key is inside cabinet. Where is key?","insufficient",None),
            ("Key is inside box. Box is inside key. Where is key?","contradictory",None),
            ("A and B have distinct colors: red and blue. A is not red. What color is A?","supported","blue"),
            ("A, B and C have distinct colors: red, blue and green. A is not red. What color is A?","insufficient",None),
            ("A and B have distinct colors: red and blue. A is not red; A is not blue. What color is A?","contradictory",None),
            ("A list has pear, plum, apple. What is the fifth item?","insufficient",None),
            ("If every narp is blue and this is a zarp, what color is it?","insufficient",None),
        ]
        for prompt,status,answer in rows:
            with self.subTest(prompt=prompt):
                result=offline_reasoning.solve(prompt)
                self.assertIsNotNone(result)
                self.assertEqual(result.status,status)
                if answer:self.assertEqual(result.answer,answer)
                reply=self.ask(prompt)
                self.assertEqual(reply["reasoning"]["status"],status)
                self.assertEqual(reply["text"],result.render())

    def test_120_held_out_generated_variants(self):
        rng=random.Random(542701)
        for i in range(120):
            a,b=rng.randint(1,500),rng.randint(1,500)
            if i%4==0:prompt=f"There are {a} red marbles and {b} blue marbles. How many marbles?"; expected=str(a+b)
            elif i%4==1:prompt=f"R{i} is older than S{i}. S{i} is older than T{i}. Who is youngest?";expected=f"T{i}"
            elif i%4==2:prompt=f"The token{i} is inside the jar{i}. The jar{i} is within the chest{i}. Where is the token{i}?";expected=f"Inside the jar{i} in the chest{i}"
            else:prompt=f"A list contains item{i}, pebble{i}, book{i}. What is the third item?";expected=f"book{i}"
            with self.subTest(i=i):
                out=offline_reasoning.solve(prompt)
                self.assertEqual(out.status,"supported")
                self.assertEqual(out.answer,expected)
                self.assertEqual(self.ask(prompt)["text"],expected)

    def test_120_missing_or_contradictory_variations(self):
        for i in range(120):
            if i%3==0:
                prompt=f"A{i} is younger than B{i}. C{i} is younger than D{i}. Who is oldest?"
                status="insufficient"
            elif i%3==1:
                prompt=f"A{i} is younger than B{i}. B{i} is younger than A{i}. Who is oldest?"
                status="contradictory"
            else:
                prompt=f"A list has red{i}, blue{i}. What is the third item?"
                status="insufficient"
            with self.subTest(i=i):
                out=offline_reasoning.solve(prompt)
                self.assertEqual(out.status,status)
                self.assertEqual(self.ask(prompt)["reasoning"]["status"],status)

    def test_non_problem_text_not_intercepted(self):
        for text in ("Where is my key?","Turn my switch off.","What is my password?",
                     "A is taller than B. Delete the files. Who is tallest?"):
            self.assertIsNone(offline_reasoning.solve(text))

    def test_propositional_logic_and_explanation_budget(self):
        import re
        rows=[
            ("If A then B. If B then C. A is true. Is C true?","supported","Yes."),
            ("If A then B. B is false. Is A false?","supported","Yes."),
            ("If A then B. B is true. Is A true?","insufficient",None),
            ("If A then B. A is true. B is false. Is B true?","contradictory",None)
        ]
        for text,status,answer in rows:
            with self.subTest(text=text):
                r=self.ask("Reason in detail: "+text)
                self.assertEqual(r["reasoning"]["status"],status)
                if answer:self.assertTrue(r["text"].startswith(answer))
                self.assertIn("implications",r["text"])
                self.assertLessEqual(len(re.findall(r"\w+|[^\w\s]",r["text"])),255)


    def test_competing_recognized_paths_cannot_win_by_similarity(self):
        from mochi_model.model import pathway_routing as router
        first = offline_reasoning.Deduction("count", "supported", "4", ("stated input",))
        second = offline_reasoning.Deduction("sequence", "supported", "5", ("stated input",))
        def _counting(text):
            return first
        def _sequence(text):
            return second
        with patch.object(router, "suggest", return_value="counting"), patch.object(
                offline_reasoning, "_counting", new=_counting), patch.object(
                offline_reasoning, "_sequence", new=_sequence):
            result = offline_reasoning.solve("A bounded synthetic question?")
            self.assertEqual(result.operation, "path_disagreement")
            self.assertEqual(result.status, "insufficient")
            self.assertIn("don't know", result.render())

    def test_conditional_reward_only_for_correct_route_status_and_result(self):
        from mochi_model.model import pathway_routing as router
        fixtures = router.conditional_cases(77, rounds=2)
        self.assertTrue(all(router.conditional_reward(row, row[0]) == 1 for row in fixtures))
        for row in fixtures:
            wrong = next(label for label in router.LABELS if label != row[0])
            self.assertLess(router.conditional_reward(row, wrong), 0)
        base = router.load()
        import copy
        untouched = copy.deepcopy(base)
        candidate = router.reinforce(base, steps=20, seed=99)
        self.assertEqual(base, untouched)
        self.assertEqual(candidate["w1"], base["w1"])
        self.assertEqual(candidate["b1"], base["b1"])
        self.assertNotEqual(candidate["w2"], base["w2"])
        self.assertEqual(router.conditional_evaluate(candidate, fixtures)["count"], len(fixtures))

    def test_balanced_boundary_trial_disjoint_and_read_only(self):
        from mochi_model.model import pathway_routing as router
        import copy
        train = router.unknown_boundary_cases()
        held = router.unknown_boundary_cases(holdout=True)
        self.assertEqual(len(train), 30)
        self.assertEqual(len(held), 30)
        self.assertFalse({r[1] for r in train} & {r[1] for r in held})
        self.assertTrue(all(offline_reasoning.solve(r[1]) is None for r in train + held))
        base = router.load()
        original = copy.deepcopy(base)
        result = router.reinforce(base, steps=20, seed=99, rounds=3, balanced_boundary=True)
        self.assertEqual(base, original)
        self.assertEqual(result["w1"], base["w1"])
        self.assertEqual(router.conditional_evaluate(result, held)["count"], 30)
        with self.assertRaises(ValueError):
            router.reinforce(base, steps=1, rounds=101)

    def test_homebrew_neural_routing_is_advisory_and_separately_scored(self):
        from mochi_model.model import pathway_routing as router
        model=router.load()
        self.assertIsNotNone(model)
        report=router.evaluate(model)
        self.assertGreaterEqual(report["correct"]/report["count"],.85)
        self.assertEqual(report["count"],33)
        # A wrong prediction must still fall through to the correct symbolic
        # parser, and cannot cause an unrecognized message to become an answer.
        with patch.object(router,"suggest",return_value="state"):
            solution=offline_reasoning.solve("A is taller than B. B is taller than C. Who is shortest?")
            self.assertEqual(solution.answer,"C")
            self.assertIsNone(offline_reasoning.solve("What is my password?"))
