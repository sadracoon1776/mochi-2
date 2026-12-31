"""Explicit payload binding and quoted lexical scope, not inferred history."""
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from mochi_model import text_tasks, dictionary, kitchen, brain, panel, talk
from mochi.application import MochiApplication
from run import build_runtime


class EllipticalIntentTests(unittest.TestCase):
    def test_explicit_payload_gives_demonstrative_its_referent(self):
        cases=(
            ("Arrange these A to Z: juniper, Alder, ash","alphabetical","Alder, ash, juniper"),
            ("Sort from Z–A: juniper; Alder; ash","alphabetical_desc","juniper, ash, Alder"),
            ("Alphabetically sort them: tulip, Iris, rose","alphabetical","Iris, rose, tulip"),
            ("Reverse it: 10, 20, 30","reverse","30, 20, 10"),
            ("Remove duplicates: m, T, m, t","unique","m, T, t"),
            ("Convert these to bullet points: tulip; violet","bullets","- tulip\n- violet"),
            ("Make a numbered list: tulip; violet","numbered","1. tulip\n2. violet"),
            ("Join with commas:\ntulip\nviolet","commas","tulip, violet"),
            ("Rewrite in uppercase: naïve café","upper","NAÏVE CAFÉ"),
            ("Make ‘  A QUIET Day  ’ lower case","lower","  a quiet day  "),
            ('Convert "River: mist" to all caps',"upper","RIVER: MIST"),
            ("Number them: remember my note is green; second","numbered","1. remember my note is green\n2. second"),
        )
        for prompt,op,expected in cases:
            with self.subTest(prompt=prompt):
                self.assertEqual(text_tasks.transform(prompt),(op,expected,"completed"))
        for prompt in ("Reverse: pond","Reverse this: scenic walk"):
            self.assertEqual(text_tasks.transform(prompt)[2],"clarify")
        self.assertEqual(text_tasks.transform("Reverse this list: pond"),("reverse","pond","completed"))

    def test_absence_of_scope_or_format_is_not_authority(self):
        for prompt in (
                "Sort these: 20, 2, 10","Number: 10","Make it into something better.",
                "Convert 12 US cups to ml","Convert: 250 ml to liters","Convert these to ounces: 3, 4",
                "Convert it into a PDF: hello","Sort my downloads: cedar, rose",
                "Don't make this uppercase: that is private","Remember that I number these: lamp, shelf",
                "Make it uppercase and send it: private text","Reverse the action: delete the file",
                'Write "quiet" in all caps and email it',"Make ‘mismatched quote' uppercase",
                "Number the items we discussed earlier","Make a numbered list of my notes",
                "Turn it into uppercase", "Could you uppercase my secret?"):
            self.assertIsNone(text_tasks.transform(prompt),prompt)
        for prompt in ("Convert 12 US cups to ml","Convert: 250 ml to liters"):
            self.assertIsNotNone(kitchen.handle(prompt))
        self.assertEqual(text_tasks.transform("Make a numbered list: one; two, three")[2],"clarify")
        self.assertEqual(text_tasks.transform("Uppercase: "+"a"*1601)[2],"clarify")

    def test_panel_conversion_dispatch_preserves_both_routes(self):
        class NoModel:
            def generate(self,**kwargs):
                raise AssertionError("Explicit deterministic operation should not invoke a model")
        with tempfile.TemporaryDirectory() as d, patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"}):
            app=MochiApplication(build_runtime(Path(d)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),
                              consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            before=app.runtime.memory.records_for_agent("mochi-local")
            for prompt,expected in (("Convert these into a numbered list: spruce, fir","1. spruce\n2. fir"),
                                    ("Convert to lowercase: Copper and BIRCH","copper and birch"),
                                    ("Convert ‘Spruce: Fir’ to uppercase","SPRUCE: FIR")):
                self.assertIsNone(kitchen.handle(prompt))
                self.assertIsNone(panel.handle(app,"mochi-local",prompt))
                result=talk.respond(app,"mochi-local",prompt,session_id="ellipsis-panel")
                self.assertEqual(result["text"],expected)
                self.assertFalse(result["history_retained"])
                self.assertEqual(result["decision"]["code"],"bounded_text_transform")
            self.assertIn("1000",str(panel.handle(app,"mochi-local","Convert: 1 liter to ml")))
            self.assertEqual(before,app.runtime.memory.records_for_agent("mochi-local"))
            talk.STATES.clear()

    def test_paired_quotes_and_lexical_scope(self):
        cases=(
            ("What does the term ‘kestrel’ mean?","define","kestrel"),
            ("Meaning of \"garnet\"","define","garnet"),
            ("What’s meant by 'monsoon'?","define","monsoon"),
            ("Find other words for “elated”.","synonyms","elated"),
            ("What words mean the same as gentle?","synonyms","gentle"),
            ("Words with the same meaning as 'gentle'","synonyms","gentle"),
            ("What is another word for ‘generous’?","synonyms","generous"),
        )
        for prompt,kind,word in cases:
            self.assertEqual(dictionary.lexical_intent(prompt),(kind,word))
        self.assertIn(dictionary.SOURCE,dictionary.handle("Define: “quartz”"))
        self.assertIn(dictionary.SOURCE,dictionary.handle("Synonyms: 'earnest'"))
        for prompt in (
            "What is a “cicada”?","What did my “teacher” mean?","What is meant by my previous statement?",
            "What does 'my friend' mean?","What does the ‘alarm’ mean in the building?",
            "What does “it” mean?","Define “unbalanced'","What is the price of ‘gold’?",
            "What words mean the same as 'send this' and send it?"
        ):
            self.assertIsNone(dictionary.lexical_intent(prompt),prompt)
        with patch.object(dictionary,"lookup",return_value=[]):
            self.assertIsNone(dictionary.handle("What does ‘zzzqxvx’ mean?"))


if __name__=="__main__":
    unittest.main()
