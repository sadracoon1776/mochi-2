"""Opt-in real installed local model readiness deck; no downloads or cloud.

Run with the installed Ollama service already running:
  python tools/italian_translation_acceptance.py --model qwen2.5:0.5b

The JSON output includes review guidance. A returned draft is not a translation
quality pass; a fluent Italian speaker must check each meaning and register.
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from mochi.application import MochiApplication
from mochi_model import brain,translation_display
from run import build_runtime

DECK=(
    ("past-future","I missed the train yesterday, but I will leave earlier tomorrow.",
     "Ieri ho perso il treno, ma domani partirò prima.","Past loss, future plan, yesterday/tomorrow."),
    ("negation","I did not tell Lucia to cancel the appointment.",
     "Non ho detto a Lucia di annullare l'appuntamento.","Preserve scope of negation; don't imply cancellation."),
    ("register","Could you please tell me where the nearest pharmacy is?",
     "Potrebbe dirmi, per favore, dove si trova la farmacia più vicina?","Polite request, closest pharmacy, not a claim."),
    ("correction","Actually, I meant Wednesday, not Thursday.",
     "In realtà, intendevo mercoledì, non giovedì.","Both days and correction order."),
    ("quantities","The recipe needs 250 grams of flour and 125 millilitres of water.",
     "La ricetta richiede 250 grammi di farina e 125 millilitri d'acqua.","Exact quantities and units; don't swap ingredients."),
    ("idiom","Let's take it one step at a time.",
     "Facciamo un passo alla volta.","Natural idiom, no literal awkwardness."),
    ("uncertainty","I don't know where you left your keys, but I can help you think of places to look.",
     "Non so dove hai lasciato le chiavi, ma posso aiutarti a pensare a dei posti in cui cercare.","Do not invent a location; retain limited offer."),
    ("role","Marco lent Anna his book, and she promised to return it on Monday.",
     "Marco ha prestato il suo libro ad Anna, e lei ha promesso di restituirlo lunedì.","Correct actor, recipient, object, and deadline."),
)

class NoChat:
    def generate(self,**kwargs):raise AssertionError("Translation must not enter chat dispatch")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",required=True,help="Exact installed local Ollama model tag")
    args=p.parse_args()
    if not brain.MODEL_NAME.fullmatch(args.model) or brain.cloud_name(args.model):
        p.error("Choose an installed non-cloud model.")
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ,{
        "MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"1","MOCHI_BRAIN":"ollama","MOCHI_OLLAMA_MODEL":args.model}):
        app=MochiApplication(build_runtime(Path(td)))
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoChat()),
                          consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        if brain.model(app,"mochi-local") is None:
            p.exit(2,"Installed local model not available. No download attempted.\n")
        before=app.runtime.memory.records_for_agent("mochi-local")
        rows=[]
        for label,source,reference,criterion in DECK:
            start=time.monotonic()
            result=translation_display.preview_with_local_model(source,"italian",app,"mochi-local",enabled=True)
            rows.append({"case":label,"source":source,"draft":result["translation"],"status":result["status"],
                         "reference_example":reference,"review_for":criterion,"seconds":round(time.monotonic()-start,3)})
        unchanged=app.runtime.memory.records_for_agent("mochi-local")==before
        print(json.dumps({"model":args.model,"drafts_returned":sum(bool(r["draft"]) for r in rows),
                          "cases":rows,"memory_unchanged":unchanged,"fluency_verified":False,
                          "note":"Reference translations are examples, not exact-match requirements. Review each draft manually."},ensure_ascii=False,indent=2))
        return 0 if unchanged and all(r["draft"] for r in rows) else 1

if __name__=="__main__":sys.exit(main())
