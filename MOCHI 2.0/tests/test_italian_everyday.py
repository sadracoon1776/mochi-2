"""Bounded everyday grammar and high-risk local-draft abstention."""
import unittest
from mochi_model import italian_everyday as e, translation_display as d

class EverydayTests(unittest.TestCase):
    def check(self,en,it):
        for source,target,text,expected in (("en","italian",en,it),("it","english",it,en)):
            response=d.preview_with_local_model(text,target,None,"mochi-local",enabled=False,source=source)
            self.assertEqual(response["status"],"meaning_preserved",text)
            self.assertEqual(response["translation"],expected)
            self.assertEqual(response["method"],"bounded_everyday_grammar")

    def test_fresh_combinations_first_person_number_color_and_location(self):
        for en,it in (
            ("We bought six pears and two eggs.","Abbiamo comprato sei pere e due uova."),
            ("I didn't buy three notebooks.","Non ho comprato tre quaderni."),
            ("We need one bottle.","Ci serve una bottiglia."),
            ("I don't need four loaves of bread.","Non mi servono quattro pagnotte di pane."),
            ("We would like five tickets, please.","Vorremmo cinque biglietti, per favore."),
            ("I bought one kilogram of flour and half a litre of water.","Ho comprato un chilogrammo di farina e mezzo litro di acqua."),
            ("We didn't buy two grams of sugar.","Non abbiamo comprato due grammi di zucchero."),
            ("I left my red jacket on the chair.","Ho lasciato la mia giacca rossa sulla sedia."),
            ("We didn't leave our green book near the door.","Non abbiamo lasciato il nostro libro verde vicino alla porta."),
            ("I left the white umbrella next to the window.","Ho lasciato l'ombrello bianco accanto alla finestra."),
        ):self.check(en,it)
        # Unseen combinations reuse the same compositional slots, not full
        # fixed test-sentence pairs. Verify all components in both directions.
        for number,en_n,it_n in ((2,"two","due"),(7,"seven","sette"),(12,"twelve","dodici")):
            for en_o,it_o in (("notebooks","quaderni"),("bottles","bottiglie"),("apples","mele")):
                self.check(f"I would like {en_n} {en_o}.",f"Vorrei {it_n} {it_o}.")

    def test_independent_direct_composition_matrix(self):
        # Independent expected surface forms, not the implementation's lookup
        # tables. Both directions, varied quantities and punctuation.
        objects=[("one ticket","un biglietto"),("seven pears","sette pere"),("nine eggs","nove uova"),
                 ("eleven notebooks","undici quaderni"),("one bottle","una bottiglia"),
                 ("two kilograms of rice","due chilogrammi di riso"),("half a kilogram of sugar","mezzo chilogrammo di zucchero"),
                 ("three litres of juice","tre litri di succo")]
        verbs=[("I bought","Ho comprato","Ho comprato"),("We bought","Abbiamo comprato","Abbiamo comprato"),
               ("I didn't buy","Non ho comprato","Non ho comprato"),("We didn't buy","Non abbiamo comprato","Non abbiamo comprato"),
               ("I need","Mi serve","Mi servono"),("We need","Ci serve","Ci servono"),
               ("I don't need","Non mi serve","Non mi servono"),("We don't need","Non ci serve","Non ci servono"),
               ("I would like","Vorrei","Vorrei"),("We would like","Vorremmo","Vorremmo")]
        cases=[]
        for en,one,many in verbs:
            for n,(eng,ita) in enumerate(objects):
                end="." if n%2==0 else "!"
                cases.append((en+" "+eng+end,(one if eng.startswith(("one ","half ")) else many)+" "+ita+end))
        cases.extend((
            ("I left our yellow notebook on the chair.","Ho lasciato il nostro quaderno giallo sulla sedia."),
            ("We left my black umbrella on the desk.","Abbiamo lasciato il mio ombrello nero sulla scrivania."),
            ("I didn't leave the green jacket near the door.","Non ho lasciato la giacca verde vicino alla porta."),
            ("We would like two pears and one ticket, please.","Vorremmo due pere e un biglietto, per favore."),
            ("I don't need one bottle and three tickets.","Non mi servono una bottiglia e tre biglietti."),
        ))
        self.assertEqual(len(cases),85)
        for en,it in cases:
            with self.subTest(english=en):self.check(en,it)

    def test_full_parse_and_ambiguous_context_fail_closed(self):
        for text,source,target in (
            ("I need two bottles or three apples.","en","italian"),
            ("I need two bottles?","en","italian"),
            ("I didn't buy two apples and three pears and four tickets.","en","italian"),
            ("Mi serve due bottiglie.","it","english"),
            ("Ho lasciato la mia giacca rosso sulla sedia.","it","english"),
            ("I left my notebook on the desk.","en","italian"),
            ("I bought two kilos of milk.","en","italian"),
            ("I bought three apples. An unsupported sentence.","en","italian"),
        ):
            response=d.preview_with_local_model(text,target,None,"mochi-local",source=source)
            self.assertEqual(response["status"],"unavailable",text)
            self.assertIsNone(response["translation"])
        result=d.preview_with_local_model("Ci siamo? Buon anno!","english",None,"mochi-local",enabled=True,source="it")
        self.assertEqual(result["reason"],"ambiguous_context")
        self.assertIsNone(result["translation"])
        self.assertGreaterEqual(len(result["alternatives"]),2)
        self.assertIn("Are we all set? Happy New Year!",result["alternatives"])
        self.assertTrue(all(reading.endswith("Happy New Year!") for reading in result["alternatives"]))
        result=d.preview_with_local_model("Non mi servono quattro panini.","english",None,"mochi-local",source="it")
        self.assertIsNone(result["translation"])
        self.assertEqual(result["reason"],"ambiguous_context")
        self.assertIn("sandwich(es)",result["alternatives"])

    def test_conservative_draft_gate(self):
        for text,answer,source,target in (
            ("I left my blue notebook on the table.","Ho lasciato il libro rosso sul tavolo.","en","it"),
            ("Non ho comprato il pane.","I bought the bread.","it","en"),
            ("I bought three apples.","Ho comprato due mele.","en","it"),
            ("Ho comprato un chilo di patate.","I bought a pound of potatoes.","it","en"),
            ("She bought a loaf of bread.","Ha comprato un sacco di pane.","en","it"),
            ("I meant the bank by the river.","Intendevo la banca sul fiume.","en","it"),
            ("La bambina dorme.","The child is sleeping.","it","en"),
        ):self.assertIsNotNone(e.draft_mismatch(text,answer,source,target),text)
        for text,answer,source,target in (
            ("I didn't see your blue notebook.","Non ho visto il tuo taccuino blu.","en","it"),
            ("We have five minutes.","Abbiamo cinque minuti.","en","it"),
            ("Are you happy?","Sei felice?","en","it"),
            ("I have the umbrella.","Ho l'ombrello.","en","it"),
            ("Ho comprato due chili di patate.","I bought two kilos of potatoes.","it","en"),
        ):self.assertIsNone(e.draft_mismatch(text,answer,source,target),text)
