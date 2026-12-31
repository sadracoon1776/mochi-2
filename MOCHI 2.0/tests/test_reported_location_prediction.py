"""Present owner reports, past placement, and forecasts remain distinct."""
import unittest
from mochi_model import memory
import test_live_storage_recall as storage

class ReportedLocationPrediction(unittest.TestCase):
    def setUp(self):
        self.fixture=storage.LiveStorageRecallTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
    def ask(self,text):
        return self.fixture.ask(text)
    def test_reported_scope_recall_duplicate_correction_and_prediction(self):
        self.assertIn("remember",self.ask("My keys are in a bowl at home.").lower())
        self.assertIn("already",self.ask("At home, my keys are in a bowl.").lower())
        self.assertEqual(len(memory.notes(self.fixture.app,self.fixture.owner)),1)
        self.assertIn("remember",self.ask("My keys are in my bag at work.").lower())
        self.assertIn("Which situation",self.ask("Where are my keys?"))
        self.assertIn("bowl",self.ask("Where are my keys at home?"))
        self.assertIn("bag",self.ask("Where are my keys at work?"))
        before=self.fixture.app.runtime.memory.export_archive(agent_id=self.fixture.owner)
        self.ask("I predict my keys will be on the shelf at home tomorrow.")
        self.fixture.restart()
        answer=self.ask("Where are my keys at home?")
        self.assertIn("bowl",answer);self.assertIn("can't verify",answer);self.assertNotIn("shelf",answer)
        self.assertEqual(self.fixture.app.runtime.memory.export_archive(agent_id=self.fixture.owner),before)
        prompt=self.ask("My keys are on the shelf at home.")
        self.assertIn("conflicting wording",prompt)
        self.ask("No")
        self.assertIn("shelf",self.ask("Where are my keys at home?"))
        self.assertIn("bag",self.ask("Where are my keys at work?"))
        self.assertEqual(len(memory.notes(self.fixture.app,self.fixture.owner)),2)
    def test_placement_and_habit_not_conflated(self):
        self.ask("My bike is in the shed.")
        self.assertIn("reported location",self.ask("Where is my bike?"))
        self.assertIn("not a record of where you placed",self.ask("Where did I leave my bike?"))
        self.ask("I left my bike in the garage.")
        self.assertIn("reported past",self.ask("Where did I leave my bike?"))
        response=self.ask("Where is my bike?")
        self.assertIn("garage",response);self.assertIn("shed",response);self.assertIn("Which report",response)
        self.ask("At home, I keep my bike in the porch.")
        self.assertIn("porch",self.ask("Where do I keep my bike at home today?"))
    def test_predictive_hypothetical_sensitive_and_human_location_not_implicit_notes(self):
        examples=("My keys will be in the bowl tomorrow.","My keys might be in the bowl.",
                  "I predict my keys are in the bowl.","My keys are in the bowl tomorrow.",
                  'Someone said "my notebook is on the desk".',"My bike is in the shed if it rains.",
                  "My keys are in the bowl?","My sister is in Ottawa.","My child is at school.",
                  "My private key is in the drawer.","My API key is in the folder.",
                  "My keys are in the bowl and my notebook is on the shelf.")
        for text in examples:
            self.assertIsNone(memory.natural_note(text),text)
        self.ask("My notebook is on the desk.")
        before=self.fixture.app.runtime.memory.export_archive(agent_id=self.fixture.owner)
        self.ask("I predict my notebook will be on the shelf tomorrow.")
        self.assertEqual(self.fixture.app.runtime.memory.export_archive(agent_id=self.fixture.owner),before)
