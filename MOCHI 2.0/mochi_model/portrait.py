"""Attach locally bundled cel stacks to the canonical HTML, without changing its original artwork."""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE / "portrait_frames"
POSES = ("resting", "joyful_bounce", "curious_thought", "bashful",
         "playful_point", "serene", "thinking", "dreamy")
EXPECTED = {pose: ([pose + "_blink", pose + "_tilt"] if pose == "resting" else
                   [pose + "_01", pose + "_02"] + ([pose + "_03", pose + "_fixed"] if pose in
                   {"thinking", "dreamy"} else [])) for pose in POSES}
FIXED = {"thinking_fixed": "thinking", "dreamy_fixed": "dreamy"}


def _bundle():
    data = {}
    for pose, names in EXPECTED.items():
        values = json.loads((ROOT / (pose + ".json")).read_text(encoding="utf-8"))
        if set(values) != set(names):
            raise ValueError("Incomplete portrait bundle")
        for name in names:
            frame = values[name]
            image = base64.b64decode(frame["data"], validate=True)
            if len(image) > 300_000 or image[:4] != b"RIFF" or image[8:12] != b"WEBP":
                raise ValueError("Invalid portrait asset")
            rig = frame["rig"]
            if not isinstance(rig, dict) or not {"mouth", "neck", "ears"}.issubset(rig):
                raise ValueError("Missing portrait landmarks")
            data[name] = frame
    return data


