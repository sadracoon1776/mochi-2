"""Reduced-motion guards for the actual served scene; no browser dependency."""
import re
import shutil
import subprocess
from io import BytesIO
import unittest

from mochi_model import interface, wardrobe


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
    return response.wfile.getvalue()


class ReducedMotionTests(unittest.TestCase):
    def test_every_outfit_pauses_ambient_motion_but_retains_lips(self):
        for outfit in wardrobe.OUTFITS:
            with self.subTest(outfit=outfit):
                page = served(outfit)
                self.assertIn(f'value="{outfit}" selected'.encode(), page)
                self.assertIn(b"if(reducedMotion.matches){px=py=0;}", page)
                self.assertIn(b"if(reducedMotion.matches){last=now;requestAnimationFrame(fall);return;}", page)
                self.assertIn(b"if(reducedMotion.matches||reaction||name!=='resting')", page)
                self.assertIn(b"gl.uniform1f(U.t,reducedMotion.matches?0:now)", page)
                self.assertIn(b"speaking||reducedMotion.matches?1:", page)
                self.assertIn(b".petals-layer{display:none!important}", page)
                self.assertIn(b"speechFrame.shape", page)
                self.assertIn(b"window.MochiSpeech = {Player, controls, lipFrame}", page)

    @unittest.skipUnless(shutil.which("node"), "Node is not installed")
    def test_reduced_motion_skips_profile_motion_and_freezes_parallax(self):
        page = served("original").decode()
        motion = re.search(r"function playProfileMotion\([^\n]+", page).group()
        parallax = re.search(r"function animate\(\)\{[^\n]+", page).group().removesuffix("animate();")
        code = """
const assert=require('node:assert/strict');
let reducedMotion={matches:true},tx=1,ty=.5,px=.4,py=.3,classes=0,frames=0;
let bg={style:{}}, wrap={style:{setProperty(){}},classList:{remove(){},add(){classes++}}};
const MOTION_CLASSES=[], effectTimers=[];
function requestAnimationFrame(){frames++}
"""
        checks = """
playProfileMotion('bounce',10);assert.equal(classes,0);
animate();assert.equal(px,0);assert.equal(py,0);assert.equal(frames,1);
reducedMotion.matches=false;animate();assert(px>0&&py>0);
assert.equal(frames,2);playProfileMotion('bounce',10);assert.equal(classes,1);
"""
        subprocess.run(["node", "-e", code + motion + "\n" + parallax + "\n" + checks],
                       check=True, capture_output=True, timeout=10)
