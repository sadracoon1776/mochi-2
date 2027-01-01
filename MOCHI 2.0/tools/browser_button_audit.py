"""Instrument existing synthetic Chromium tests, without clicking extra controls.

Inventory only controls actually seen in the test pages; count real browser click
events independently from the test assertions. Unclicked controls are gaps to
review, not proof of broken functionality. Never run against owner data.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import runpy
import sys

ROOT=Path(__file__).resolve().parents[1]
PREFIX="MOCHI_TEST_CONTROL_AUDIT:"
SCRIPT=r"""
(() => {
  const prefix="MOCHI_TEST_CONTROL_AUDIT:";
  const selector='button,[role="button"],[role="tab"],input[type="button"],input[type="submit"]';
  const seen=new Set(),firstLabel=new WeakMap();
  const clean=value=>(value||'').trim().replace(/\s+/g,' ').slice(0,160);
  const canonicalLabel=el=>clean(el?.getAttribute('data-mochi-hud-aria-label')||el?.dataset.mochiHudText||
       el?.getAttribute('aria-label')||el?.innerText||el?.textContent||el?.value||el?.title);
  const knownTools=new Set(['Help','Notes','Review','Skills','Handoff','Objectives','Rehabilitation Lab',
       'Workspace','Brain','Dictionary','Academy','Convert','Memory Compiler','Translation','Readiness',
       'Voice settings','Clear','Mini desktop','Translation preview']);
  function regionOf(el){
    if(el.closest('.mochi-control-rail .quick,.mochi-mobile-tools .quick'))return 'primary-nav';
    const board=el.closest('#mochi-mini-desktop');
    if(board){
      const title=canonicalLabel(board.querySelector('header h2'));
      return 'mini-desktop:'+(knownTools.has(title)?title:'other');
    }
    const settings=el.closest('#settingsPanel');
    if(settings){
      if(el.getAttribute('role')==='tab')return 'settings:tabs';
      const tab=canonicalLabel(settings.querySelector('[role="tab"][aria-selected="true"]'));
      return 'settings:'+(['Appearance','Weather','Connectors','Personality'].includes(tab)?tab:'tabs');
    }
    return el.closest('[id]')?.id||'document';
  }
  function visible(el){
    return !!el.getClientRects().length&&getComputedStyle(el).visibility!=='hidden'&&!el.closest('[hidden],[aria-hidden="true"]');
  }
  function describe(el){
    const role=el.getAttribute('role')||'button';
    const label=clean(el.getAttribute('aria-label')||el.innerText||el.textContent||el.value||el.title);
    // Retain the first canonical label for this actual DOM control, while
    // recording later labels such as Copy -> Copied as observed states.
    const canonical=firstLabel.get(el)||canonicalLabel(el);
    firstLabel.set(el,canonical);
    const region=regionOf(el);
    const key=el.id?'#'+el.id:role+'|'+region+'|'+canonical;
    return {key,role,label,visible:visible(el),enabled:!el.disabled&&el.getAttribute('aria-disabled')!=='true'};
  }
  function emit(type,value){console.debug(prefix+JSON.stringify({type,...value}));}
  function snapshot(){
    for(const el of document.querySelectorAll(selector)){
      if(!visible(el))continue;
      const row=describe(el), k=JSON.stringify(row);
      if(!seen.has(k)){seen.add(k);emit('seen',row);}
    }
  }
  let pending=false;
  function schedule(){
    if(pending)return;
    pending=true;
    setTimeout(()=>{pending=false;snapshot();},40);
  }
  document.addEventListener('click',ev=>{
    const el=ev.target instanceof Element?ev.target.closest(selector):null;
    if(el){const row=describe(el);emit(ev.isTrusted?'click':'scripted_click',row);}
    schedule();
  },true);
  const start=()=>{
    snapshot();
    new MutationObserver(schedule).observe(document.documentElement,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden','class','disabled','aria-disabled','aria-expanded','aria-pressed','aria-label','style']});
  };
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});
  else start();
})();
"""

def run_script(script:Path,output:Path):
    from playwright.sync_api import Browser
    original=Browser.new_page
    records={}
    def wrapped(browser,*args,**kwargs):
        page=original(browser,*args,**kwargs)
        def observe(message):
            text=message.text
            if not text.startswith(PREFIX):return
            try:
                row=json.loads(text[len(PREFIX):])
                if row["type"] not in {"seen","click","scripted_click"}:return
                key=row["key"]
                current=records.setdefault(key,{"role":row["role"],"labels":set(),"enabled_seen":False,"clicks":0,"scripted_clicks":0,"hidden_scripted_clicks":0})
                current["labels"].add(row["label"])
                current["enabled_seen"]|=row["enabled"] and row.get("visible",False)
                if row["type"]=="click" and row.get("visible"):current["clicks"]+=1
                elif row["type"]=="scripted_click":
                    current["scripted_clicks"]+=1
                    if not row.get("visible"):current["hidden_scripted_clicks"]+=1
            except (TypeError,ValueError,KeyError):pass
        page.on("console",observe)
        page.add_init_script(SCRIPT)
        return page
    Browser.new_page=wrapped
    old_argv=sys.argv
    old_path=sys.path[:]
    sys.argv=[str(script)]
    # A direct `python tests/browser_*.py` invocation puts that script's
    # directory on sys.path. Preserve sibling imports in instrumented runs.
    sys.path.insert(0,str(script.parent))
    passed=False
    try:
        runpy.run_path(str(script),run_name="__main__")
        passed=True
    finally:
        sys.argv=old_argv
        sys.path[:]=old_path
        Browser.new_page=original
        rows=[{"key":k,**v,"labels":sorted(v["labels"])} for k,v in sorted(records.items())]
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps({"schema":2,"script":script.name,"passed":passed,"controls":rows},indent=2),encoding="utf-8")

def summarize(directory:Path):
    directory.mkdir(parents=True,exist_ok=True)
    reports=[json.loads(p.read_text(encoding="utf-8")) for p in sorted(directory.glob("browser_*.json"))]
    if any(report.get("schema")!=2 for report in reports):
        raise ValueError("Use a fresh v2 audit directory; older control keys are not comparable.")
    merged={}
    for report in reports:
        for row in report["controls"]:
            current=merged.setdefault(row["key"],{"role":row["role"],"labels":set(),"enabled_seen":False,"passed_clicks":0,"all_clicks":0,"passed_scripted_clicks":0,"passed_hidden_scripted_clicks":0})
            current["labels"].update(row["labels"])
            current["enabled_seen"]|=row["enabled_seen"]
            current["all_clicks"]+=row["clicks"]
            if report["passed"]:
                current["passed_clicks"]+=row["clicks"]
                current["passed_scripted_clicks"]+=row.get("scripted_clicks",0)
                current["passed_hidden_scripted_clicks"]+=row.get("hidden_scripted_clicks",0)
    rows=[{"key":k,**v,"labels":sorted(v["labels"])} for k,v in sorted(merged.items())]
    enabled=[r for r in rows if r["enabled_seen"]]
    gaps=[r for r in enabled if not r["passed_clicks"]]
    summary={"schema":2,"scripts_passed":sum(r["passed"] for r in reports),"scripts_observed":len(reports),
             "distinct_observed_control_keys":len(rows),"enabled_control_keys":len(enabled),
             "enabled_keys_clicked_in_passing_tests":len(enabled)-len(gaps),
             "trusted_click_events_in_passing_tests":sum(r["passed_clicks"] for r in rows),
             "scripted_click_events_in_passing_tests":sum(r["passed_scripted_clicks"] for r in rows),
             "hidden_scripted_click_events_in_passing_tests":sum(r["passed_hidden_scripted_clicks"] for r in rows),
             "enabled_not_clicked":gaps,"controls":rows,
             "scope":"Observed synthetic pages only. Click coverage is not per-control backend verification; hidden and unseen states remain unmeasured."}
    (directory/"summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in summary.items() if k not in {"controls","enabled_not_clicked"}},indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--script",help="Existing browser_*.py synthetic test filename")
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    if args.script:
        name=args.script
        if Path(name).name!=name or not name.startswith("browser_") or not name.endswith(".py"):
            p.error("Use an existing synthetic browser test filename.")
        script=ROOT/"tests"/name
        if not script.is_file():p.error("Unknown browser test.")
        run_script(script,args.output/(script.stem+".json"))
    else:summarize(args.output)

if __name__=="__main__":main()