def wire_avatar_frames(page: bytes) -> bytes:
    """Use an exact set of reviewed hooks; any custom renderer or missing art stays untouched."""
    original = page
    try:
        # Normalize the small script hooks, not the original repository on disk.
        page = page.replace(b"\r\n", b"\n")
        frames = _bundle()
        additions = []
        rigs = {}
        for name, frame in frames.items():
            data = "data:image/webp;base64," + frame["data"]
            if name in FIXED:
                pose = FIXED[name]
                rx = rb'(<img\b[^>]*\bdata-pose="' + pose.encode() + rb'"[^>]*\bsrc=")[^"]+(")'
                page, n = re.subn(rx, lambda m: m[1]+data.encode()+m[2], page)
                if n != 1:
                    return original
                rigs[pose] = frame["rig"]
            else:
                additions.append(f'<img alt="" aria-hidden="true" class="pose" data-cel="true" data-pose="{name}" src="{data}" width="307" height="621"/>')
                rigs[name] = frame["rig"]

        def replace(before, after):
            nonlocal page
            before, after = before.encode(), after.encode()
            if page.count(before) != 1:
                raise ValueError("Renderer changed")
            page = page.replace(before, after, 1)

        replace('</img></div>\n<div aria-hidden="true" class="petals-layer petals-front"',
                ''.join(additions)+'</img></div>\n<div aria-hidden="true" class="petals-layer petals-front"')
        replace('const BASE_POSES=Object.freeze(poses.map(p=>p.dataset.pose));',
                'const BASE_POSES=Object.freeze(poses.filter(p=>!p.dataset.cel).map(p=>p.dataset.pose));')
        start = page.index(b"const POSE_HOLD=5000;let restTimer=0;")
        end = page.index(b"function playProfileMotion", start)
        page = page[:start] + (PACKAGE / "portrait_motion.js").read_bytes() + b"\n" + page[end:]
        # Both repaired poses and each intermediate now have their own landmarks.
        replace(' };\n const canvas=document.createElement(\'canvas\');canvas.className=\'live-canvas\';',
                ' };\n Object.assign(RIG,'+json.dumps(rigs,separators=(',',':'))+');\n const canvas=document.createElement(\'canvas\');canvas.className=\'live-canvas\';')
        fixed = rigs["thinking"]
        replace("o:    {pose:'thinking',     eyes:[[127,154],[189,146]],mouth:[160,193]}",
                "o:    {pose:'thinking',eyes:"+json.dumps([x[:2] for x in fixed['eyes']])+",mouth:"+json.dumps(fixed['mouth'])+"}")
        start = page.index(b"function transitionToEmotion(name,options={}){")
        end = page.index(b"function playBounce", start)
        page = page[:start] + b"""function transitionToEmotion(name,options={}){
 const key=canonicalEmotion(name),profile=EMOTION_PROFILES[key];if(!profile)return false;
 clearMotion();activeEmotion=key;showPose(profile.pose);
 playEffects(profile,options);if(options.movement!==false)playProfileMotion(options.motion||profile.motion,options.duration??profile.duration);
 return true;
}
""" + page[end:]
        replace("seq.forEach((pose,i)=>motionTimers.push(setTimeout(()=>showPose(pose),i*210)));\n motionTimers.push(setTimeout(()=>{const profile=EMOTION_PROFILES[cfg.emotion];playProfileMotion(options.motion||cfg.motion||profile.motion,options.duration??profile.duration);},seq.length*210));",
                "showPose(seq[seq.length-1]);\n const motionProfile=EMOTION_PROFILES[cfg.emotion];playProfileMotion(options.motion||cfg.motion||motionProfile.motion,options.duration??motionProfile.duration);")
        replace("getCurrentPose:()=>poses.find(p=>p.classList.contains('active'))?.dataset.pose||'resting',",
                "getCurrentPose:()=>logicalPose,getCurrentCel:actualCel,getAnimationPhase:()=>celPhase,playRestingIdle,celStacks:CEL_STACKS,")
        replace("if(reaction&&(now>reaction.end||active!==reaction.pose)){if(active===reaction.pose){showPose('resting');activeEmotion='neutral';}reaction=null;}",
                "if(reaction&&(now>reaction.end||logicalPose!==reaction.pose)){if(logicalPose===reaction.pose){showPose('resting');activeEmotion='neutral';}reaction=null;}")
        replace("name=reaction?reaction.pose:poses.find(p=>p.classList.contains('active'))?.dataset.pose||'resting';",
                "name=actualCel();")
        replace("if(reaction)tex=face(reaction.type,reaction.side);",
                "if(reaction&&name===reaction.pose)tex=face(reaction.type,reaction.side);")
        replace("idle={name:pick,start:now,dir:Math.random()<.5?-1:1};",
                "idle={name:pick,start:now,dir:Math.random()<.5?-1:1};if(pick==='tilt')playRestingIdle();")
        # Preserve real speech even on the extra cels; do not paint reaction expressions
        # on transient drawings for which a body touch map has not been authored.
        replace("if(speechFrame.shape)speaking=face(reaction?reaction.type:(idle&&IDLE[idle.name].face||''),reaction?reaction.side:0,speechFrame.shape);",
                "if(speechFrame.shape)speaking=face(reaction&&name===reaction.pose?reaction.type:(idle&&IDLE[idle.name].face||''),reaction?reaction.side:0,speechFrame.shape);")
        replace("requestAnimationFrame(draw);now=ms/1000;", "requestAnimationFrame(draw);if(ms/1000-last<1/30)return;now=ms/1000;")
        replace("function fall(now){\n const dt=", "function fall(now){\n if(now-last<1000/30){requestAnimationFrame(fall);return;}\n const dt=")
        # A single visual contact clock coordinates the rendered pose, expression,
        # ears and body. It never sends model messages or updates stored moods.
        start = page.index(b"  function react(zone){")
        end = page.index(b"  // ---- Body map:", start)
        page = page[:start] + (PACKAGE / "portrait_reactions.js").read_bytes() + b"\n" + page[end:]
        replace("if(reaction&&(now>reaction.end||logicalPose!==reaction.pose)){if(logicalPose===reaction.pose){showPose('resting');activeEmotion='neutral';}reaction=null;}",
                "updateContact();")
        replace("if(reaction&&name===reaction.pose)tex=face(reaction.type,reaction.side);",
                "if(reaction&&reaction.start!==null&&name===reaction.pose)tex=face(contactExpression(),reaction.side);")
        replace("if(speechFrame.shape)speaking=face(reaction&&name===reaction.pose?reaction.type:(idle&&IDLE[idle.name].face||''),reaction?reaction.side:0,speechFrame.shape);",
                "if(speechFrame.shape)speaking=face(reaction&&reaction.start!==null&&name===reaction.pose?contactExpression():(idle&&IDLE[idle.name].face||''),reaction?reaction.side:0,speechFrame.shape);")
        replace("touchMap:MOCHI_TOUCH_MAP,touch:touchMochi,",
                "touchMap:MOCHI_TOUCH_MAP,touch:(zone,options={})=>Object.keys(options).length?touchMochi(zone,options):(window.MochiReact?.(zone)||touchMochi(zone,options)),")
        replace("if(now>nextTwitch){twitchAt[Math.random()<.5?0:1]=now;",
                "if(!reaction&&!reducedMotion.matches&&now>nextTwitch){twitchAt[Math.random()<.5?0:1]=now;")
        replace("const target=now<foldUntil[i]?1:0;",
                "const target=!reducedMotion.matches&&now<foldUntil[i]?1:0;")
        replace("twitch[i]=k<.45&&!fold[i]?",
                "twitch[i]=!reducedMotion.matches&&k<.45&&!fold[i]?")
        replace("const move=reaction?BODY[REACT[reaction.type].body](now-reaction.start):act?",
                "const move=reaction?contactMove():!reducedMotion.matches&&act?")
        replace("if(!on){reaction=null;canvas.style.transform='';",
                "if(!on){if(reaction){clearContact();activeEmotion='neutral';showPose('resting');}canvas.style.transform='';")
        replace("gl.uniform1f(U.folding,name==='resting'?1:0);",
                "gl.uniform1f(U.folding,!reducedMotion.matches&&name==='resting'&&document.getElementById('mochiOutfit')?.value!=='cozy'&&document.getElementById('mochiOutfit')?.value!=='elegant'?1:0);")
        # Only the actual touched eye squints, then receives a small water glint.
        # Use the original closed-eye art and measured rig; no replacement raster.
        start = page.index(b"  if(face==='poke'){")
        end = page.index(b"  if(face==='annoyed')", start)
        page = page[:start] + (PACKAGE / "portrait_poke.js").read_bytes() + page[end:]
        replace("reaction=null,eyeSafeAt=0,shown=null", "reaction=null,shown=null")
        # Do not carry an ear fold or a painted reaction into a new external pose.
        replace("window.MochiReact=react;",
                "window.MochiReact=react;reducedMotion.addEventListener('change',()=>{if(reducedMotion.matches){foldUntil.fill(0);twitchAt.fill(-9);fold.fill(0);speed.fill(0);}});")
        # Respect reduced motion throughout the rendered scene, not just cel transitions.
        # Keep speech mouth frames alive; a static portrait should still lip-sync.
        replace("</head>", """<style>
@media(prefers-reduced-motion:reduce){
 .stage,.character-wrap,.character-wrap[class*="motion-"]{animation:none!important}
 .pose{transition:none!important}
 .reaction-mark.active{animation:none!important;opacity:1;transform:none}
 .petals-layer{display:none!important}
}
</style></head>""")
        replace("if(!motion||motion==='still')return;",
                "if(reducedMotion.matches||!motion||motion==='still')return;")
        replace("if(shake&&SHAKE_CLASSES.includes(shake))",
                "if(!reducedMotion.matches&&shake&&SHAKE_CLASSES.includes(shake))")
        replace("function animate(){px+=(tx-px)*.055;py+=(ty-py)*.055;",
                "function animate(){if(reducedMotion.matches){px=py=0;}else{px+=(tx-px)*.055;py+=(ty-py)*.055;}")
        replace("if(now-last<1000/30){requestAnimationFrame(fall);return;}\n const dt=",
                "if(reducedMotion.matches){last=now;requestAnimationFrame(fall);return;}\n if(now-last<1000/30){requestAnimationFrame(fall);return;}\n const dt=")
        replace("if(reaction||name!=='resting'){idle=null;nextIdle=now+6;}",
                "if(reducedMotion.matches||reaction||name!=='resting'){idle=null;nextIdle=now+6;}")
        replace("lookAt[i]+=((turn?turn[i]:act?act[3+i]:goal[i])-lookAt[i])*(turn?.14:.06);",
                "if(reducedMotion.matches)lookAt[i]=0;else lookAt[i]+=((turn?turn[i]:act?act[3+i]:goal[i])-lookAt[i])*(turn?.14:.06);")
        replace("const o=old||shown,shut=!reaction&&!idle&&!speaking&&now-blinkAt<.13&&f.shut;",
                "const o=old||shown,shut=!reducedMotion.matches&&!reaction&&!idle&&!speaking&&now-blinkAt<.13&&f.shut;")
        replace("gl.uniform1f(U.t,now);gl.uniform1f(U.mixF,speaking?1:",
                "gl.uniform1f(U.t,reducedMotion.matches?0:now);gl.uniform1f(U.mixF,speaking||reducedMotion.matches?1:")
        # The native body map deliberately ignores transient cels: no incorrect hitboxes.
        # Give the two repaired endpoint poses their own geometry.
        maps={
          "thinking":{"ears":[[110,40,20,30],[235,44,22,32]],"rose":[242,117,24,24],"handL":{"p":[[130,224],[95,296],[58,385],[62,432]],"r":18},"handR":{"p":[[240,345],[218,411],[122,442],[68,457]],"r":18},"bow":[202,479,42,40],"neck":[172,240,20,18],"shL":[85,265,20,22],"shR":[260,274,22,36],"chest":[166,341,77,49],"waistL":[111,412,25,28],"waistR":[198,420,25,28],"split":166},
          "dreamy":{"ears":[[98,46,18,28],[222,48,23,31]],"rose":[263,147,24,24],"handL":{"p":[[95,215],[110,277],[74,365],[81,440]],"r":18},"handR":{"p":[[211,218],[185,277],[218,369],[215,443]],"r":18},"bow":[218,478,42,39],"neck":[156,241,20,16],"shL":[70,262,19,27],"shR":[249,284,22,35],"chest":[151,347,68,48],"waistL":[114,422,22,27],"waistR":[203,423,24,28],"split":165}
        }
        replace("  function zoneOf(p,pose){", "  Object.assign(MAP,"+json.dumps(maps,separators=(',',':'))+");\n  function zoneOf(p,pose){")
        return page
    except (ValueError, OSError, KeyError, TypeError, IndexError):
        return original


