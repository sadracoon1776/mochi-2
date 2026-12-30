"""Tests the real client reaction clock without requiring native WebGL."""
from pathlib import Path
import shutil
import subprocess
import unittest

from mochi_model import interface, portrait, wardrobe


class ReactionTests(unittest.TestCase):
    def test_reaction_hooks_render_in_all_wardrobes(self):
        page = portrait.wire_avatar_frames(interface.wire_avatar_voice(interface.PLACES[0].read_bytes()))
        self.assertIn(b"updateContact();", page)
        self.assertIn(b"reaction.start!==null", page)
        self.assertIn(b"function contactMove", page)
        for outfit in ("original", "cozy", "elegant"):
            with self.subTest(outfit=outfit):
                result = wardrobe.wire_wardrobe(page, outfit)
                self.assertIn(b"function updateContact", result)
                self.assertIn(f'value="{outfit}" selected'.encode(), result)
                self.assertIn(b"speechFrame.shape", result)
                self.assertIn(b"const CEL_STACKS", result)

    @unittest.skipUnless(shutil.which("node"), "Node is not installed")
    def test_contact_clock_side_and_return(self):
        js = (Path(portrait.PACKAGE) / "portrait_reactions.js").read_text()
        prelude = """
const assert=require('node:assert/strict');
let reaction=null, now=10, on=true, eyeSafeAt=0, idle=null, logicalPose='resting', cel='resting', celPhase='rest';
let activeEmotion='neutral',foldUntil=[0,0],twitchAt=[-9,-9],marks=0, outfit='original';
const reducedMotion={matches:false},wrap={dataset:{}},document={getElementById:()=>({value:outfit})};
const actualCel=()=>cel,clearMotion=()=>{},showPose=p=>{logicalPose=p;}, playEffects=()=>marks++;
const POSE_HOLD=5000, ZONES={'ear-left':'ear','ear-right':'ear',head:'pat'};
const REACT={ear:{pose:'resting',mark:'!?',body:'shiver'},pat:{pose:'serene',mark:'♡',body:'nuzzle'}};
const BODY={nuzzle:k=>[k,0,0,0,0]}; const env=(k,up,hold,down)=>Math.min(k/up,1);
"""
        checks = """
assert(react('ear-left')); assert.equal(reaction.start,null); updateContact();
assert.equal(reaction.side,0); assert.equal(foldUntil[0],10.55); assert.equal(foldUntil[1],0);
now=10.2; assert(contactMove()[0]>0);
assert(react('ear-right')); updateContact();
assert.equal(foldUntil[0],0);assert(foldUntil[1]>10.2);
now=10.4; assert(contactMove()[0]<0);
now=12; updateContact(); assert.equal(reaction,null); assert.equal(logicalPose,'resting');
assert(!wrap.dataset.mochiTouch);
assert(react('head')); celPhase='enter'; now=12.5; updateContact(); assert.equal(reaction.start,null);
assert.deepEqual(contactMove(),[0,0,0,0,0]);
cel='serene';celPhase='hold'; now=12.7;updateContact();assert.equal(reaction.start,12.7);assert.equal(activeEmotion,'comfortable');
now=17.31;updateContact();assert.equal(logicalPose,'resting');
cel='resting';celPhase='rest';outfit='elegant'; now=20;
assert(react('ear-left'));updateContact();assert.equal(twitchAt[0],20);assert.deepEqual(foldUntil,[0,0]);
reducedMotion.matches=true;now=21;let before=marks;
assert(react('ear-right'));updateContact();assert.deepEqual(contactMove(),[0,0,0,0,0]);
assert.deepEqual(foldUntil,[0,0]);assert.deepEqual(twitchAt,[-9,-9]);assert.equal(marks,before);
logicalPose='thinking';updateContact();assert.equal(reaction,null);
"""
        subprocess.run(["node", "-e", prelude + js + checks], check=True, capture_output=True, timeout=10)
