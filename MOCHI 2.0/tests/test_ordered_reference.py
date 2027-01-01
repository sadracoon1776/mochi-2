import unittest
from unittest.mock import patch
from mochi_model import academy,packs
class OrderedSourceTest(unittest.TestCase):
    def test_ranked_positions_and_scope(self):
        planets="Mercury Venus Earth Mars Jupiter Saturn Uranus Neptune".split()
        ordinal="first second third fourth fifth sixth seventh eighth".split()
        for i,(word,planet) in enumerate(zip(ordinal,planets),1):
            for q in (f"Which planet is {word} from the Sun?",f"What is the {word} planet from the Sun?"):
                with self.subTest(q=q):
                    ans=academy.foundation_direct(q)
                    self.assertIsInstance(ans,packs.PrivateReference);self.assertEqual(str(ans),planet)
                    self.assertIn("card F104",ans.source_text);self.assertIn(f"position {i}.",ans.source_text)
        for q,p in (("Which planet is farthest from the Sun?","Neptune"),("What planet lies nearest to the Sun?","Mercury")):
            self.assertEqual(str(academy.foundation_direct(q)),p)
    def test_does_not_generalize_wrong_dimension(self):
        for q in ("Which planet is closest to Earth?","Which planet is hottest?","Which planet is third from Mars?",
                  "Which exoplanet is nearest to the Sun?","Which planet is nearest to the Sun tonight?","Which planet is the ninth from the Sun?",
                  "Which star is nearest to the Sun?","Is Earth the closest planet to the Sun?"):
            with self.subTest(q=q): self.assertIsNone(academy.foundation_direct(q))
    def test_tampered_or_malformed_source_fails_closed(self):
        info,by_key,by_id=academy._foundations()
        self.assertIsNone(academy._ordered_planet_reference(info,{"F104":dict(by_id["F104"],answer="Mercury, Venus.")},"Which planet is second from the Sun?"))
        with patch.object(academy,"_foundations",side_effect=ValueError("integrity")):
            self.assertIsNone(academy.foundation_direct("Which planet is second from the Sun?"))
