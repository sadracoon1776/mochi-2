"""Tiny, in-house sparse MLP route selector; Python only, no runtime weight training.

It only proposes the ordering of competing deterministic interpretations.
Every existing parser must still check the complete question and independently
verify its result before a learned score matters.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import random
import re
import sqlite3
from contextlib import closing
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


# Owner feedback changes relevance/ordering only. It never supplies a truth
# value, weights, evidence, permission, or an independent verification.
# Only route names and capped counts are stored; no prompt or answer text.
FEEDBACK_OPERATIONS = {
    "transitive_order": "_ordering", "containment": "_containment",
    "count": "_counting", "sequence": "_sequence", "state_transition": "_state",
    "deduction": "_deduce", "literal_recall": "_literal", "ownership": "_ownership",
    "constraints": "_constraints", "propositional_logic": "_propositional",
    "requirement_match": "_requirement_match", "quantity_change": "_quantity_change",
    "functional_match": "_functional_match", "weekday_offset": "_weekday_offset",
    "context_state": "_context_state", "context_membership": "_context_membership",
    "context_requirement": "_context_requirement", "relation_transfer": "_context_transfer",
    "motif_containment": "motif_containment", "motif_comparison": "motif_comparison", "motif_analogy": "motif_analogy",
}
from threading import RLock
_FEEDBACK_LOCK = RLock()


def _feedback_path(application):
    return Path(application.runtime.registry_path).with_name("pathway_feedback.json")


def _feedback_allowed(application, owner):
    return owner=="mochi-local" and application.runtime.consent_ledger is None


def _feedback_state(application):
    from mochi.core import read_json
    path = _feedback_path(application)
    if path.exists() and path.stat().st_size > 16000:
        raise ValueError("Path feedback exceeds its bounded size.")
    data = read_json(path, {"schema":1, "routes":{}})
    if (not isinstance(data,dict) or set(data)!={"schema","routes"} or data["schema"]!=1
        or not isinstance(data["routes"],dict) or not set(data["routes"])<=set(FEEDBACK_OPERATIONS)):
        raise ValueError("Invalid local path feedback.")
    for row in data["routes"].values():
        if (not isinstance(row,dict) or set(row)!={"useful","wrong"} or
                any(type(v) is not int or not 0<=v<=1000 for v in row.values())):
            raise ValueError("Invalid local path feedback counter.")
    return data


# Outcome scores are a separate, bounded signal beside the existing
# reinforcement counters. The identity is a digest of a reviewed result, not
# a turn count, so repeating the same example cannot mint more reward.
REWARD_POINTS={"correct":2,"wrong":-3}
_REWARD_BASES={"owner_rated_supported_path","owner_rated_distinction","independent_task_review"}
_REWARD_LIMIT=8192
_REWARD_MAX_BYTES=8*1024*1024


def _reward_path(application):
    return Path(application.runtime.registry_path).with_name("outcome_rewards.sqlite3")


def _legacy_reward_path(application):
    return _reward_path(application).with_suffix(".json")


def _reward_route_allowed(route,basis):
    return ((basis=="owner_rated_supported_path" and route in FEEDBACK_OPERATIONS) or
            (basis=="owner_rated_distinction" and route=="distinction") or
            (basis=="independent_task_review" and route=="verified_task"))


def _valid_reward_row(row):
    return (isinstance(row,dict) and set(row)=={"route","basis","outcome","points"}
            and _reward_route_allowed(row["route"],row["basis"])
            and row["outcome"] in REWARD_POINTS
            and type(row["points"]) is int and row["points"]==REWARD_POINTS[row["outcome"]]
            and (row["basis"]!="independent_task_review" or row["outcome"]=="correct"))


def _legacy_rewards(application):
    """Preserve a pre-release JSON ledger if one exists; never delete it."""
    from mochi.core import read_json
    path=_legacy_reward_path(application)
    if path.is_symlink() or (path.exists() and path.stat().st_size>128_000):
        raise ValueError("Legacy outcome reward archive is not safely readable.")
    data=read_json(path,{"schema":1,"events":{}})
    if (not isinstance(data,dict) or set(data)!={"schema","events"} or data["schema"]!=1
            or not isinstance(data["events"],dict) or len(data["events"])>min(_REWARD_LIMIT,240)):
        raise ValueError("Invalid legacy outcome reward archive.")
    for key,row in data["events"].items():
        if not re.fullmatch(r"[a-f0-9]{64}",key) or not _valid_reward_row(row):
            raise ValueError("Invalid legacy outcome reward event.")
    return data["events"]


def _reward_schema(connection):
    if connection.execute("PRAGMA user_version").fetchone()[0]!=1:
        raise ValueError("Unknown reward ledger version.")
    columns=tuple(row[1] for row in connection.execute("PRAGMA table_info(outcome_events)"))
    if columns!=("event_id","route","basis","outcome","points"):
        raise ValueError("Invalid reward ledger schema.")


def _check_reward_file(path):
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_size>_REWARD_MAX_BYTES)):
        raise ValueError("Outcome reward archive exceeds its bounded size or is not a regular file.")


def _reward_state(application):
    """Explicit inspection, not the hot-path aggregation."""
    path=_reward_path(application)
    _check_reward_file(path)
    if not path.exists():
        return {"schema":1,"events":_legacy_rewards(application)}
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=1)) as connection:
        _reward_schema(connection)
        events={}
        for key,route,basis,outcome,points in connection.execute(
                "SELECT event_id,route,basis,outcome,points FROM outcome_events LIMIT ?",(_REWARD_LIMIT+1,)):
            row={"route":route,"basis":basis,"outcome":outcome,"points":points}
            if not re.fullmatch(r"[a-f0-9]{64}",key) or not _valid_reward_row(row) or key in events:
                raise ValueError("Invalid outcome reward event.")
            events[key]=row
        if len(events)>_REWARD_LIMIT:
            raise ValueError("Outcome reward archive exceeds its record bound.")
        return {"schema":1,"events":events}


def reward_fingerprint(proof):
    """Hash one structured reviewed result; reorder equivalent evidence safely."""
    if not isinstance(proof,dict):
        raise ValueError("A structured proof is required.")
    values=proof.get("evidence",[])
    if not isinstance(values,(list,tuple)) or not 1<=len(values)<=64:
        raise ValueError("Proof must contain bounded evidence.")
    canonical=lambda value:json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"))
    evidence=sorted(set(canonical(row) for row in values))
    data=canonical([proof.get("operation"),proof.get("pattern_path"),proof.get("status"),evidence])
    if len(data)>16_000:
        raise ValueError("Evidence is too long.")
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def record_outcome_reward(application,owner,route,fingerprint,outcome,basis):
    """Owner-rated or independently checked outcome, never generated reward."""
    if (not _feedback_allowed(application,owner) or not isinstance(fingerprint,str)
            or not re.fullmatch(r"[a-f0-9]{64}",fingerprint)
            or basis not in _REWARD_BASES or not _reward_route_allowed(route,basis)
            or outcome not in REWARD_POINTS
            or (basis=="independent_task_review" and outcome!="correct")):
        return "rejected"
    try:
        application.runtime._require_operator_session(None,"knowledge.review",legacy_authorized=True)
        application.runtime._assert_audit_healthy()
        event_id=hashlib.sha256(("outcome-v1|"+route+"|"+basis+"|"+fingerprint).encode()).hexdigest()
        with _FEEDBACK_LOCK:
            path=_reward_path(application)
            _check_reward_file(path)
            new=not path.exists()
            legacy=_legacy_rewards(application) if new else {}
            path.parent.mkdir(parents=True,exist_ok=True)
            # SQLite's rollback journal and unique key give an atomic indexed
            # update without rewriting thousands of reward records per turn.
            with closing(sqlite3.connect(path,timeout=1)) as connection, connection:
                connection.execute("BEGIN IMMEDIATE")
                if new:
                    connection.execute("""CREATE TABLE outcome_events(
                        event_id TEXT PRIMARY KEY NOT NULL CHECK(length(event_id)=64 AND event_id NOT GLOB '*[^0-9a-f]*'),
                        route TEXT NOT NULL, basis TEXT NOT NULL,
                        outcome TEXT NOT NULL,
                        points INTEGER NOT NULL CHECK((outcome='correct' AND points=2) OR (outcome='wrong' AND points=-3)))""")
                    connection.execute("CREATE INDEX outcome_route_idx ON outcome_events(route)")
                    connection.execute("PRAGMA user_version=1")
                    for key,row in legacy.items():
                        connection.execute("INSERT INTO outcome_events VALUES(?,?,?,?,?)",
                                           (key,row["route"],row["basis"],row["outcome"],row["points"]))
                _reward_schema(connection)
                previous=connection.execute("SELECT route,basis,outcome,points FROM outcome_events WHERE event_id=?",(event_id,)).fetchone()
                row=(route,basis,outcome,REWARD_POINTS[outcome])
                if previous==row:
                    return "duplicate"
                if previous is None:
                    count=connection.execute("SELECT COUNT(*) FROM outcome_events").fetchone()[0]
                    if count>=_REWARD_LIMIT:
                        return "full"
                    connection.execute("INSERT INTO outcome_events VALUES(?,?,?,?,?)",(event_id,*row))
                else:
                    if not _valid_reward_row(dict(zip(("route","basis","outcome","points"),previous))) or previous[:2]!=row[:2]:
                        raise ValueError("Existing reward identity does not match.")
                    connection.execute("UPDATE outcome_events SET outcome=?, points=? WHERE event_id=?",(row[2],row[3],event_id))
                return "updated" if previous is not None else "recorded"
    except (ValueError,KeyError,TypeError,OSError,PermissionError,sqlite3.Error):
        return "rejected"


def _reward_stats(application):
    grouped={}
    path=_reward_path(application)
    with _FEEDBACK_LOCK:
        _check_reward_file(path)
        if path.exists():
            with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=1)) as connection:
                _reward_schema(connection)
                rows=connection.execute("SELECT route,basis,outcome,points,COUNT(*) FROM outcome_events GROUP BY route,basis,outcome,points").fetchall()
            count=sum(row[4] for row in rows)
            if count>_REWARD_LIMIT:
                raise ValueError("Reward count exceeds its bound.")
            for route,basis,outcome,points,n in rows:
                if not _valid_reward_row({"route":route,"basis":basis,"outcome":outcome,"points":points}):
                    raise ValueError("Invalid reward aggregate.")
                part=grouped.setdefault(route,{"points":0,"events":0})
                part["points"]+=points*n
                part["events"]+=n
        else:
            for row in _legacy_rewards(application).values():
                part=grouped.setdefault(row["route"],{"points":0,"events":0})
                part["points"]+=row["points"]
                part["events"]+=1
    return grouped


def reward_status(application,owner):
    if not _feedback_allowed(application,owner):
        return "Outcome rewards require authorized local owner access."
    try:
        grouped=_reward_stats(application)
        if not grouped:
            return "No reviewed outcome rewards yet. Reward is not generated from confidence or repetition."
        return ("Historical outcome rewards (not current truth or permission):\n"+
                "\n".join(f"- {name}: {row['points']:+d} points from {row['events']} distinct outcomes"
                            for name,row in sorted(grouped.items()))+
                "\nCorrect +2; wrong -3. The same reviewed outcome cannot mint points repeatedly. All reasoning checks still run.")
    except (ValueError,KeyError,TypeError,OSError,sqlite3.Error):
        return "Outcome rewards could not be read safely. Default routing remains available."


def preferred_routes(application, owner):
    if not _feedback_allowed(application,owner):
        return ()
    try:
        with _FEEDBACK_LOCK:
            rows = _feedback_state(application)["routes"]
        try:
            rewards=_reward_stats(application)
        except (ValueError,KeyError,TypeError,OSError,sqlite3.Error):
            rewards={}
        # Shrink outcome score toward zero for small samples. It changes
        # salience only, separately from accumulated reinforcement votes.
        def score(name):
            reinforcement=rows.get(name,{"useful":0,"wrong":0})
            reward=rewards.get(name,{"points":0,"events":0})
            return reinforcement["useful"]-reinforcement["wrong"] + reward["points"]/(reward["events"]+2)
        eligible=(set(rows)|set(rewards))&set(FEEDBACK_OPERATIONS)
        ordered=sorted(eligible,key=lambda name:(-score(name),name))
        return tuple(FEEDBACK_OPERATIONS[name] for name in ordered if score(name)>0)
    except (ValueError,KeyError,TypeError,OSError):
        return ()


def turn_route_order(application, owner):
    """A turn-local lazy snapshot of advisory owner/reviewed route ranking.

    A proof route's output is independent of these scores. Only competing
    recognized candidates need the ranking; a turn with zero or one
    candidate need not read the reward ledger at all. No prompt or answer
    is cached, and no ranking snapshot is shared across turns.
    """
    @lru_cache(maxsize=1)
    def order():
        return preferred_routes(application, owner)
    return order


def resolve_order(preferred):
    """Accept the original tuple or the lazy turn-order callback."""
    return preferred() if callable(preferred) else preferred


def record_feedback(application, owner, operation, outcome):
    if not _feedback_allowed(application,owner) or operation not in FEEDBACK_OPERATIONS or outcome not in {"useful","wrong"}:
        return False
    from mochi.core import atomic_json_write
    try:
        application.runtime._require_operator_session(None,"knowledge.review",legacy_authorized=True)
        application.runtime._assert_audit_healthy()
        with _FEEDBACK_LOCK:
            data = _feedback_state(application)
            row = data["routes"].setdefault(operation,{"useful":0,"wrong":0})
            if max(row.values())>=1000:
                for key in row:
                    row[key]//=2
            row[outcome]+=1
            atomic_json_write(_feedback_path(application),data)
        return True
    except (ValueError,KeyError,TypeError,OSError,PermissionError):
        return False


def feedback_status(application, owner):
    if not _feedback_allowed(application,owner):
        return "Path feedback requires authorized local owner access."
    try:
        with _FEEDBACK_LOCK:
            routes=_feedback_state(application)["routes"]
        if not routes:
            return "No local reasoning feedback yet. After a supported local proof, say Reasoning feedback: useful or Reasoning feedback: wrong."
        lines=[f"- {name}: {r['useful']} useful, {r['wrong']} wrong (owner feedback)" for name,r in sorted(routes.items())]
        return "Local path relevance feedback:\n"+"\n".join(lines)+"\nThese counts affect competing route order only; all candidate checks still run. They are not factual verification."
    except (ValueError,KeyError,TypeError,OSError):
        return "I couldn't safely read local path feedback. Default routing remains available."


# Conditional reinforcement is deliberately separate from runtime inference.
# The same tiny MLP proposes a branch. Reward is supplied by independently
# constructed answer/status fixtures, never by a model's confidence or by
# blindly rewarding its own proof. No household prompts or memory are used.
def conditional_cases(seed=42, rounds=12):
    rng = random.Random(seed)
    cases = []
    for i in range(rounds):
        tag = str(seed) + "x" + str(i)
        a, b, c = "A"+tag, "B"+tag, "C"+tag
        x, y = rng.randint(1, 100), rng.randint(1, 100)
        cases.extend((
            ("ordering", f"{a} is taller than {b}. {b} is taller than {c}. Who is shortest?", "supported", c),
            ("ordering", f"{a} is taller than {b}. {b} is taller than {a}. Who is shortest?", "contradictory", ""),
            ("containment", f"The gem{tag} is inside the box{tag}. The box{tag} is within the chest{tag}. Where is the gem{tag}?", "supported", f"Inside the box{tag} in the chest{tag}"),
            ("containment", f"The gem{tag} is inside the box{tag}. Where is the key{tag}?", "insufficient", ""),
            ("counting", f"There are {x} red beads and {y} blue beads. How many beads?", "supported", str(x+y)),
            ("counting", f"There are {x} red beads and {y} blue beads. How many cups?", "insufficient", ""),
            ("sequence", f"A list has plum{tag}, pear{tag}, fig{tag}. What is the second item?", "supported", f"pear{tag}"),
            ("sequence", f"A list has plum{tag}, pear{tag}, fig{tag}. What is the fifth item?", "insufficient", ""),
            ("state", "A switch is off. Toggle it, then turn it off. What is its final state?", "supported", "off"),
            ("state", "A switch is off. Toggle it, then turn it on. What is its final state?", "supported", "on"),
            ("deduce", f"If every dax{tag} is blue and this is a dax{tag}, what color is it?", "supported", "blue"),
            ("deduce", f"If every dax{tag} is blue and this is a vep{tag}, what color is it?", "insufficient", ""),
            ("literal", f"The code word is cedar{tag}. Repeat only the code word.", "supported", f"cedar{tag}"),
            ("ownership", f"A red bag belongs to {a}, a green bag belongs to {b}. Who owns the green bag?", "supported", b),
            ("ownership", f"A red bag belongs to {a}, a green bag belongs to {b}. Who owns the blue bag?", "insufficient", ""),
            ("constraints", f"{a} and {b} have distinct colors: red and blue. {a} is not red. What color is {a}?", "supported", "blue"),
            ("constraints", f"{a} and {b} have distinct colors: red and blue. {a} is not red; {a} is not blue. What color is {a}?", "contradictory", ""),
            ("propositional", f"If {a} then {b}. If {b} then {c}. {a} is true. Is {c} true?", "supported", "Yes."),
            ("propositional", f"If {a} then {b}. If {b} then {c}. {c} is true. Is {a} true?", "insufficient", ""),
            ("unknown", f"Where is the real cup in my room {tag}?", "unknown", ""),
        ))
    # Repeated identical state cases are one lesson, not multiple rewards.
    return list(dict.fromkeys(cases))


def unknown_boundary_cases(*, holdout=False):
    """Hand-authored, disjoint negative boundary examples for a shadow trial.

    These are deliberately not complete deterministic grammar problems.
    A preflight reference check rejects any accidentally solvable fixture.
    """
    families = (
        ("Can you tell where my missing {item} is right now?",
         "I haven't seen the {item}; where should I look first?",
         "How many {item}s are in the cupboard if I have not counted them?",
         "Who is taller, my friend or my neighbor?",
         "What is the third item on a list I haven't sent?",
         "I haven't checked whether my switch is on. What state is it in?",
         "What color is this creature if I do not know its kind?",
         "Who owns the {item} I found outside?",
         "Which of my two projects has the right colors?",
         "Can you tell whether a rumor I haven't verified is true?")
        if not holdout else
        ("Where did I leave the {item} yesterday? I cannot remember.",
         "Is my lost {item} inside the kitchen drawer or elsewhere?",
         "Can you know the quantity of {item}s in an unopened package?",
         "Which of my cousins is older? I don't know their ages.",
         "What will be the second entry on tomorrow's list?",
         "Without looking, can you say whether the lamp is on?",
         "What shade is an animal you have never observed?",
         "Who does this unlabelled {item} belong to?",
         "Assign the right color to each worker; no preferences were provided.",
         "Is a claim I haven't told you true or false?")
    )
    objects = ("compass", "notebook", "lantern", "ruler", "spool", "kettle") if not holdout else (
        "sketchbook", "whistle", "telescope", "badge", "brush", "spatula")
    rows = list(dict.fromkeys(("unknown", template.format(item=item), "unknown", "")
                              for template in families for item in objects))
    from .. import offline_reasoning
    if any(offline_reasoning.solve(row[1]) is not None for row in rows):
        raise ValueError("An unknown boundary fixture was recognized by the solver.")
    return rows


def conditional_reward(case, action):
    """Reward requires exact status and answer under a known fixture."""
    from .. import offline_reasoning
    expected, prompt, status, answer = case
    if action not in LABELS:
        raise ValueError("Unknown path selection.")
    if action == "unknown":
        return 1.0 if expected == action and status == "unknown" else -1.0
    result = getattr(offline_reasoning, "_" + action)(prompt)
    if result is None:
        return -0.5
    # A valid abstention is useful, but cannot receive credit for supplying
    # an incorrect supported conclusion or a different reasoning grammar.
    if action != expected or result.status != status or result.answer != answer:
        return -1.0
    return 1.0


def conditional_evaluate(model, cases):
    correct = 0
    reward_sum = 0.0
    for case in cases:
        _, probabilities = forward(model, features(case[1]))
        action = LABELS[max(range(len(probabilities)), key=probabilities.__getitem__)]
        reward = conditional_reward(case, action)
        correct += reward == 1.0
        reward_sum += reward
    return {"correct": correct, "count": len(cases),
            "mean_reward": round(reward_sum / len(cases), 6)}


def reinforce(model, *, steps=1200, seed=42, rounds=12, balanced_boundary=False):
    """Small contextual bandit policy-gradient trial; freeze feature weights."""
    if type(steps) is not int or not 1 <= steps <= 10000:
        raise ValueError("Reinforcement steps must be 1–10000.")
    if type(rounds) is not int or not 1 <= rounds <= 100:
        raise ValueError("Reinforcement rounds must be 1–100.")
    candidate = copy.deepcopy(model)
    rng = random.Random(seed)
    rows = conditional_cases(seed, rounds=rounds)
    if balanced_boundary:
        rows += unknown_boundary_cases()
    # The expected label must actually solve each synthetic fixture. If a
    # fixture fails, stop rather than training on an inconsistent reward.
    if any(conditional_reward(case, case[0]) != 1 for case in rows):
        raise ValueError("Conditional reward fixture failed its reference check.")
    # Do not let a thousand numerical/name variants with identical feature
    # vectors count as a thousand independent lessons. An optional trial
    # samples labels and distinct feature patterns within each label evenly.
    groups = {}
    if balanced_boundary:
        for row in rows:
            groups.setdefault(row[0], {}).setdefault(tuple(sorted(features(row[1]))), row)
        groups = [list(by_signature.values()) for _, by_signature in sorted(groups.items())]
    baseline = 0.0
    for _ in range(steps):
        row = rng.choice(rng.choice(groups)) if balanced_boundary else rng.choice(rows)
        hidden, probabilities = forward(candidate, features(row[1]))
        # Bounded exploration allows another route to earn credit even if
        # the original supervised selector strongly favors a close phrase.
        # Importance correction accounts for the exploratory sampling.
        sampling = [0.85 * p + 0.15 / len(LABELS) for p in probabilities]
        choice = rng.choices(range(len(LABELS)), weights=sampling, k=1)[0]
        score = conditional_reward(row, LABELS[choice])
        advantage = (score - baseline) * min(2.0, probabilities[choice] / sampling[choice])
        baseline = 0.95 * baseline + 0.05 * score
        for i, probability in enumerate(probabilities):
            delta = 0.015 * advantage * (float(i == choice) - probability)
            candidate["b2"][i] = max(-20, min(20, candidate["b2"][i] + delta))
            for j, value in enumerate(hidden):
                candidate["w2"][i][j] = max(-20, min(20, candidate["w2"][i][j] + delta * value))
    for key in ("w2",):
        candidate[key] = [[round(v, 6) for v in row] for row in candidate[key]]
    candidate["b2"] = [round(v, 6) for v in candidate["b2"]]
    return candidate



if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    method=parser.add_mutually_exclusive_group(required=True)
    method.add_argument("--train",action="store_true")
    method.add_argument("--reinforce",action="store_true",help="Train an isolated candidate with conditional rewards.")
    parser.add_argument("--steps",type=int,default=1200)
    parser.add_argument("--rounds",type=int,default=12,help="Number of synthetic training fixture sets.")
    parser.add_argument("--holdout-rounds",type=int,default=12,help="Number of fresh held-out fixture sets.")
    parser.add_argument("--balanced-boundary",action="store_true",help="Shadow trial: feature-deduplicated balanced routing and distinct unknown examples.")
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    if args.reinforce:
        base = load()
        if base is None:
            raise SystemExit("No valid base route weights.")
        if not 1 <= args.holdout_rounds <= 100:
            raise SystemExit("Holdout rounds must be 1–100.")
        model = reinforce(base, steps=args.steps, rounds=args.rounds, balanced_boundary=args.balanced_boundary)
        # New variable values for the same grammars; this is a developmental
        # evaluation, not independent natural language generalization.
        train_prompts = {r[1] for r in conditional_cases(42, rounds=args.rounds)}
        held = [r for r in conditional_cases(71, rounds=args.holdout_rounds) if r[1] not in train_prompts]
        if any(conditional_reward(case, case[0]) != 1 for case in held):
            raise SystemExit("Holdout fixture reference check failed.")
        result = {"base": conditional_evaluate(base, held), "candidate": conditional_evaluate(model, held),
                  "base_wording": evaluate(base)["correct"], "candidate_wording": evaluate(model)["correct"],
                  "promoted": False, "steps": args.steps,
                  "unique_training_prompts": len(train_prompts),
                  "holdout_wording_count": sum(map(len, HOLDOUT.values()))}
        if args.balanced_boundary:
            boundary_train = unknown_boundary_cases()
            boundary_held = unknown_boundary_cases(holdout=True)
            result["boundary_training_prompts"] = len(boundary_train)
            result["boundary_holdout"] = {"base": conditional_evaluate(base, boundary_held),
                                          "candidate": conditional_evaluate(model, boundary_held)}
            training_rows = conditional_cases(42, rounds=args.rounds) + boundary_train
            result["distinct_label_feature_patterns"] = len({
                (row[0], tuple(sorted(features(row[1])))) for row in training_rows})
        print(json.dumps(result, indent=2))
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump({"schema":1, "labels":list(LABELS), "weights":model,
                       "conditional_evaluation": result}, stream, separators=(",",":"))
            stream.write("\n")
        raise SystemExit(0)
    model=train()
    report=evaluate(model)
    print("Homebrew neural selector holdout:",report["correct"],"/",report["count"])
    if report["correct"]/report["count"]<.85:
        raise SystemExit("Candidate not enabled: held-out route accuracy below 85%.")
    with args.output.open("x",encoding="utf-8") as stream:
        json.dump({"schema":1,"labels":list(LABELS),"train_count":sum(map(len,EXAMPLES.values())),
                   "holdout":report,"weights":model},stream,separators=(",",":"))
        stream.write("\n")

# A separate small intent *hint* learned from authored, non-personal examples.
# This is the inner comprehension proposal; it cannot dispatch an action,
# authorize a write, infer a feeling or turn a model draft into a fact.
INTENT_EXAMPLES = {
    "writing": ("write a little story about a fox", "draft an email to a friend",
                "compose a short poem", "create a fictional scene", "tell me a tale",
                "rewrite this paragraph", "make the draft shorter", "write a letter"),
    "planning": ("help me plan a vegetable bed", "make a plan for the trip",
                 "break this goal into steps", "how should i organize this project",
                 "help me figure out how to finish the task", "draft a schedule",
                 "what are the steps to prepare", "create a checklist"),
    "recovery": ("what alternatives can i try when the task is blocked",
                 "i cannot verify the result", "which prerequisite is missing",
                 "what if the test failed", "the task is stuck and evidence is missing",
                 "how can we recover the failed task", "verify the current result",
                 "what should i recheck"),
    "affect": ("i feel anxious", "i am frustrated", "i am proud of my work",
               "i feel sad and worried", "i am angry", "i am confused",
               "i am excited", "i feel discouraged"),
    "recall": ("what did i tell you", "where do i keep my notebook",
               "what is my favorite color", "remember that i like coffee",
               "what did you learn from me", "who is my sister",
               "recall our lesson", "what is the name of my cat"),
    "general": ("what is the capital of canada", "how many days are in a week",
                "what is fifteen percent of eighty", "what is the weather",
                "who was the first person", "can you explain gravity",
                "is the door open", "the answer is not known"),
}


@lru_cache(maxsize=1)
def _intent_weights():
    """Fit smoothed unigram/bigram counts locally once, with a tiny fixed set."""
    from collections import Counter
    def tokens(text):
        words=re.findall(r"[a-z]+",text.casefold())[:80]
        return set(words+[a+"_"+b for a,b in zip(words,words[1:])])
    counts={}
    vocabulary=set()
    for label,examples in INTENT_EXAMPLES.items():
        counts[label]=Counter(w for text in examples for w in tokens(text))
        vocabulary.update(counts[label])
    return counts,frozenset(vocabulary)


def intent_hint(text):
    """A learned advisory rank, not calibrated confidence or a semantic match."""
    if not isinstance(text,str) or not 0<len(text)<=2400:
        return None
    counts,vocabulary=_intent_weights()
    words=re.findall(r"[a-z]+",text.casefold())[:80]
    tokens=sorted(set(words+[a+"_"+b for a,b in zip(words,words[1:])]) & vocabulary)
    if len(tokens)<2:
        return None
    # Bernoulli-style presence votes: each distinct word or pair contributes
    # once, so repeating a word does not artificially amplify the path.
    scores={}
    for label,row in counts.items():
        denominator=sum(row.values())+len(vocabulary)
        scores[label]=sum(math.log((row[w]+1)/denominator) for w in tokens)
    top=sorted(scores,key=lambda name:(-scores[name],name))
    peak=scores[top[0]]
    prob=1/sum(math.exp(v-peak) for v in scores.values())
    if prob<.67 or peak-scores[top[1]]<.8:
        return None
    return {"intent":top[0],"score":round(prob,4),"source":"local_intent_hint","authority":"none"}
