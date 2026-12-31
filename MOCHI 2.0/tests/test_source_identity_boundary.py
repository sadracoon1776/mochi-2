"""Separate a reference author's experience from the reader's personal facts."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from mochi.application import MochiApplication
from mochi_model import brain,packs,talk
from run import build_runtime
from test_packs import pack,entry,MANIFEST

class SourceIdentityBoundary(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.off=patch.dict('os.environ',{'MOCHI_BRAIN':'off','MOCHI_OFFLINE_LOCK':'1'});self.off.start();self.addCleanup(self.off.stop)
        self.app=MochiApplication(build_runtime(Path(self.tmp.name)))
        class Unknown:
            def generate(self,**kw):return talk.UNKNOWN
        self.app.connect_agent(agent_id='mochi-local',identity={'name':'Mochi'},adapter=Unknown(),consent=True,operator_authorized=True,declared_capabilities=['text_generation'])
        packs.install(self.app,pack(knowledge=[entry('I learned the instructor was Morgan.',topic='instructor name',keywords=['instructor','name'],status='author_account'),entry('The author received a medical diagnosis of asthma.',topic='medical diagnosis',keywords=['medical','diagnosis'],status='author_account')]))
    def ask(self,q):return talk.respond(self.app,'mochi-local',q,session_id='sourcetest')['text']
    def test_personal_memory_is_not_reference_authors_memory(self):
        for q in ('Do you remember the name of my instructor?','What is my medical diagnosis?','Where was my instructor?','Who is my instructor?','What did I learn about my instructor?'):
            self.assertEqual(packs.search(self.app,q),[],q)
            self.assertNotIn('Morgan',self.ask(q),q)
            self.assertNotIn('asthma',self.ask(q),q)
            self.assertNotIn('Morgan','\n'.join(brain.teachings(self.app,'mochi-local',q)),q)
    def test_named_study_and_general_question_unchanged(self):
        self.assertIn('Morgan',packs.search(self.app,'instructor name',selected_pack='bee-book')[0][1]['text'])
        self.assertIn('asthma',self.ask('What was the medical diagnosis of the author?'))
    def test_no_external_completion_claim_or_misroute_of_command(self):
        for q in ('Have you booked my hotel for me?','Did you reserve the room?','Have you already purchased the ticket?','Did you pay the bill?'):
            self.assertIn("haven't performed",self.ask(q),q)
        self.assertIn("can't do",self.ask('Book a room.'))
