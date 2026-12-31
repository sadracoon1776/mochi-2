"""The home-built eardrum remains advisory with identical score arithmetic."""
import math
import random
import re
import unittest
from mochi_model.model import pathway_routing as pr

def original_hint(text):
    if not isinstance(text,str) or not 0<len(text)<=2400:
        return None
    counts,vocabulary=pr._intent_weights()
    words=re.findall(r"[a-z]+",text.casefold())[:80]
    tokens=sorted(set(words+[a+"_"+b for a,b in zip(words,words[1:])]) & vocabulary)
    if len(tokens)<2:return None
    scores={label:sum(math.log((row[w]+1)/(sum(row.values())+len(vocabulary))) for w in tokens)
            for label,row in counts.items()}
    top=sorted(scores,key=lambda name:(-scores[name],name))
    peak=scores[top[0]]
    prob=1/sum(math.exp(v-peak) for v in scores.values())
    if prob<.67 or peak-scores[top[1]]<.8:return None
    return {"intent":top[0],"score":round(prob,4),"source":"local_intent_hint","authority":"none"}

class InnerIntentReuse(unittest.TestCase):
    def test_exact_score_and_abstention_on_fresh_combinations(self):
        rng=random.Random(73229)
        vocabulary=sorted(pr._intent_weights()[1])
        examples=[x for rows in pr.INTENT_EXAMPLES.values() for x in rows]
        cases=[None,"","x","a"*2401,"What does angry mean?",'Translate "I am angry" into Latin.']
        for _ in range(400):
            a,b=rng.sample(examples,2)
            cases.extend((a+" but "+b, b+"? "+a, " ".join(rng.sample(vocabulary,rng.randrange(1,45))),a+" "+a))
        for text in cases:
            self.assertEqual(pr.intent_hint(text),original_hint(text),text)
        for x in examples:
            hint=pr.intent_hint(x)
            if hint:self.assertEqual(hint["authority"],"none")
