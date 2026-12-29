// Hand-coded portrait cel tracks, all anchored at the original resting frame.
// The server supplies the locally bundled artwork before the canonical renderer starts.
const POSE_HOLD=5000, CEL_MS=155;
const CEL_STACKS=Object.freeze({
 resting: ['resting_blink','resting_tilt'],
 joyful_bounce:['joyful_bounce_01','joyful_bounce_02'],
 curious_thought:['curious_thought_01','curious_thought_02'],
 bashful:['bashful_01','bashful_02'],
 playful_point:['playful_point_01','playful_point_02'],
 serene:['serene_01','serene_02'],
 thinking:['thinking_01','thinking_02','thinking_03'],
 dreamy:['dreamy_01','dreamy_02','dreamy_03']
});
const CEL_OWNER=Object.fromEntries(Object.entries(CEL_STACKS).flatMap(([pose,cels])=>cels.map(cel=>[cel,pose])));
const reducedMotion=window.matchMedia('(prefers-reduced-motion: reduce)');
let poseTimer=0, restTimer=0, logicalPose='resting', celPhase='rest';
const actualCel=()=>poses.find(p=>p.classList.contains('active'))?.dataset.pose||'resting';
function displayCel(name,phase){
 const target=poseByName[name]; if(!target)return false;
 poses.forEach(p=>p.classList.toggle('active',p===target));
 celPhase=phase; wrap.dataset.mochiCel=name; wrap.dataset.mochiPose=logicalPose;
 wrap.dataset.mochiPhase=phase;
 return true;
}
function stopCelTimers(){clearTimeout(poseTimer);clearTimeout(restTimer);}
function track(pose){return pose==='resting'?['resting']:['resting',...CEL_STACKS[pose],pose];}
function showPose(name){
 if(!BASE_POSES.includes(name))return false;
 stopCelTimers();
 const current=actualCel(), previous=CEL_OWNER[current]||current;
 logicalPose=name;
 function settle(){
  displayCel(name,name==='resting'?'rest':'hold');
  if(name!=='resting')restTimer=setTimeout(()=>{activeEmotion='neutral';showPose('resting');},POSE_HOLD);
 }
 if(reducedMotion.matches||current===name){settle();return true;}
 const prior=track(previous), idx=prior.indexOf(current);
 const route=name===previous&&idx>=0?prior.slice(idx+1):
  [...(idx>0?prior.slice(0,idx).reverse():current==='resting'?[]:['resting']),
   ...track(name).slice(1)];
 // Going home finishes at the exact old canonical bitmap, never an approximate redraw.
 if(!route.length||route[route.length-1]!==name)route.push(name);
 let i=0;
 function step(){
  if(i>=route.length){settle();return;}
  const next=route[i++];
  if(i===route.length){settle();return;}
  displayCel(next,name==='resting'||next==='resting'||CEL_OWNER[next]!==name?'return':'enter');
  poseTimer=setTimeout(step,CEL_MS);
 }
 // Hold the currently visible cel until the first in-between appears.
 poseTimer=setTimeout(step,CEL_MS);
 return true;
}
function playRestingIdle(){
 if(reducedMotion.matches||logicalPose!=='resting'||actualCel()!=='resting')return false;
 stopCelTimers();displayCel('resting_tilt','idle');
 poseTimer=setTimeout(()=>{displayCel('resting_blink','idle');poseTimer=setTimeout(()=>displayCel('resting','rest'),140);},420);
 return true;
}
reducedMotion.addEventListener('change',()=>{if(reducedMotion.matches)showPose(logicalPose);});
