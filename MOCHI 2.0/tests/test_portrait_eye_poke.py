"""Eye-poke paint and the existing reversible portrait tracks."""
from io import BytesIO
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from mochi_model import interface, portrait, wardrobe


def served(outfit):
    class Response:
        path = "/?outfit=" + outfit
        wfile = BytesIO()
        def send_response(self, status):
            assert status == 200
        def send_header(self, key, value):
            pass
        def end_headers(self):
            pass
    response = Response()
    interface.InterfaceHandler._send_page(response)
    return response.wfile.getvalue().decode()


@unittest.skipUnless(shutil.which("node"), "Node not installed")
class EyePokeTests(unittest.TestCase):
    def node(self, code):
        subprocess.run(["node", "-e", code], check=True, capture_output=True, timeout=10)

    def test_eye_paint_only_touches_one_eye_and_water_is_small(self):
        paint = (Path(portrait.PACKAGE) / "portrait_poke.js").read_text()
        self.node("""
const assert=require('node:assert/strict');
let calls=[],lines=[],marks=[],position;
const g={}, eyes=[[100,130,12,10],[155,130,16,11]];
const swapEye=(g,e,s,kind)=>calls.push([s,kind]);
const at=(x,y,fn)=>{position=[x,y];fn()};
const path=(pts,color,width)=>lines.push({pts,color,width});
const oval=(x,y,rx,ry,color)=>marks.push({x,y,rx,ry,color});
function paint(face,side){
""" + paint + """
}
for (const side of [0,1]) {
 calls=[];lines=[];marks=[];paint('poke',side);
 assert.deepEqual(calls,[[side,'shut']]);assert.equal(lines.length,0);assert.equal(marks.length,0);
 calls=[];lines=[];marks=[];paint('pokeWater',side);
 assert.deepEqual(calls,[[side,'shut']]);assert.deepEqual(position,eyes[side].slice(0,2));
 assert.equal(lines.length,1);assert(lines[0].width<1);assert(marks.every(m=>m.rx<2&&m.ry<2));
 assert.equal(Math.sign(marks[0].x),side?1:-1);
}
""")

    def test_eye_contact_clock_switches_sides_and_returns(self):
        js = (Path(portrait.PACKAGE) / "portrait_reactions.js").read_text()
        self.node("""
const assert=require('node:assert/strict');
let reaction=null, now=10, on=true, idle=null, logicalPose='resting', cel='resting', celPhase='rest';
let activeEmotion='neutral',foldUntil=[0,0],twitchAt=[-9,-9];
const reducedMotion={matches:false},wrap={dataset:{}},document={getElementById:()=>({value:'original'})};
const actualCel=()=>cel,clearMotion=()=>{},showPose=p=>logicalPose=p,playEffects=()=>{};
const ZONES={'eye-left':'poke','eye-right':'poke'};
const REACT={poke:{pose:'resting',mark:'!?',body:'flinch'}};
const BODY={flinch:k=>[k,0,0,0,0]}; const env=()=>1;
""" + js + """
assert(react('eye-left'));updateContact();assert.equal(reaction.side,0);assert.equal(contactExpression(),'poke');
now=10.25;assert.equal(contactExpression(),'pokeWater');
assert(react('eye-left'));assert.equal(reaction.start,10);
assert(react('eye-right'));updateContact();assert.equal(reaction.side,1);assert.equal(contactExpression(),'poke');
now=10.6;assert.equal(contactExpression(),'pokeWater');
now=12.2;updateContact();assert.equal(reaction,null);assert.equal(logicalPose,'resting');
reducedMotion.matches=true;assert(react('eye-right'));updateContact();
assert.equal(contactExpression(),'pokeWater');assert.deepEqual(contactMove(),[0,0,0,0,0]);
now=14.2;updateContact();assert.equal(reaction,null);assert.equal(logicalPose,'resting');
""")

    def test_every_body_contact_completes_its_motion_before_return(self):
        page = served("original")
        recipes = page[page.index("const REACT={"):page.index(" const frames={},faces={}")]
        clock = (Path(portrait.PACKAGE) / "portrait_reactions.js").read_text()
        self.node("""
const assert=require('node:assert/strict');
let reaction=null, now=10, on=true, idle=null, logicalPose='resting', cel='resting', celPhase='rest';
let activeEmotion='neutral',foldUntil=[0,0],twitchAt=[-9,-9];
const reducedMotion={matches:false},wrap={dataset:{}},document={getElementById:()=>({value:'original'})};
const actualCel=()=>cel,clearMotion=()=>{},showPose=p=>{logicalPose=cel=p;celPhase=p==='resting'?'rest':'hold'},playEffects=()=>{};
""" + recipes + clock + """
for(const zone of Object.keys(ZONES)){
 assert(react(zone));updateContact();assert.equal(reaction.zone,zone);
 const duration=reaction.duration;
 now+=duration-.001;
 assert(contactMove().every(v=>Math.abs(v)<.02),zone+' did not ease to zero');
 now+=.002;updateContact();assert.equal(logicalPose,'resting');assert.equal(reaction,null);
}
""")

    def test_wardrobe_switching_keeps_same_origin_and_selection_on_reload(self):
        for outfit in wardrobe.OUTFITS:
            self.assertEqual(wardrobe.outfit_from_path("/?keep=1&outfit=" + outfit), outfit)
        js = (Path(portrait.PACKAGE) / "wardrobe.js").read_text()
        self.node("""
const assert=require('node:assert/strict');
let change;
const select={value:'original',addEventListener:(event,handler)=>change=handler};
const document={getElementById:()=>select};
const location={href:'http://127.0.0.1:9000/?keep=1',assign(url){this.href=url}};
""" + js + """
for(const outfit of ['cozy','elegant','original']){
 select.value=outfit;change();
 const parsed=new URL(location.href);
 assert.equal(parsed.origin,'http://127.0.0.1:9000');
 assert.equal(parsed.searchParams.get('keep'),'1');
 assert.equal(parsed.searchParams.get('outfit')||'original',outfit);
}
""")

    def test_all_outfit_tracks_and_emotion_profiles_are_reversible(self):
        for outfit in wardrobe.OUTFITS:
            with self.subTest(outfit=outfit):
                page = served(outfit)
                self.assertIn(f'value="{outfit}" selected', page)
                self.assertIn("face(contactExpression(),reaction.side)", page)
                self.assertIn("?contactExpression():(idle", page)
                self.assertNotIn("glow(x,y+1,rx+6,ry+6", page)
                tracks = page[page.index("const POSE_HOLD=5000, CEL_MS=155;"):page.index("function playProfileMotion")]
                profiles = re.search(r'const EMOTION_PROFILES=Object.freeze\(\{.*?\}\);',page,re.S).group()
                self.node("""
const assert=require('node:assert/strict');
const names=['resting','joyful_bounce','curious_thought','bashful','playful_point','serene','thinking','dreamy'];
const BASE_POSES=names, poseByName={}, poses=[], wrap={dataset:{}};
let activeEmotion='neutral', seq=0, time=0, timers=new Map(), history=[];
const window={matchMedia:()=>({matches:false,addEventListener(){}})};
function setTimeout(f,ms){let id=++seq;timers.set(id,{f,t:time+ms});return id}
function clearTimeout(id){timers.delete(id)}
function run(limit){for(let i=0;i<200;i++){
  const next=[...timers].sort((a,b)=>a[1].t-b[1].t)[0];
  if(!next||next[1].t>limit){time=limit;return}
  timers.delete(next[0]);time=next[1].t;next[1].f();
 }throw Error('runaway timers')}
""" + profiles + tracks + """
for(const name of [...names,...Object.values(CEL_STACKS).flat()]){
 const node={dataset:{pose:name},active:name==='resting'};
 node.classList={contains:()=>node.active,toggle:(k,on)=>{node.active=on;if(on)history.push(name)}};
 poseByName[name]=node;poses.push(node);
}
for (const e of Object.values(EMOTION_PROFILES)){
 assert(names.includes(e.pose));history=[];
 assert(showPose(e.pose));run(time+1000);assert.equal(actualCel(),e.pose);
 if(e.pose!=='resting'){assert(history.includes(CEL_STACKS[e.pose][0]));run(time+6000);}
 assert.equal(actualCel(),'resting');
}
for(const pose of names.filter(x=>x!=='resting')){
 history=[];showPose(pose);run(time+1000);assert.equal(actualCel(),pose);
 history=[];showPose('resting');run(time+1000);
 assert.deepEqual(history,CEL_STACKS[pose].slice().reverse().concat('resting'));
}
showPose('joyful_bounce');run(time+155);showPose('dreamy');run(time+2000);
assert.equal(actualCel(),'dreamy');showPose('resting');run(time+1000);assert.equal(actualCel(),'resting');
reducedMotion.matches=true;showPose('thinking');assert.equal(actualCel(),'thinking');
showPose('resting');assert.equal(actualCel(),'resting');
""")
