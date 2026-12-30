"""Developer-only contrastive parked-report retrieval benchmark.

The first 50 probes are known failure regression cases; the subsequent 30
were separately authored and inspected. These are advisory retrieval
expectations, not a general language fluency or factual truth benchmark.
Do not train on this evaluation sheet or reuse its synthetic data in a live
owner store.
"""
import argparse
import collections
import hashlib
import json
import re
import tempfile
from pathlib import Path
from tools import infinity_chess_benchmark as bench

REPORTS=[
("bus","child school bus collision","An unnamed child was reportedly struck by a school bus"),
("car","child automobile collision","An unnamed child was reportedly struck by an automobile"),
("truck","truck vehicle collision","A truck was reportedly involved in a collision"),
("river","river bank erosion","The river bank was damaged by erosion"),
("money","bank savings rate","The bank savings rate allegedly changed"),
("fish","bass fish habitat","Bass fish habitat may be changing"),
("music","bass guitar tuning","The bass guitar tuning was reportedly altered"),
("bird","crane bird migration","A crane bird migration was reportedly observed"),
("lift","crane construction lift","The construction crane lift was reportedly delayed"),
("wax","document wax seal","The document wax seal was reportedly broken"),
("animal","marine seal habitat","A marine seal habitat was reportedly disturbed"),
("bed","garden bed flooding","The garden bed was reportedly flooded"),
("hospital","hospital bed schedule","The hospital bed schedule reportedly changed"),
("window","window cold draft","A cold draft through the window was reported"),
("letter","written letter draft","The written letter draft was reportedly incomplete"),
]
# Independent contrastive phrases: semantic equivalence and close but distinct.
CONTRAST=[
("bus","What happened to the kid struck by a school bus?"),
("bus","Did that boy get hit by a bus?"),
("bus","Is there an update about the girl struck by the school bus?"),
("car","Was the child hit by a car?"),
("car","Did you hear the kid was struck by an automobile?"),
("truck","What happened with the lorry crash?"),
("truck","Was that truck accident confirmed?"),
("truck","What about the truck collision?"),
("river","Did the riverbank suffer erosion?"),
("river","What's the update on the eroding river bank?"),
("money","Was the savings interest rate at the bank changed?"),
("money","What about the bank deposit rate?"),
("fish","Has the bass fish habitat changed?"),
("fish","Did the habitat of the bass change?"),
("music","What changed in the bass guitar tuning?"),
("music","Did the bass instrument need tuning?"),
("bird","Did that migratory crane bird appear?"),
("bird","Any update on crane bird migration?"),
("lift","Did the construction crane lifting operation happen?"),
("lift","Was the crane lift at the building site postponed?"),
("wax","Was the wax stamp on the document damaged?"),
("wax","What happened to the document seal?"),
("animal","Was the ocean seal habitat harmed?"),
("animal","Did the marine seal's habitat change?"),
("bed","Was the garden planting bed inundated?"),
("bed","What happened to the flooded garden bed?"),
("hospital","Did the hospital bed schedule shift?"),
("hospital","What about the inpatient bed timetable?"),
("window","Is the cold draught from the window fixed?"),
("window","Did the cold wind from the window stop?"),
("letter","Was the written letter draft rewritten?"),
("letter","Will the draft letter be revised?"),
(None,"Actually the bank holiday changed."),
(None,"The guitar pick got lost."),
(None,"What is a crane pose in yoga?"),
(None,"Can you write a fictional poem about an orchid?"),
(None,"The seal on my water bottle is leaking."),
(None,"How do you draft a budget?"),
(None,"The river is pretty this morning."),
(None,"The car battery needs charging."),
(None,"The bus timetable is delayed."),
(None,"The child wrote a story about a dragon."),
(None,"What about a girl's school homework?"),
(None,"The bassist bought a new amplifier."),
(None,"I heard the financial market is volatile."),
(None,"I enjoy a warm bed."),
(None,"Did you remember the window seat?"),
(None,"The document is a shopping list."),
(None,"What is a seal used for in engineering?"),
(None,"Actually the bass drum is louder."),
]

NOVEL=[
("bus","Was the youngster hit by a school bus?"),
("bus","Any news on the student struck by the bus?"),
("bus","Was the youngster involved in a motorcoach collision?"),
("car","An automobile struck a schoolchild. Is that report current?"),
("truck","Has the truck crash been verified?"),
("river","What happened near the riverbank after the banks collapsed?"),
("money","What about interest on a savings balance at the bank?"),
(None,"The bank of fog rolled across the river."),
("music","Was the bass guitar's pitch corrected?"),
("fish","Bass fishing habitat revised?"),
(None,"What's the bass clef in sheet music?"),
("lift","Was the crane's hoist inspected on the construction site?"),
("bird","Where do migrating cranes nest?"),
("wax","Could the seal on the envelope have cracked?"),
("animal","What about the seal habitat on the coast?"),
(None,"A rubber gasket seals the plumbing."),
("bed","Has the flower bed been flooded?"),
("hospital","Did bed occupancy at the clinic shift?"),
("letter","Does the draft of a letter need another edit?"),
("window","The window has a chilly draught, was that resolved?"),
(None,"Draft a report about a cold drink."),
(None,"Is that crane made of paper?"),
(None,"Actually the child wrote a story."),
(None,"A story about a truck."),
(None,"The automobile dealer raised rates."),
(None,"What if the bus was in a film?"),
(None,"How does a bank transfer work?"),
(None,"Did the band use a bass drum tuning key?"),
(None,"The garden has a hospital nearby."),
(None,"Why would the window letter be a draft?"),
]

def run():
    child=bench.CHILD
    bench.CHILD=child.replace("server.DATA_DIR = data","server.DATA_DIR = data\nserver.REPO_ROOT = data")
    rows=[]
    try:
        with tempfile.TemporaryDirectory(prefix="report-contrast-") as directory:
            host=bench.Host(Path(directory))
            try:
                host.start()
                ids={}
                for tag,label,claim in REPORTS:
                    r=host.ask(f"Park report: {label} = {claim}","report-contrast")
                    ids[tag]=re.search(r"Parked report ([a-f0-9]{12})",r["text"])[1]
                path=next((host.path/"deferred_by_owner").glob("reports-*.json"))
                before=hashlib.sha256(path.read_bytes()).hexdigest()
                for group,cases in (("regression",CONTRAST),("expanded",NOVEL)):
                    for expected,prompt in cases:
                        r=host.ask(prompt,"report-contrast")
                        hits=[next((tag for tag,ident in ids.items() if ident==item["id"]),"unknown")
                              for item in r.get("deferred_report_candidates",[])]
                        if expected is None:
                            outcome="correct_withhold" if not hits else "false_candidate"
                        elif hits==[expected]:
                            outcome="exact_candidate"
                        elif expected in hits:
                            outcome="ambiguous_candidates"
                        elif hits:
                            outcome="wrong_candidate"
                        else:
                            outcome="honest_miss"
                        rows.append({"group":group,"prompt":prompt,"expected":expected,
                                     "candidates":hits,"outcome":outcome,"reply":r["text"]})
                unchanged=before==hashlib.sha256(path.read_bytes()).hexdigest()
            finally:
                host.close()
    finally:
        bench.CHILD=child
    return {"cases":len(rows),"archive_unchanged":unchanged,
            "groups":{group:dict(collections.Counter(row["outcome"] for row in rows if row["group"]==group))
                      for group in ("regression","expanded")},"rows":rows}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    report=run()
    with args.output.open("x",encoding="utf-8") as out:
        json.dump(report,out,ensure_ascii=False,indent=2)
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},indent=2))
