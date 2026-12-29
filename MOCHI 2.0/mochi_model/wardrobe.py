"""Offline, atomic alternate portrait atlases. The original remains the default."""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .portrait import EXPECTED, FIXED, POSES

ROOT = Path(__file__).resolve().parent / "wardrobe_assets"
OUTFITS = {"original": "Original lavender", "cozy": "Cozy everyday",
           "elegant": "Elegant evening"}


def outfit_from_path(path: str) -> str:
    selected = parse_qs(urlsplit(path).query).get("outfit", ["original"])[0]
    return selected if selected in OUTFITS else "original"


def _bundle(outfit: str) -> dict:
    if outfit not in ("cozy", "elegant"):
        raise ValueError("Unknown alternate wardrobe")
    frames = {}
    for pose in POSES:
        data = json.loads((ROOT / f"{outfit}_{pose}.json").read_text(encoding="utf-8"))
        if set(data) != {pose, pose + "_mid"}:
            raise ValueError("Incomplete wardrobe")
        for name, frame in data.items():
            raw = base64.b64decode(frame["data"], validate=True)
            if len(raw) > 300_000 or raw[:4] != b"RIFF" or raw[8:12] != b"WEBP":
                raise ValueError("Invalid wardrobe image")
            if not {"mouth", "neck", "ears"}.issubset(frame["rig"]):
                raise ValueError("Invalid wardrobe landmarks")
            if not any(k in frame["rig"] for k in ("eyes", "eyes2", "hit")):
                raise ValueError("Missing eyes")
        frames.update(data)
    return frames


def wire_wardrobe(page: bytes, outfit: str = "original") -> bytes:
    """Call after wire_avatar_frames. Failure leaves the original artwork intact."""
    original = page
    outfit = outfit if outfit in OUTFITS else "original"
    try:
        page = page.replace(b"\r\n", b"\n")
        if outfit != "original":
            frames = _bundle(outfit)
            rig = {}
            for pose in POSES:
                # Every live node is updated, including cels excluded from the shorter
                # alternate tracks. A skipped cel cannot flash the original outfit.
                mapping = {pose: pose}
                mapping.update({name: pose + "_mid" for name in EXPECTED[pose]
                                if name not in FIXED})
                for name, source in mapping.items():
                    frame = frames[source]
                    rx = rb'(<img\b[^>]*\bdata-pose="' + name.encode() + rb'"[^>]*\bsrc=")[^"]+(")'
                    src = b"data:image/webp;base64," + frame["data"].encode("ascii")
                    page, count = re.subn(rx, lambda m: m[1] + src + m[2], page)
                    if count != 1:
                        raise ValueError("Renderer changed")
                    rig[name] = frame["rig"]
            # Each outfit has one hand-drawn transition, no fabricated extra cels.
            # Preserve the same entry/hold/reverse-to-rest state machine.
            for pose in POSES:
                if pose == "resting":
                    before = "resting: ['resting_blink','resting_tilt']"
                    after = "resting: ['resting_blink','resting_tilt']"
                else:
                    names = [n for n in EXPECTED[pose] if n not in FIXED]
                    before = pose + ":[" + ",".join(repr(n) for n in names) + "]"
                    after = pose + ":[" + repr(names[0]) + "]"
                if before != after:
                    if page.count(before.encode()) != 1:
                        raise ValueError("Animation hook changed")
                    page = page.replace(before.encode(), after.encode(), 1)
            # Update mouth/eye donors as well as direct rig landmarks.
            def eyes(pose):
                f = rig[pose]
                return [v[:2] for v in (f.get("eyes") or f.get("eyes2") or f["hit"])]
            art = {name: {"pose": p, "eyes": eyes(p)} for name, p in
                   (("shut", "serene"), ("happy", "joyful_bounce"),
                    ("shout", "joyful_bounce"), ("o", "thinking"))}
            for name in ("shout", "o"):
                art[name]["mouth"] = rig[art[name]["pose"]]["mouth"]
            def replace_hook(marker, payload):
                nonlocal page
                marker = marker.encode()
                if page.count(marker) != 1:
                    raise ValueError("Renderer hook changed")
                page = page.replace(marker, payload.encode() + marker, 1)
            replace_hook(" const canvas=document.createElement('canvas');canvas.className='live-canvas';",
                         " Object.assign(RIG," + json.dumps(rig, separators=(",", ":")) + ");\n")
            replace_hook(" const angleOf=e=>", " Object.assign(ART," + json.dumps(art, separators=(",", ":")) + ");\n")
            # Body shape/exact arm positions differ; don't mislabel the original body zones.
            # Face, ears and rose remain interactive via per-pose measured landmarks.
            maps = {p: {"ears": [e + [21, 28] for e in rig[p]["ears"]],
                        "rose": frames[p]["rose"] + [25, 25]} for p in POSES}
            js = """  const wardrobeFaceMap = %s;
  function wardrobeZone(p,pose){
   const f=frames[pose], m=wardrobeFaceMap[pose];if(!f||!m)return null;
   const eyes=f.rig.eyes||f.rig.eyes2||f.rig.hit;
   const oval=([x,y,rx,ry])=>((p[0]-x)/rx)**2+((p[1]-y)/ry)**2<1;
   const [l,r]=eyes, mid=[(l[0]+r[0])/2,(l[1]+r[1])/2];
   if(oval([...mid,13,20]))return 'between';
   if(oval([...eyes[0].slice(0,2),15,14]))return 'eye-left';
   if(oval([...eyes[1].slice(0,2),16,14]))return 'eye-right';
   if(oval([...f.rig.mouth,16,11]))return 'mouth';
   if(oval(m.rose))return 'rose';
   if(oval(m.ears[0]))return 'ear-left';
   if(oval(m.ears[1]))return 'ear-right';
   if(oval([l[0]-2,l[1]+25,17,14]))return 'cheek-left';
   if(oval([r[0]+4,r[1]+25,19,14]))return 'cheek-right';
   if(oval([mid[0],mid[1]-28,34,17]))return 'forehead';
   if(oval([mid[0]+4,mid[1]-68,62,38]))return 'head';
   return null;
  }
""" % json.dumps(maps,separators=(",",":"))
            marker = "  function zoneOf(p,pose){"
            if page.count(marker.encode()) != 1:
                raise ValueError("Body map hook changed")
            page = page.replace(marker.encode(), (js+marker+" return wardrobeZone(p,pose);\n").encode(), 1)
        options = "".join(f'<option value="{k}"{" selected" if k == outfit else ""}>{label}</option>'
                          for k, label in OUTFITS.items())
        control = (b'<label class="row">Outfit <select id="mochiOutfit" aria-label="Mochi outfit">'
                   + options.encode() + b'</select></label>')
        marker = b'<label class="row">Live motion <input checked id="liveToggle" type="checkbox"/></label>'
        if page.count(marker) != 1 or page.count(b"</body>") != 1:
            return wire_wardrobe(original, "original") if outfit != "original" else original
        script = (ROOT.parent / "wardrobe.js").read_bytes()
        return page.replace(marker, marker + control, 1).replace(b"</body>", b"<script>"+script+b"</script></body>",1)
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return wire_wardrobe(original, "original") if outfit != "original" else original
