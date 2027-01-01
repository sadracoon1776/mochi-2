"""Read-only private source, no bundled dataset or benchmark prompts."""
import hashlib,io,json,os,time,tracemalloc,unittest,zipfile
from unittest.mock import patch
from mochi_model import compositional_reference as cr,offline_reasoning,academy,packs
import test_reviewed_chat_reasoning as fixture

class CompositionalReferenceTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ReviewedChatTests('test_actual_chat_rephrasing_and_no_memory_write')
        self.h.setUp();self.addCleanup(self.h.doCleanups)
    def test_real_http_exact_reference_and_boundaries(self):
        # Private fixture deck deliberately tiny, only tests lookup plumbing.
        rows=[{"id":f"MCF{x:05d}","split":"training_only","fact":f"An illustrative count is {x}.",
               "family":"arithmetic" if x%2 else "science","kind":"synthetic_formal",
               "rule":"fixture","source_ids":["F001"],"derivation":"Fixture count."} for x in range(1,7)]
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr(cr.MEMBER,''.join(json.dumps(r,sort_keys=True,separators=(',',':'))+'\n' for r in rows))
        raw=buf.getvalue()
        p=cr._archive_path(self.h.app)
        memory=self.h.app.runtime.memory.records_for_agent('mochi-local'); pack_state=packs.saved(self.h.app)
        self.assertIn('not installed',self.h.ask('Compositional facts')['text'])
        self.assertFalse(p.parent.exists())
        p.parent.mkdir();p.write_bytes(raw)
        with patch.multiple(cr,ARCHIVE_BYTES=len(raw),ARCHIVE_SHA256=hashlib.sha256(raw).hexdigest(),RECORDS=6,FAMILIES={'arithmetic':3,'science':3}):
            self.assertIn('6 records',self.h.ask('Compositional facts')['text'])
            for q,expected in [('Fact record: MCF00006',6),('Compositional fact: MCF00001',1),('Study compositional facts: science 3',6),('Study compositional facts: arithmetic 2',3)]:
                reply=self.h.ask(q)
                self.assertIn(f'count is {expected}',reply['text'])
                self.assertTrue(reply['reference_only']); self.assertTrue(reply['private_turn'])
                self.assertFalse(reply['history_retained'])
                self.assertIn(f'MCF{expected:05d}',self.h.ask('What is your source?')['text'])
            # No reading or permission change for unrelated prompts or visitors.
            with patch.object(cr,'_read_snapshot',side_effect=AssertionError('unexpected private source read')):
                for q in ['What is 2 plus 3?','Quote fact record: MCF00002','MCF00002','What is a fact?','Compositional facts are interesting','Do I have science homework?']:
                    self.assertIsNone(cr.handle(self.h.app,'mochi-local',q))
                denied=cr.handle(self.h.app,'visitor','Fact record: MCF00002')
                self.assertIn('authorized local owner',denied)
                self.assertIn('No such',self.h.ask('Study compositional facts: nonsense')['text'])
                self.assertIn('range',self.h.ask('Fact record: MCF99999')['text'])
            # Same size tamper may not reuse an earlier successful source.
            p.write_bytes(b'X'+raw[1:])
            self.assertIn("couldn't verify",self.h.ask('Fact record: MCF00001')['text'])
            self.assertIn('No verified fact',self.h.ask('What is your source?')['text'])
            p.write_bytes(raw)
            if os.name!='nt':
                symlink=p.with_name('link-source.zip');p.rename(symlink);p.symlink_to(symlink)
                self.assertIn("couldn't verify",self.h.ask('Fact record: MCF00001')['text'])
                p.unlink();symlink.rename(p)
            self.assertEqual(p.read_bytes(),raw)
        self.assertEqual(self.h.app.runtime.memory.records_for_agent('mochi-local'),memory)
        self.assertEqual(packs.saved(self.h.app),pack_state)
        self.assertEqual(self.h.adapter.calls,0)

    def test_applied_rules_and_source_projection(self):
        before=self.h.app.runtime.memory.records_for_agent('mochi-local')
        prompts=[
          ('How many protons does carbon have?','6 protons'),
          ('How many protons are in an aluminium atom?','13 protons'),
          ('A hypothetical nucleus has 9 protons and mass number 19. How many neutrons?','10 neutrons'),
          ('A nucleus has 30 protons and a mass number of 65. How many neutrons?','35 neutrons'),
          ('What is the arithmetic mean of 11, 17, and 20?','16'),
          ('Mean of 1.2, 1.5 and 1.8','3/2'),
          ('How many bits are in 37 bytes?','296 bits'),
          ('At 72 bpm, how many seconds for 9 beats?','15/2 seconds'),
          ('A map at scale 1:50000 shows 3.2 cm. How many kilometres is that?','8/5 km'),
          ('If a recipe uses 75 g dry rice for 3 servings, how much dry rice for 8 servings?','200 g'),
          ('If a recipe uses 390 mL water for 6 portions, how much water for 9 portions?','585 mL'),
        ]
        for q,expected in prompts:
            r=self.h.ask(q);self.assertIn(expected,r['text'],(q,r))
            if 'protons' in expected:self.assertTrue(r['private_turn'],(q,r))
            else:self.assertEqual(r['reasoning']['source'],'local_deterministic')
        # Invalid quantities conflict or lack information, no guesses.
        for q in ['A nucleus has 8 protons and mass number 4. How many neutrons?',
                  'At 0 bpm, how many seconds for 12 beats?',
                  'If a recipe uses 120 g dry rice for 2 portions, how much cooked rice for 5 portions?',
                  'A map at scale 1:0 shows 4 cm. How many kilometers is that?']:
            r=self.h.ask(q);self.assertIn(r['reasoning']['status'],('contradictory','insufficient'))
        for q in ['How many bits of my computer are free?','At 120 bpm, how fast should I drive?',
                  'What is the mean of my recent mood?','How many protons does an oxygen molecule have?',
                  'If a recipe uses 74 C chicken for 2 portions, how much chicken for 4 portions?',
                  'A map shows 4 cm. How many kilometers is that?','What is the current mass number of the iron on my desk?']:
            self.assertIsNone(offline_reasoning._explicit_applied_quantities(q))
            self.assertIsNone(academy._element_proton_reference(*academy._foundations()[::2],q))
        self.assertEqual(self.h.adapter.calls,0)
        self.assertEqual(self.h.app.runtime.memory.records_for_agent('mochi-local'),before)

    def test_applied_quantity_and_proton_gates_do_not_churn_regex_cache(self):
        import re
        from fractions import Fraction
        # Valid and invalid targeted frames use retained compiled patterns;
        # unrelated prompts should not enter a matcher or normalize again.
        cases = {
            "What is the arithmetic mean of 2, 3, and 4?": "3",
            "How many bıts are in 4 bytes?": "32 bits (8 bits per byte).",
            "At 120 bpm, how many seconds for 9 beats?": "9/2 seconds at the stated constant pulse.",
            "A nucleus has 4 protons and mass number 9. How many neutrons?": "5 neutrons, from the stated counts.",
            "A map at scale 1:25000 shows 4 cm. How many kilometres is that?": "1 km, assuming the stated map scale.",
            "If a recipe uses 80 g dry rice for 2 portions, how much dry rice for 3 portions?": "120 g of dry rice, by proportional ingredient scaling; cooking time and safety temperatures do not scale this way.",
        }
        with patch.object(re,"_compile",side_effect=AssertionError("dynamic regex/cache access")):
            for q,expected in cases.items():
                self.assertEqual(offline_reasoning._explicit_applied_quantities(q).answer,expected)
            for q in ("What's your name?","How are you today?","At noon, do we eat lunch?",
                      "A map is on the desk.", "What is the mean of my recent mood?",
                      "How many bits are free on my computer?", "I had a cup of rice."):
                self.assertIsNone(offline_reasoning._explicit_applied_quantities(q))
        info,_,rows=academy._foundations()
        with patch.object(academy,"_foundation_key",side_effect=AssertionError("unrelated normalization")), patch.object(re,"_compile",side_effect=AssertionError("dynamic regex/cache access")):
            for q in ("How are you?","What does oxygen mean?","How many electrons does oxygen have?"):
                self.assertIsNone(academy._element_proton_reference(info,rows,q,key=q.casefold()))
            self.assertEqual(academy._element_proton_reference(info,rows,"How many protons does oxygen have?",key="how many protons does oxygen have"),"Oxygen has 8 protons per nucleus.")
