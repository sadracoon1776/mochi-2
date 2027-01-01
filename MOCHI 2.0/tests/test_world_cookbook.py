import unittest
from pathlib import Path
from unittest.mock import patch
from mochi_model import packs,reference_preflight as refs
import update

class WorldCookbookTests(unittest.TestCase):
    def test_manifest_source_and_closed_retrieval(self):
        p=packs._bundled_pack('world-home-cooking')
        self.assertEqual(p['retrieval_scope'],'named')
        self.assertEqual(len(p['knowledge']),66)
        self.assertEqual(sum(e['status']=='recipe_record' for e in p['knowledge']),40)
        self.assertTrue(all('http' not in e['text'] for e in p['knowledge']))
        self.assertTrue(all('http' not in s['text'] for s in p['speech']))
        self.assertEqual(refs.verify()[0],45)
        self.assertEqual(refs.verify_cookbook_pack(),refs.COOKBOOK_PACK_ROW[0])
        self.assertTrue(update.wanted(refs.COOKBOOK_PACK_PATH))
        with self.assertRaises(ValueError):
            refs.verify_bytes(refs.COOKBOOK_PACK_PATH,b'corrupt',refs.COOKBOOK_PACK_ROW)
    def test_live_named_study_and_ambiguity_no_writes(self):
        import test_reviewed_chat_reasoning as fixture
        h=fixture.ReviewedChatTests('test_actual_chat_rephrasing_and_no_memory_write')
        h.setUp();self.addCleanup(h.doCleanups)
        owner='mochi-local'
        before=h.app.runtime.memory.records_for_agent(owner)
        prior=packs.saved(h.app)
        for q,frag in [
            ('Do you know the book called cultural cookbook?','MOCHI World Home Cooking'),
            ('Study cultural cookbook: Asian kitchens','moong dal khichdi'),
            ('Study world cooking: recipe for jollof rice','West Africa-inspired'),
            ('Study world home cooking: Mexican-style tomato rice','Mexico-inspired'),
            ('Study cultural cookbook: miso soup','miso paste'),
            ('Recipe for jollof rice','West Africa-inspired'),
            ('How do I cook egg fried rice?','74°C/165°F'),
            ("Recipe for tomato rice","don't have an exact local recipe"),
            ('Study cultural cookbook: Africa and Mediterranean kitchens','couscous'),
            ('Study cultural cookbook: kitchen safety','74°C/165°F'),
            ('Study cultural cookbook: tomato rice','usable matching reference'),
            ('Study cultural cookbook: chicken lobster stew','usable matching reference'),
            ('Study cultural cookbook: recipes for imaginary dishes','usable matching reference'),
        ]:
            reply=h.ask(q)
            self.assertIn(frag.casefold(),reply['text'].casefold(),(q,reply))
        q=h.ask('Study cultural cookbook: egg fried rice')
        self.assertIn('74°C/165°F',q['text'])
        self.assertIn('24 hours',q['text'])
        origin=h.ask('Where did that come from?')['text']
        self.assertIn('food.gov.uk',origin)
        self.assertIn('not kitchen-tested',origin)
        self.assertEqual(packs.search(h.app,'egg fried rice'),[])
        self.assertEqual(packs.saved(h.app),prior)
        self.assertEqual(h.app.runtime.memory.records_for_agent(owner),before)
        self.assertEqual(h.adapter.calls,0)

    def test_cultural_identity_exact_and_namesake_boundaries(self):
        import test_reviewed_chat_reasoning as fixture
        h=fixture.ReviewedChatTests('test_actual_chat_rephrasing_and_no_memory_write')
        h.setUp();self.addCleanup(h.doCleanups)
        owner='mochi-local'
        before=h.app.runtime.memory.records_for_agent(owner)
        for q,frag in [
            ("What is kankoro mochi?","Goto area"),
            ("Define bakudan onigiri","Shimane Prefecture"),
            ("What is Ceebu Jën?","Senegalese rice-and-fish"),
            ("What is arroz con gandules?","pigeon peas"),
            ("Study cultural cookbook: kankoro mochi","glutinous rice"),
        ]:
            out=h.ask(q)
            self.assertIn(frag.casefold(),out["text"].casefold(),(q,out))
            self.assertNotIn("Ingredients:",out["text"])
        self.assertIn("maff.go.jp",h.ask("Where did that come from?")["text"])
        self.assertEqual(h.adapter.calls,0)
        with patch.object(packs,"_mounted_pack",side_effect=AssertionError("non-food definition opened cookbook")):
            for q in ("Mochi, wave","Mochi, who are you?","What is Mochi?","What is rice?","100 ml rice to g","What is a fictional kankoro mochi planet?"):
                self.assertIsNone(packs.cookbook_identity(h.app,owner,q))
        for q in ("Mochi, wave","Mochi, who are you?","100 ml rice to g"):
            out=h.ask(q)
            self.assertNotIn("Kankoro",out["text"])
            self.assertNotIn("MOCHI World Home Cooking",out["text"])
        dry=h.ask("Convert 100 ml dry rice to g")["text"]
        cooked=h.ask("Convert 100 ml cooked rice to g")["text"]
        self.assertNotEqual(dry,cooked)
        self.assertIn("dry white long-grain rice",dry.lower())
        self.assertIn("cooked white long-grain rice",cooked.lower())
        self.assertIn("78.2 g",dry)
        self.assertIn("66.8 g",cooked)
        ambiguous=h.ask("Convert 100 ml rice to g")["text"]
        self.assertIn("Specify a supported ingredient",ambiguous)
        self.assertNotIn("≈",ambiguous)
        out=h.ask("Recipe for invented starfruit rice stew")["text"]
        self.assertIn("May I check a reliable source?",out)
        self.assertNotIn("Ingredients:",out)
        self.assertEqual(h.app.runtime.memory.records_for_agent(owner),before)
        self.assertEqual(packs.saved(h.app),[])


    def test_practical_and_categorized_cookbook_native(self):
        import test_reviewed_chat_reasoning as fixture
        h=fixture.ReviewedChatTests('test_actual_chat_rephrasing_and_no_memory_write')
        h.setUp();self.addCleanup(h.doCleanups)
        before=h.app.runtime.memory.records_for_agent('mochi-local')
        for query, expected in [
            ("Recipe for corn chowder", "Home adaptation"),
            ("Recipe for apple brown betty", "175°C"),
            ("Recipe for skillet cornbread", "74°C"),
            ("Recipe for scrambled eggs", "no liquid egg"),
            ("Recipe for fried eggs", "both firm"),
            ("Recipe for hard boiled eggs", "fully firm"),
            ("Study world cooking: stove safety", "Never use water"),
            ("Study world cooking: category victorian", "apple brown betty"),
            ("Recipe for imaginary moon pudding in category eggs", "These are alternatives"),
            ("Study home and wilderness: campfire basics", "No accelerants"),
            ("Study home and wilderness: a frame shelter", "no fire"),
            ("Study home and wilderness: cleaning surfaces", "Never mix"),
            ("Study home and wilderness: bleach and vinegar", "Do not combine"),
            ("Study home and wilderness: backcountry drinking water", "chemical contamination"),
        ]:
            out=h.ask(query)
            self.assertIn(expected.lower(),out['text'].lower(),(query,out))
        for q in ["Recipe for imaginary star stew", "Recipe for imagined soup in category unknown",
                  "Recipe for tomato rice"]:
            out=h.ask(q)['text']
            self.assertIn("May I check a reliable source?",out)
            self.assertNotIn("Ingredients:",out)
        for q in ("campfire basics", "bleach and vinegar", "scrambled eggs","category eggs"):
            self.assertEqual(packs.search(h.app,q),[])
        self.assertEqual(packs.saved(h.app),[])
        self.assertEqual(h.app.runtime.memory.records_for_agent('mochi-local'),before)
        self.assertEqual(h.adapter.calls,0)
        self.assertEqual(refs.verify_practical_pack(),refs.PRACTICAL_PACK_ROW[0])

    def test_everyday_practical_entrypoint_and_nonmatching_controls(self):
        import test_reviewed_chat_reasoning as fixture
        h=fixture.ReviewedChatTests('test_actual_chat_rephrasing_and_no_memory_write')
        h.setUp();self.addCleanup(h.doCleanups)
        before=h.app.runtime.memory.records_for_agent('mochi-local')
        for q,expected in (
            ("How to make a campfire","No accelerants"),
            ("How do I clean my house","Never mix"),
            ("How do I clean my house top to bottom","damp-mop"),
            ("Study home and wilderness: housecleaning checklist","Clean bathrooms with separate tools"),
            ("Study home and wilderness: cleaning surfaces","Remove dirt first"),
            ("How do I pitch an A-frame tent with sticks","no fire"),
            ("How do I use a stove","Never use water"),
            ("How do I cook an egg on the stove","both firm"),
            ("How do I cook eggs on the stove","no liquid egg"),
        ):
            out=h.ask(q)
            self.assertIn(expected.lower(),out["text"].lower(),(q,out))
            self.assertFalse(out.get("history_retained",False))
        with patch.object(packs,"_mounted_pack",side_effect=AssertionError("ordinary question opened a practical pack")):
            for q in ("a campfire story", "I don't know how to make a campfire", "can I mix bleach and vinegar", "my house", "note: how to make a campfire", "what is a stove"):
                self.assertIsNone(packs.practical_direct(h.app,"mochi-local",q))
        with patch.object(packs,"_mounted_pack",return_value=None):
            self.assertIn("won't guess",str(packs.practical_direct(h.app,"mochi-local","How to make a campfire")))
        self.assertEqual(h.app.runtime.memory.records_for_agent('mochi-local'),before)
        self.assertEqual(h.adapter.calls,0)
        self.assertEqual(packs.saved(h.app),[])
