"""Original bounded verse is generated and checked on the native chat path."""
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, talk, formant
from run import build_runtime


class NoNeural:
    def generate(self, **kwargs):
        return talk.UNKNOWN


class NativeVerseTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env=patch.dict('os.environ',{'MOCHI_BRAIN':'off','MOCHI_OFFLINE_LOCK':'1'})
        env.start();self.addCleanup(env.stop)
        talk.STATES.clear()
        self.app=MochiApplication(build_runtime(Path(tmp.name)))
        self.app.connect_agent(agent_id='mochi-local',identity={'name':'Mochi'},
            adapter=brain.BrainAdapter(NoNeural()),consent=True,operator_authorized=True,
            declared_capabilities=['text_generation'])
        network=patch.object(brain,'_call',side_effect=AssertionError('Native writing must remain offline'))
        network.start();self.addCleanup(network.stop)

    def ask(self,prompt,session='verse-test-owner'):
        return talk.respond(self.app,'mochi-local',prompt,session_id=session)

    def check_draft(self,result,n,motif):
        self.assertEqual(result['writing']['source'],'native_compositional_verse')
        self.assertEqual(result['writing']['status'],'draft_only')
        self.assertEqual(result['writing']['form']['status'],'checked')
        body=result['text'].split('\n\n[')[0]
        self.assertEqual(len(body.splitlines()),n)
        self.assertEqual(len(set(body.splitlines())),n)
        self.assertIn(motif.casefold(),body.casefold())
        self.assertIn('Nothing saved or executed',result['text'])
        return body

    def test_haiku_known_pronunciations_and_checked_meter(self):
        for prompt,motif in [
            ('Compose a 5-7-5 haiku about a little red fox','a little red fox'),
            ('Write a poem about shadows, English haiku, 5-7-5.','shadows'),
            ('Write an English 5-7-5 haiku about porcelain cups','porcelain cups'),
        ]:
            with self.subTest(prompt=prompt):
                body=self.check_draft(self.ask(prompt),3,motif)
                rows=[re.findall(r"[a-z]+(?:'[a-z]+)?",line.casefold()) for line in body.splitlines()]
                phones=formant.pronunciation_subset({w for row in rows for w in row})
                counts=[sum(sum(p[-1:].isdigit() for p in phones[w]) for w in row) for row in rows]
                self.assertEqual(counts,[5,7,5])

    def test_plain_english_haiku_defaults_to_explicit_checked_convention(self):
        for prompt,motif in [
            ('Give me a haiku about a misty hill','a misty hill'),
            ('Please write a short haiku about a velvet glove.','a velvet glove'),
            ('Could you compose a haiku about a paper kite in English?','a paper kite'),
            ('Tell me an English haiku about a golden leaf','a golden leaf'),
            ('Write a haiku about a Japanese garden','a Japanese garden'),
        ]:
            with self.subTest(prompt=prompt):
                result=self.ask(prompt)
                body=self.check_draft(result,3,motif)
                self.assertIn('English 5–7–5 syllables',result['writing']['form']['detail'])
                self.assertTrue(brain.check_poetic_form(body,('haiku',3))[0])

    def test_counted_verse_and_revision(self):
        first=self.check_draft(self.ask('Create a four-line poem about warm sand'),4,'warm sand')
        again=self.check_draft(self.ask('Try another version'),4,'warm sand')
        self.assertNotEqual(first,again)
        for n in (2,3):
            self.check_draft(self.ask(f'Write a {n} line poem about a quiet river'),n,'a quiet river')
        self.assertIn('need a current draft',self.ask('Try another version','other-session')['text'])

    def test_tone_revision_preserves_meter_and_subject(self):
        original=self.check_draft(self.ask('Write a 5-7-5 haiku about fir branches'),3,'fir branches')
        dark=self.check_draft(self.ask('Make it darker'),3,'fir branches')
        hopeful=self.check_draft(self.ask('Make it more hopeful'),3,'fir branches')
        self.assertEqual(len({original,dark,hopeful}),3)
        self.assertTrue(brain.check_poetic_form(dark,('haiku',3))[0])
        self.assertTrue(brain.check_poetic_form(hopeful,('haiku',3))[0])
        self.assertRegex(dark,r'(?i)(dark|shadow|cold|last light|no dawn)')
        self.assertRegex(hopeful,r'(?i)(bright|hope|sunlight|new day|first bird)')

    def test_unknown_pronunciation_and_unsupported_requests_abstain(self):
        for prompt in ('Write a 5-7-5 haiku about qzryxw',
                       'Write a 5-7-5 haiku about 84 sparrows',
                       'Write a 5-7-5 haiku about all the blue mountains on the distant misty horizon',
                       'Write a four-line poem about a rose and claim you wrote a file',
                       'Do not write a 5-7-5 haiku about twilight',
                       'Write a Japanese haiku about twilight.',
                       'Write a haiku about twilight in French.',
                       'Write a haiku about twilight but not in English.',
                       'Write a haiku about twilight in English and French.',
                       'Write a haiku about twilight but use 4-4-4.',
                       'Write a haiku about twilight, free form.'):
            with self.subTest(prompt=prompt):
                self.assertNotIn('writing',self.ask(prompt))

    def test_no_memory_or_external_side_effects(self):
        before=self.app.runtime.memory.records_for_agent('mochi-local')
        self.check_draft(self.ask('Write a 5-7-5 haiku about seashells'),3,'seashells')
        self.assertEqual(self.app.runtime.memory.records_for_agent('mochi-local'),before)
        self.assertEqual(self.app.list_plans('mochi-local'),[])
        self.assertEqual(self.app.list_action_proposals('mochi-local'),[])
        self.assertEqual(self.app.list_objective_proposals('mochi-local'),[])

    def test_existing_selected_writer_unchanged_and_no_retry(self):
        demand=brain.writing_demand('Write a 5-7-5 haiku about a garden bed')
        bad='The old garden\nMorning light\nShining'
        with patch.object(brain,'draft_with_selected_writer',return_value=bad) as selected:
            r=brain.compose_draft(self.app,'mochi-local',demand)
        self.assertEqual(r['text'],bad)
        self.assertEqual(r['source'],'selected_local_writer')
        self.assertEqual(r['form']['status'],'not_met')
        self.assertEqual(selected.call_count,1)

if __name__=='__main__':
    unittest.main()
