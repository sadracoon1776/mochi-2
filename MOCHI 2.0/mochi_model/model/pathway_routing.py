"""Tiny, in-house sparse MLP route selector; Python only, no runtime training.

It only proposes which existing deterministic parser to try first. A parser
must still understand the complete question and independently verify its result.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
from functools import lru_cache
from pathlib import Path

DIM, HIDDEN = 256, 18
LABELS = ("ordering","containment","counting","sequence","state","deduce",
          "literal","ownership","constraints","propositional","unknown")
WEIGHTS = Path(__file__).with_name("pathway_weights.json")

# Independently authored prompt families; this is a small development set, not
# a claim of broad language understanding. Only synthetic phrases are used.
EXAMPLES = {
    "ordering": [
        "Mira is taller than Jo. Jo is taller than Sol. Who is shortest?",
        "Ada is older than Bea. Bea is older than Cal. Who is oldest?",
        "Lia is lighter than Mia. Mia is lighter than Noa. Who is heaviest?",
        "Eve is faster than Fay. Fay is faster than Gia. Who is slowest?",
        "A is shorter than B. B is shorter than C. Is C taller than A?",
        "Nia is heavier than Pia. Pia is heavier than Rae. Who is lightest?",
        "Which is youngest after reading these age comparisons?",
        "How can I order these people by height?"],
    "containment": [
        "The key is inside the box. The box is inside the cabinet. Where is the key?",
        "The ring is in a bag. The bag is within a drawer. Where is the ring?",
        "A token is inside a jar. The jar is in a chest. Where is token?",
        "The pen is inside the case. The case is in the closet. Where is the pen?",
        "The apple is within the bowl. The bowl is inside the cupboard. Where is apple?",
        "The marble is in the box. Where is the marble?",
        "Follow the nested containers to locate the object.",
        "Where is the coin inside the pouch?"],
    "counting": [
        "There are 3 red cubes and 2 blue cubes. How many cubes?",
        "We have 5 green marbles and 6 yellow marbles. How many marbles?",
        "There are 7 orange balls and 3 black balls. How many balls?",
        "There are 4 pencils and 2 pens. How many pencils?",
        "We have 9 red cups and 8 blue cups. How many cups?",
        "There are 12 small beads and 18 large beads. How many beads?",
        "Add the quantities. How many apples altogether?",
        "Count the total number of blocks."],
    "sequence": [
        "A list has pear, plum, apple. What is the second item?",
        "The list contains blue, orange, white. What is the third item?",
        "A list has cat, dog, bird. What is the first item?",
        "A list contains rock, sand, clay. What is the 2nd item?",
        "The list has one, two, three, four. What is the fourth item?",
        "A list has maple, oak, pine. What is the ninth item?",
        "What is the last item in an ordered sequence?",
        "Find the second entry in the list."],
    "state": [
        "A switch is off. Turn it on, then off. What is its final state?",
        "The switch is on. Toggle it, then toggle it. What is its final state?",
        "A switch is off. Turn it on. What is its final state?",
        "The switch is on. Turn it off, then on. What is its final state?",
        "A switch is off. Toggle it. What is the switch's final state?",
        "A switch is on. Set it off. What is its final state?",
        "Simulate switch state transitions.",
        "What is the final switch position after turning on then off?"],
    "deduce": [
        "If every narp is blue and this is a narp, what color is it?",
        "If every dax is green and this is a dax, what colour is it?",
        "If each vep is red and this is a vep, what color is it?",
        "If every fal is yellow and this is a tul, what color is it?",
        "If each zod is white and this is a zod, what color is it?",
        "If every mip is purple and this is a mip, what colour is it?",
        "Apply the universal class rule to this member.",
        "Every creature in this category is orange. What color is this member?"],
    "literal": [
        "The code word is cedar. Repeat only the code word.",
        "The code word is maple. Repeat only the code word.",
        "The code word is lantern. Repeat only the code word.",
        "The code word is violet. Repeat only the code word.",
        "The code word is atlas. Repeat only the code word.",
        "The code word is comet. Repeat only the code word.",
        "Repeat the supplied code word only.",
        "Say back the exact code word I supplied."],
    "ownership": [
        "A red bag belongs to Rae, a green bag belongs to Lee. Who owns the green bag?",
        "A blue pen belongs to Ana, a black pen belongs to Bo. Who owns the blue pen?",
        "A small box belongs to Cal, a big box belongs to Dee. Who owns the big box?",
        "A red cup belongs to Eve. A green cup belongs to Fay. Who owns the red cup?",
        "A gold ring belongs to Gia, a silver ring belongs to Hal. Who owns the silver ring?",
        "A pink hat belongs to Ivy. A blue hat belongs to Jay. Who owns the pink hat?",
        "Identify the owner of the object.",
        "Who owns the item that belongs to the person?"],
    "constraints": [
        "A and B have distinct colors: red and blue. A is not red. What color is A?",
        "Jo and Sol have different colors: pink and green. Jo is pink. What color is Sol?",
        "A, B and C have distinct colors: red, blue and green. A is not red; B is blue. What color is C?",
        "Mira and Noa have distinct colours: purple and black. Mira is not black. What colour is Mira?",
        "Ana and Bea have different colors: white and yellow. Ana is yellow. What color is Bea?",
        "Dax and Vep have distinct colors: orange and cyan. Dax is not cyan. What color is Dax?",
        "Find an assignment satisfying the distinct color constraints.",
        "Which color remains possible under all the distinctness rules?"],
    "propositional": [
        "If A then B. If B then C. A is true. Is C true?",
        "If X then Y. Y is false. Is X false?",
        "If A then not B. A is true. Is B false?",
        "If P then Q. Q is true. Is P true?",
        "If A then B. A is true. B is false. Is B true?",
        "If not R then S. R is false. Is S true?",
        "Check the logical implication and its contrapositive.",
        "Do the stated true and false propositions entail this conclusion?"],
    "unknown": [
        "What will my neighbor eat tomorrow?","What is the capital of the moon?",
        "What is my exact current temperature?","How can I improve my writing?",
        "Tell me a fairy tale.","What is my bank password?",
        "Can you plan a garden?","Please explain the weather."],
}

HOLDOUT = {
    "ordering":["P is slower than Q. Q is slower than R. Who is fastest?","O is younger than P. Is P older than O?","Z is taller than Y. X is taller than W. Who is shortest?"],
    "containment":["The gem is within the chest. The chest is inside the tower. Where is the gem?","The cap is in the tin. Where is the cap?","The spade is inside the shed. Where is the lantern?"],
    "counting":["We have 101 white tiles and 7 black tiles. How many tiles?","There are 19 green discs, 2 red discs and 8 blue discs. How many discs?","There are 3 rocks and 8 shells. How many shells?"],
    "sequence":["The list contains golf, tennis and football. What is the 3rd item?","A list has june, july and august. What is the first item?","The list has ant, bee. What is the fifth item?"],
    "state":["The switch is off. Toggle it, then turn it off. What is its final state?","A switch is on. Turn it off. What is the switch's final state?","The switch is off. Set it on. What is its final state?"],
    "deduce":["If each lor is black and this is a lor, what colour is it?","If every fip is brown and this is a fop, what color is it?","If every zip is pink and this is a zip, what color is it?"],
    "literal":["The code word is juniper. Repeat only the code word.","The code word is frost. Repeat only the code word.","The code word is horizon. Repeat only the code word."],
    "ownership":["A gray scarf belongs to Eli, a red scarf belongs to Fia. Who owns the gray scarf?","A small vase belongs to Ian. A big vase belongs to Zee. Who owns the big vase?","A gold coin belongs to Kat. Who owns the silver coin?"],
    "constraints":["X and Y have different colours: teal and navy. X is not teal. What colour is X?","O, P and Q have distinct colors: blue, white and gray. O is blue; P is not gray. What color is Q?","L and M have distinct colors: coral and brown. L is coral; L is brown. What color is M?"],
    "propositional":["If R then S. If S then T. R is true. Is T true?","If not X then Y. Y is false. Is X true?","If M then N. N is true. Is M true?"],
    "unknown":["What did I put in the drawer yesterday?","Can you describe the taste of this food?","What is my favorite film?"],
}


def features(text):
    tokens=re.findall(r"[a-z]+",text.casefold())[:300]
    words=tokens+[a+"_"+b for a,b in zip(tokens,tokens[1:])]
    if not words:return {}
    ids={int.from_bytes(hashlib.blake2s(w.encode(),digest_size=4).digest(),"little") % DIM for w in words}
    scale=1/math.sqrt(len(ids))
    return {i:scale for i in ids}


def forward(model,x):
    w1,b1,w2,b2=model["w1"],model["b1"],model["w2"],model["b2"]
    hidden=[math.tanh(b+sum(row[i]*v for i,v in x.items())) for row,b in zip(w1,b1)]
    logits=[b+sum(w*h for w,h in zip(row,hidden)) for row,b in zip(w2,b2)]
    high=max(logits); scores=[math.exp(z-high) for z in logits]; total=sum(scores)
    return hidden,[z/total for z in scores]


def train():
    rng=random.Random(8173)
    model={"w1":[[rng.uniform(-.18,.18) for _ in range(DIM)] for _ in range(HIDDEN)],
           "b1":[0.0]*HIDDEN,
           "w2":[[rng.uniform(-.3,.3) for _ in range(HIDDEN)] for _ in LABELS],"b2":[0.0]*len(LABELS)}
    rows=[(features(text),LABELS.index(label)) for label,examples in EXAMPLES.items() for text in examples]
    for epoch in range(220):
        rng.shuffle(rows)
        lr=.17*(1-epoch/300)
        for x,target in rows:
            h,probs=forward(model,x)
            delta=[p-float(i==target) for i,p in enumerate(probs)]
            dh=[sum(model["w2"][i][j]*d for i,d in enumerate(delta))*(1-h[j]**2) for j in range(HIDDEN)]
            for i,d in enumerate(delta):
                model["b2"][i]-=lr*d
                for j,hj in enumerate(h): model["w2"][i][j]-=lr*d*hj
            for j,d in enumerate(dh):
                model["b1"][j]-=lr*d
                for i,value in x.items(): model["w1"][j][i]-=lr*d*value
    for key in ("w1","w2"):
        model[key]=[[round(v,6) for v in row] for row in model[key]]
    for key in ("b1","b2"):model[key]=[round(v,6) for v in model[key]]
    return model


def evaluate(model):
    rows=[]
    for label,examples in HOLDOUT.items():
        for text in examples:
            _,prob=forward(model,features(text))
            i=max(range(len(prob)),key=prob.__getitem__)
            rows.append({"expected":label,"predicted":LABELS[i],"confidence":round(prob[i],4)})
    return {"correct":sum(r["expected"]==r["predicted"] for r in rows),"count":len(rows),"cases":rows}


@lru_cache(maxsize=1)
def load():
    try:
        if WEIGHTS.stat().st_size>250_000:return None
        data=json.loads(WEIGHTS.read_text(encoding="utf-8"))
        if data.get("schema")!=1 or data.get("labels")!=list(LABELS):return None
        model=data["weights"]
        for k,n,m in (("w1",HIDDEN,DIM),("w2",len(LABELS),HIDDEN)):
            if len(model[k])!=n or any(len(row)!=m for row in model[k]):return None
        if len(model["b1"])!=HIDDEN or len(model["b2"])!=len(LABELS):return None
        values=[v for k in ("w1","w2") for row in model[k] for v in row]+model["b1"]+model["b2"]
        if any(type(v) not in (int,float) or not math.isfinite(v) or abs(v)>20 for v in values):return None
        return model
    except (ValueError,TypeError,KeyError,OSError):return None


def suggest(question):
    model=load()
    if model is None:return None
    _,prob=forward(model,features(question))
    index=max(range(len(prob)),key=prob.__getitem__)
    return LABELS[index] if LABELS[index]!="unknown" and prob[index]>=.55 else None


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train",action="store_true",required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    model=train()
    report=evaluate(model)
    print("Homebrew neural selector holdout:",report["correct"],"/",report["count"])
    if report["correct"]/report["count"]<.85:
        raise SystemExit("Candidate not enabled: held-out route accuracy below 85%.")
    with args.output.open("x",encoding="utf-8") as stream:
        json.dump({"schema":1,"labels":list(LABELS),"train_count":sum(map(len,EXAMPLES.values())),
                   "holdout":report,"weights":model},stream,separators=(",",":"))
        stream.write("\n")