def wire_sakura(page: bytes) -> bytes:
    """A separate transparent tree, planted behind the original character."""
    try:
        art = json.loads((PACKAGE / "sakura_art.json").read_text(encoding="utf-8"))
        raw = base64.b64decode(art["data"], validate=True)
        if raw[:4] != b"RIFF" or raw[8:12] != b"WEBP" or len(raw) > 1_000_000:
            return page
        marker = b'<div aria-hidden="true" class="petals-layer petals-back" id="petalsBack">'
        settings = b'<label class="row">Live motion <input checked id="liveToggle" type="checkbox"/></label>'
        if page.count(marker) != 1 or page.count(settings) != 1 or page.count(b"</head>") != 1:
            return page
        css = b"""<style>
#mochiSakura{position:absolute;z-index:1;inset:-2%;width:104%;height:104%;object-fit:fill;pointer-events:none;
 transform-origin:5% 100%;opacity:.86;animation:sakura-breeze var(--tree-period,9s) ease-in-out infinite;will-change:transform}
#mochiSakura[hidden]{display:none!important}
@keyframes sakura-breeze{0%,100%{transform:skewX(var(--tree-lean,-.45deg)) rotate(var(--tree-rotate-back,-.18deg))}48%{transform:skewX(var(--tree-gust,.65deg)) rotate(var(--tree-rotate-forward,.2deg))}72%{transform:skewX(var(--tree-settle,.14deg)) rotate(.03deg)}}
@media(prefers-reduced-motion:reduce){#mochiSakura{animation:none;transform:none}}
</style>"""
        tree = b'<img id="mochiSakura" alt="" aria-hidden="true" src="data:image/webp;base64,'+art["data"].encode("ascii")+b'"/>'
        toggle = b'<label class="row">Cherry tree <input checked id="sakuraToggle" type="checkbox"/></label>'
        return page.replace(b"</head>",css+b"</head>",1).replace(marker,tree+marker,1).replace(settings,settings+toggle,1)
    except (ValueError, KeyError, TypeError, OSError):
        return page
