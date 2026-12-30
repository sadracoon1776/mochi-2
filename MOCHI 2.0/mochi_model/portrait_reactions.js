// Visual-only reactions; all times are monotonic renderer seconds.
// The painted expression, head/body motion and ear action share one contact clock.
const TOUCH_FEEL = Object.freeze({
  poke: ['surprised', 1.9], annoyed: ['pouty', 1.5], ear: ['surprised', 1.65],
  blush: ['shy', 2.8], flick: ['surprised', .95], pat: ['comfortable', 4.6],
  chomp: ['angry', 1.1], hmph: ['pouty', 4.25], scold: ['angry', 1.4]
});
function clearContact(){
  reaction=null;
  foldUntil.fill(0);twitchAt.fill(-9);
  delete wrap.dataset.mochiTouch;
  delete wrap.dataset.mochiTouchSide;
  delete wrap.dataset.mochiTouchPhase;
}
function react(zone){
  let type=ZONES[zone];if(!type||!on)return false;
  const side=zone.endsWith('right')?1:0;
  // Repeated taps on the already-squinting eye do not restart the animation.
  // A tap on the other eye switches sides immediately; never paint the wrong eye.
  if(type==='poke'&&reaction&&reaction.type==='poke'&&reaction.side===side)return true;
  const r=REACT[type], [emotion,duration]=TOUCH_FEEL[type];
  clearContact();clearMotion();showPose(r.pose);idle=null;
  reaction={type,side,zone,pose:r.pose,start:null,duration};
  wrap.dataset.mochiTouch=zone;wrap.dataset.mochiTouchSide=String(side);
  wrap.dataset.mochiTouchPhase='approach';
  activeEmotion=emotion;
  return true;
}
function updateContact(){
  if(!reaction)return;
  if(logicalPose!==reaction.pose){clearContact();return;}
  if(reaction.start===null){
    // Wait until the cel track reaches its destination before starting the gesture.
    if(actualCel()!==reaction.pose||!['hold','rest'].includes(celPhase))return;
    reaction.start=now;wrap.dataset.mochiTouchPhase='gesture';
    if(!reducedMotion.matches){
      if(reaction.type==='ear'){
        twitchAt[reaction.side]=now;
        // Only the original resting drawing has a measured crease for the fold shader.
        if(document.getElementById('mochiOutfit')?.value!=='cozy'&&document.getElementById('mochiOutfit')?.value!=='elegant')
          foldUntil[reaction.side]=now+.55;
      }else if(reaction.type==='pat'||reaction.type==='blush'){
        twitchAt[reaction.side]=now;
      }
    }
    if(!reducedMotion.matches)playEffects({mark:REACT[reaction.type].mark,shake:'',duration:Math.min(1500,reaction.duration*1000)});
  }
  if(now-reaction.start>=reaction.duration){
    clearContact();activeEmotion='neutral';showPose('resting');
  }
}
function contactExpression(){
  if(!reaction||reaction.start===null)return '';
  if(reaction.type==='poke'&&(reducedMotion.matches||now-reaction.start>=.24))return 'pokeWater';
  return reaction.type;
}
function contactMove(){
  if(reducedMotion.matches||!reaction||reaction.start===null)return [0,0,0,0,0];
  const k=now-reaction.start;
  if(reaction.type==='ear'){
    // A brief lean away from the touched ear, followed by a damped correction.
    const dir=reaction.side?-1:1, a=env(k,.13,.2,.9);
    return [dir*(3+Math.sin(k*15)*1.4)*a,-a,dir*.035*a,dir*a,0];
  }
  return BODY[REACT[reaction.type].body](k);
}
