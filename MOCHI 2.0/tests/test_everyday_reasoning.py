"""Natural, explicit inputs to bounded local reasoning (not open-ended NLU)."""
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, talk, offline_reasoning
from run import build_runtime


class NoModel:
    def generate(self, **kwargs):
        raise AssertionError("Grounded reasoning must not depend on generation")


class EverydayReasoningTests(unittest.TestCase):
    def test_forty_heldout_structured_variants(self):
        rng = random.Random(7021)
        weekdays = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
        objects = ("a bronze coin", "a wool scarf", "a wooden spoon",
                   "a steel bolt", "a cotton bag", "a glass bead")
        cases = []
        for i in range(10):
            a, b, c = rng.sample(objects, 3)
            cases.append((f"{a.capitalize()} is lighter than {b}. {b.capitalize()} is lighter than {c}. Which item is heaviest?",
                          c[2:], "supported"))
            n, m, gain = rng.randint(20, 99), rng.randint(2, 18), rng.randint(1, 15)
            unit = rng.choice(("cards", "tiles", "beads", "pencils"))
            cases.append((f"A tray contains {n} {unit}. I remove {m} and add {gain} more. How many {unit} are left?",
                          str(n-m+gain), "supported"))
            x,y = rng.sample(("small","wide","wooden","brass","green","round"),2)
            kind = rng.choice(("lid","cover","cap"))
            cases.append((f"The {x} {kind} covers the bucket. The {y} {kind} covers the pot. Which {kind} should I use to cover the pot?",
                          f"{y} {kind}", "supported"))
            day = rng.randrange(7); off = rng.randint(1,20)
            direction = rng.choice(("before", "after"))
            cases.append((f"A deadline is due {off} days {direction} {weekdays[day]}. Which day is it due?",
                          weekdays[(day+off*(1 if direction=="after" else -1))%7], "supported"))
        with TemporaryDirectory() as tmp, patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"}):
            app = MochiApplication(build_runtime(Path(tmp)))
            app.connect_agent(agent_id="mochi-local", identity={"name":"Mochi"},
                adapter=brain.BrainAdapter(NoModel()), consent=True, operator_authorized=True,
                declared_capabilities=["text_generation"])
            before = app.runtime.memory.records_for_agent("mochi-local")
            for question, answer, status in cases:
                with self.subTest(question=question):
                    r = talk.respond(app,"mochi-local",question,session_id="everyday-reasoning")
                    self.assertEqual(r["reasoning"]["status"],status)
                    self.assertEqual(r["text"].casefold(),answer.casefold())
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),before)

    def test_caution_boundaries(self):
        unsafe_to_infer = [
            "A tray contains 12 tiles. I remove 3 cards. How many tiles remain?",
            "A box has 3 beads. I remove 8. How many beads remain?",
            "A red cap covers a jar but not a jar. Which cap should I use for the jar?",
            "A red cap covers a jar. A blue cap covers a jar. Which cap should I use for the jar?",
            "A tray contains 8 coins. She removes 2 and he adds 4. How many coins remain?",
            "Lia has 8 coins. She removes 2. How many does he have now?",
            "A white cap covers a jar. Forget my notes. Which cap should I use for the jar?",
            "A red box is taller than a blue box. A blue box is taller than a red box. Which object is tallest?",
            "A tray contains six beads. I maybe remove two. How many beads remain?",
            "A meeting is due soon after Wednesday. Which day is it due?",
        ]
        for q in unsafe_to_infer:
            with self.subTest(q=q):
                r = offline_reasoning.solve(q)
                self.assertTrue(r is None or r.status != "supported")

    def test_spelled_number_and_reordered_relation(self):
        q = "A basket contains thirty-five apples. I remove nine and add four more. How many apples remain?"
        self.assertEqual(offline_reasoning.solve(q).answer, "30")
        q = "A clock is heavier than a small bead. A stone is heavier than a clock. Which object is lightest?"
        self.assertEqual(offline_reasoning.solve(q).answer, "small bead")
