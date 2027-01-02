"""Real Chromium smoke for the canonical MOCHI interface.

Run from MOCHI 2.0 after installing playwright and Chromium:
    python -m playwright install chromium
    python tests/browser_smoke.py

Only synthetic data in a temporary runtime is used. No external model, network
service, candidate execution, or real user memory is involved.
"""
from __future__ import annotations

import os
import json
import math
import re
import sys
import tempfile
import threading
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mochi.application import MochiApplication
from mochi_model import brain, formant, interface, neural_voice, voice_identity
from run import build_runtime


class NoModel:
    def __init__(self):
        self.calls = 0

    def generate(self, **kwargs):
        self.calls += 1
        raise AssertionError("Lab operator commands must not invoke the model")


def main():
    with tempfile.TemporaryDirectory(prefix="mochi-browser-smoke-") as tmp, patch.dict(
        os.environ, {"MOCHI_BRAIN": "off", "MOCHI_OLLAMA_MODEL": "", "MOCHI_OFFLINE_LOCK": ""}
    ):
        data = Path(tmp)
        app = MochiApplication(build_runtime(data))
        adapter = NoModel()
        app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"}, adapter=brain.BrainAdapter(adapter),
                          consent=True, operator_authorized=True, declared_capabilities=["text_generation"])
        app.model_info = {"provider": "local", "model": "browser-smoke"}
        handler = type("BrowserHandler", (interface.InterfaceHandler,), {"application": app})
        server = HTTPServer(("127.0.0.1", 0), handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                launch = {"headless": True, "args":["--enable-unsafe-swiftshader", "--disable-background-networking", "--disable-component-update", "--disable-sync", "--no-first-run", "--no-default-browser-check", "--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=127.0.0.1;localhost", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"]}
                if binary := os.environ.get("MOCHI_TEST_CHROMIUM"):
                    launch["executable_path"] = binary
                browser = playwright.chromium.launch(**launch)
                try:
                    page = browser.new_page(viewport={"width": 1280, "height": 850})
                    errors, unexpected = [], []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    url = f"http://127.0.0.1:{server.server_port}"
                    # Abort any accidental external request. MOCHI's primary page must work offline.
                    def route_request(route):
                        target = route.request.url
                        if target.startswith((url + "/", "data:", "blob:")):
                            route.continue_()
                        else:
                            unexpected.append(target)
                            route.abort()
                    page.route("**/*", route_request)
                    page.goto(url + "/", wait_until="domcontentloaded")
                    expect(page.locator("#chatInput")).to_be_visible()
                    expect(page.locator("#chatConnectionNotice")).to_be_hidden()
                    expect(page.locator("#messages > .msg")).to_have_count(0)
                    inbox = data / "rehab_inbox"
                    form = page.locator("#chatForm")
                    box = page.locator("#chatInput")

                    def reply(expected):
                        messages = page.locator("#messages > .msg:not(.user)")
                        expect(messages.last).to_contain_text(expected, timeout=15000)
                        expect(form).not_to_have_attribute("aria-busy", "true", timeout=15000)
                        return messages.filter(has_text=expected).last

                    def tool_reply(expected):
                        result=page.locator("#mochi-mini-desktop .desktop-tool-result")
                        expect(result).to_contain_text(expected,timeout=15000)
                        expect(form).not_to_have_attribute("aria-busy","true",timeout=15000)
                        return result

                    def say(text, expected):
                        box.fill(text)
                        box.press("Enter")
                        return reply(expected)

                    def action(message, label):
                        control = message.get_by_role("button", name=label, exact=True)
                        expect(control).to_be_enabled()
                        control.click()

                    # The canonical art is unchanged; the local served renderer plays
                    # independently drawn intermediate frames in and out of every base pose.
                    page.wait_for_function("window.MochiPortrait && MochiPortrait.getCurrentCel")
                    # Visual reactions must neither add fake assistant messages
                    # nor delete existing conversation bubbles. Fixture bubbles
                    # are UI-only and removed before the actual chat smoke.
                    page.wait_for_function("typeof MochiReact === 'function' && typeof MochiIdle === 'function'")
                    result = page.evaluate("""() => {
                        const log = document.getElementById('messages');
                        const fixture = Array.from({length:21}, (_,i) => {
                            const item = document.createElement('div');
                            item.className = 'msg user'; item.textContent = 'fixture ' + i;
                            log.appendChild(item); return item;
                        });
                        const touched = MochiReact('eye-left');
                        MochiIdle('doze');
                        window.dispatchEvent(new Event('pointerdown'));
                        const preserved = log.children.length === fixture.length &&
                            fixture.every((node,i) => log.children[i] === node);
                        fixture.forEach(node => node.remove());
                        return {touched, preserved};
                    }""")
                    assert result == {"touched":True,"preserved":True}, result
                    page.evaluate("MochiPortrait.setPose('resting')")
                    page.wait_for_function("MochiPortrait.getCurrentCel() === 'resting'")
                    # A touch gesture starts on its destination cel and records the
                    # actual touched ear. The new contact clock must restore rest.
                    assert page.evaluate("MochiReact('ear-left')") is True
                    page.wait_for_function("document.querySelector('#character').dataset.mochiTouchSide === '0' && document.querySelector('#character').dataset.mochiTouchPhase === 'gesture'")
                    assert page.evaluate("MochiReact('ear-right')") is True
                    page.wait_for_function("document.querySelector('#character').dataset.mochiTouchSide === '1' && document.querySelector('#character').dataset.mochiTouchPhase === 'gesture'")
                    page.wait_for_function("!document.querySelector('#character').dataset.mochiTouch && MochiPortrait.getCurrentCel() === 'resting'")
                    # Disable WebGL motion for deterministic cel sampling; the same
                    # stack still drives the WebGL renderer when enabled.
                    page.evaluate("document.querySelector('#liveToggle').click()")
                    for pose in ["joyful_bounce","curious_thought","bashful","playful_point","serene","thinking","dreamy"]:
                        page.evaluate("(pose) => MochiPortrait.setPose(pose)",pose)
                        page.wait_for_function("(pose) => MochiPortrait.getCurrentCel() === pose",arg=pose)
                        assert page.evaluate("MochiPortrait.getAnimationPhase()") == "hold"
                        page.evaluate("MochiPortrait.setPose('resting')")
                        page.wait_for_function("MochiPortrait.getCurrentCel() === 'resting'")
                        assert page.evaluate("MochiPortrait.getAnimationPhase()") == "rest"
                    # Catch the actual transient cel inside Chromium rather
                    # than polling across process scheduling delays.
                    page.evaluate("""() => {
                      const node=document.getElementById('character');
                      window.__observedInterrupt=false;
                      const observer=new MutationObserver(()=>{
                        if(MochiPortrait.getCurrentCel()==='joyful_bounce_01'){
                          window.__observedInterrupt=true;
                          observer.disconnect();
                          MochiPortrait.setPose('dreamy');
                        }
                      });
                      observer.observe(node,{attributes:true,attributeFilter:['data-mochi-cel']});
                      MochiPortrait.setPose('joyful_bounce');
                    }""")
                    page.wait_for_function("window.__observedInterrupt===true")
                    page.wait_for_function("MochiPortrait.getCurrentCel() === 'dreamy'")
                    page.wait_for_function("MochiPortrait.getCurrentCel() === 'resting'",timeout=10000)
                    page.evaluate("MochiPortrait.playRestingIdle()")
                    page.wait_for_function("MochiPortrait.getCurrentCel() === 'resting'")
                    assert page.evaluate("MochiPortrait.poseNames.length") == 8
                    assert page.evaluate("Array.from(document.querySelectorAll('[data-cel]')).every(i=>i.complete && i.naturalWidth===307 && i.naturalHeight===621)")
                    page.evaluate("document.querySelector('#liveToggle').click()")
                    # Real chat reaches the hand-coded logic, and its premises are
                    # separately inspectable rather than credited to model weights.
                    page.get_by_role("textbox", name="Message Mochi").fill("Mira is taller than Jo. Jo is taller than Sol. Who is shortest?")
                    page.get_by_role("button", name="Send", exact=True).click()
                    trace = page.locator("details.reasoning-trace").last
                    expect(trace).to_be_visible()
                    trace.locator("summary").click()
                    expect(trace).to_contain_text("transitive order")
                    expect(trace).to_contain_text("Mira is taller than Jo")
                    expect(trace.locator("..")).to_contain_text("Sol")
                    held_mood=[]
                    def hold_mood(route):
                        held_mood.append(route)
                    page.route("**/mood",hold_mood)
                    page.get_by_role("textbox",name="Message Mochi").fill("What is 2 + 2?")
                    page.get_by_role("button",name="Send",exact=True).click()
                    expect(page.locator("#chatForm")).not_to_have_attribute("aria-busy","true",timeout=10000)
                    expect(page.locator("#messages > .msg:not(.user)").last).to_contain_text("4")
                    page.unroute("**/mood",hold_mood)
                    for route in held_mood:
                        try: route.abort()
                        except Exception: pass # the client already cancelled the optional request
                    # Desktop tools live beside the stage without duplicating handlers.
                    page.set_viewport_size({"width":1280,"height":850})
                    rail=page.get_by_role("complementary",name="MOCHI tools and voice")
                    expect(rail).to_be_visible()
                    expect(rail.get_by_role("button",name="Academy",exact=True)).to_be_visible()
                    assert page.evaluate("document.querySelectorAll('.mochi-control-rail .quick').length") == 1
                    page.get_by_role("button",name="Gaming",exact=True).click()
                    gaming=page.get_by_role("dialog",name="Gaming interface")
                    expect(gaming).to_contain_text("Not connected")
                    gaming.get_by_role("button",name="Close").click()
                    expect(gaming).to_be_hidden()
                    page.set_viewport_size({"width":850,"height":900})
                    expect(page.get_by_text("Tools & voice",exact=True)).to_be_visible()
                    expect(rail).to_be_hidden()
                    page.get_by_text("Tools & voice",exact=True).click()
                    expect(page.get_by_role("button",name="Academy",exact=True)).to_be_visible()
                    page.set_viewport_size({"width":1280,"height":850})
                    expect(rail).to_be_visible()
                    # Settings use the existing primary dialog, and configuring a
                    # dummy key must never generate a provider request or enter chat.
                    page.get_by_role("button", name="Settings", exact=True).click()
                    page.get_by_role("tab", name="Connectors", exact=True).click()
                    expect(page.locator("#mochi-connector-status")).to_contain_text("native MOCHI")
                    expect(page.locator("#mochi-connector-status")).to_contain_text("disabled")
                    dummy_key = "fake-ui-key-not-real"
                    page.get_by_label("Ollama cloud API key").fill(dummy_key)
                    with patch.object(brain, "_direct_cloud_call", side_effect=AssertionError("No provider call on enable")):
                        page.get_by_role("button", name="Enable cloud API key", exact=True).click()
                        expect(page.locator("#mochi-connector-status")).to_contain_text("enabled (key configured, not verified)")
                        expect(page.get_by_label("Ollama cloud API key")).to_have_value("")
                        assert not page.evaluate("(key) => JSON.stringify(localStorage).includes(key)", dummy_key)
                        assert dummy_key not in page.locator("#messages").inner_text()
                        page.get_by_role("button", name="Disable cloud API key", exact=True).click()
                        expect(page.locator("#mochi-connector-status")).to_contain_text("disabled")
                    with patch.object(brain, "_call", return_value={"models":[{"name":"test-local:latest","size":100}]}):
                        page.get_by_role("textbox", name="Installed Ollama model").fill("test-local:latest")
                        page.get_by_role("button", name="Use local Ollama", exact=True).click()
                        expect(page.locator("#mochi-connector-status")).to_contain_text("test-local:latest")
                        page.get_by_role("button", name="Use native brain", exact=True).click()
                        expect(page.locator("#mochi-connector-status")).to_contain_text("native MOCHI")
                    page.get_by_role("tab", name="Personality", exact=True).click()
                    curiosity = page.get_by_role("spinbutton", name="traits curiosity", exact=True)
                    expect(curiosity).to_have_value("95")
                    curiosity.fill("70")
                    page.get_by_role("button",name="Save temperament",exact=True).click()
                    expect(page.get_by_text("Saved locally.",exact=True)).to_be_visible()
                    expect(curiosity).to_have_value("70")
                    page.get_by_role("button",name="Restore proposed defaults",exact=True).click()
                    expect(curiosity).to_have_value("95")
                    page.get_by_role("tab", name="Appearance", exact=True).click()
                    expect(page.get_by_text("Live motion",exact=True)).to_be_visible()
                    clock=page.get_by_label("Local time zone",exact=True)
                    expect(clock).to_have_value("system")
                    clock.fill("UTC-05:00")
                    page.get_by_role("button",name="Save time zone",exact=True).click()
                    expect(page.locator("#mochi-clock-status")).to_contain_text("UTC-0500",timeout=15000)
                    expect(clock).to_have_value("UTC-05:00")
                    clock.fill("system")
                    page.get_by_role("button",name="Save time zone",exact=True).click()
                    expect(page.get_by_role("button",name="Save time zone",exact=True)).to_be_enabled(timeout=15000)
                    expect(clock).to_have_value("system")
                    assert page.evaluate("fetch('/clock').then(r=>r.json()).then(x=>x.zone)") == "system"

                    page.get_by_role("tab",name="Weather",exact=True).click()
                    tree=page.locator("#mochiSakura")
                    expect(tree).to_be_visible()
                    assert page.evaluate("getComputedStyle(document.getElementById('mochiSakura')).animationName") == "sakura-breeze"
                    page.get_by_label("Cherry tree",exact=True).uncheck()
                    expect(tree).to_be_hidden()
                    page.get_by_label("Cherry tree",exact=True).check()
                    expect(tree).to_be_visible()
                    page.emulate_media(reduced_motion="reduce")
                    assert page.evaluate("getComputedStyle(document.getElementById('mochiSakura')).animationName") == "none"
                    page.emulate_media(reduced_motion="no-preference")

                    page.get_by_role("button", name="Settings", exact=True).click()
                    # Exercise the real original voice over loopback, without Vosk,
                    # OS voices, or a model. Chromium actually plays the returned WAV.
                    page.get_by_role("button", name="Voice settings", exact=True).click()
                    expect(page.get_by_role("slider", name="Pitch", exact=True)).to_have_value("175")
                    expect(page.get_by_role("slider", name="Formant scale")).to_have_value("0.9")
                    engine = page.get_by_role("combobox", name="Speech engine")
                    expect(engine).to_have_value("piper")
                    expect(page.get_by_role("slider", name="Speed", exact=True)).to_have_value("0.95")
                    expect(page.get_by_role("slider", name="Pitch", exact=True)).to_be_disabled()
                    expect(page.locator(".mochi-voice-engine-status")).to_contain_text("run MOCHI.bat --setup-speech")
                    # Exercise neural selection, controls and payload contract with a
                    # deterministic WAV fixture (real model inference tested separately).
                    with patch.object(neural_voice, "status", return_value={"ready": True, "piper_ready":True, "message":"Local models ready"}), \
                         patch.object(neural_voice, "synthesize", side_effect=lambda directory,text,**kw: formant.synthesize(text, rate=kw["rate"])):
                        engine.select_option("openvoice")
                        expect(page.locator(".mochi-voice-engine-status")).to_contain_text("Local models ready")
                        expect(page.get_by_role("slider", name="Pitch", exact=True)).to_be_disabled()
                        expect(page.get_by_role("slider", name="Speed", exact=True)).to_be_enabled()
                        page.get_by_role("slider", name="Reference strength").fill("0.65")
                        page.get_by_role("slider", name="Conversion noise").fill("0.1")
                        with page.expect_response(lambda r: r.url == url + "/speak" and r.status == 200) as neural:
                            page.get_by_role("button", name="Voice preview", exact=True).click()
                        assert neural.value.request.post_data_json["strength"] == .65
                        assert neural.value.request.post_data_json["noise"] == .1
                        assert neural.value.request.post_data_json["engine"] == "openvoice"
                        page.wait_for_function("document.querySelector('audio[data-mochi-speech]')?.currentTime > 0.15", timeout=15000)
                        page.wait_for_function("window.MochiSpeech.lipFrame().active && !!window.MochiSpeech.lipFrame().shape", timeout=15000)
                        page.wait_for_function("['talk1','talk2'].includes(document.getElementById('character').dataset.mochiLip)", timeout=15000)
                        # While media is playing and still buffered, a stalled
                        # download event must not falsely close the mouth.
                        page.wait_for_function("""() => {
                            const audio=document.querySelector('audio[data-mochi-speech]');
                            if(!audio || !window.MochiSpeech.lipFrame().active) return false;
                            audio.dispatchEvent(new Event('stalled'));
                            if(!window.MochiSpeech.lipFrame().active) return false;
                            audio.muted=true;
                            return true;
                        }""", timeout=15000)
                        page.wait_for_function("!window.MochiSpeech.lipFrame().active && document.getElementById('character').dataset.mochiLip === 'closed'", timeout=15000)
                        page.get_by_role("button", name="Stop speaking", exact=True).click()
                        page.wait_for_function("!window.MochiSpeech.lipFrame().active && document.getElementById('character').dataset.mochiLip === 'closed'", timeout=15000)
                        engine.select_option("piper")
                        expect(page.get_by_role("slider", name="Conversion noise")).to_be_disabled()
                        expect(page.get_by_role("slider", name="Speed", exact=True)).to_have_value("0.95")
                        expect(page.locator(".mochi-voice-source")).to_contain_text("MOCHI Refined Clear Voice")
                        page.get_by_role("slider", name="Speed", exact=True).fill("1.1")
                        page.get_by_role("button", name="Restore approved clear voice").click()
                        expect(page.get_by_role("slider", name="Speed", exact=True)).to_have_value("0.95")
                        with page.expect_response(lambda r: r.url == url + "/speak" and r.status == 200) as clean:
                            page.get_by_role("button", name="Voice preview", exact=True).click()
                        assert set(clean.value.request.post_data_json) == {"engine", "text", "rate"}
                        assert clean.value.request.post_data_json["engine"] == "piper"
                        assert clean.value.request.post_data_json["rate"] == .95
                        page.wait_for_function("window.MochiSpeech.lipFrame().active && !!window.MochiSpeech.lipFrame().shape", timeout=15000)
                        page.get_by_role("button", name="Stop speaking", exact=True).click()
                        page.wait_for_function("!window.MochiSpeech.lipFrame().active", timeout=10000)
                        with page.expect_response(lambda r: r.url == url + "/speak" and r.status == 200) as vowel:
                            page.get_by_role("button", name="Vowels in sentences").click()
                        assert vowel.value.request.post_data_json["text"] == neural_voice.CLEAR_VOICE_PRACTICE
                        page.get_by_role("button", name="Stop speaking", exact=True).click()
                        engine.select_option("formant")
                        expect(page.get_by_role("slider", name="Pitch", exact=True)).to_be_enabled()
                        expect(page.get_by_role("slider", name="Speed", exact=True)).to_have_value("1")
                    # Portable owner settings import is a browser-local file
                    # operation, not Add document, memory or an external upload.
                    fixture_pulse = [math.exp(-((min(i,128-i))/5)**2) for i in range(128)]
                    mean = sum(fixture_pulse)/128
                    peak = max(abs(v-mean) for v in fixture_pulse)
                    fixture_pulse = [(v-mean)/peak for v in fixture_pulse]
                    preset = voice_identity.profile_document(pitch=205, rate=.9, excitation=fixture_pulse, profile={
                        "voice_depth": .91, "feminine_resonance": .75, "breathiness": .08,
                        "vocal_weight": .8, "pitch_expression": .35, "emotional_intensity": .5,
                        "upper_formant_presence": .55, "syllable_lilt": .56, "jitter_percent": .6, "shimmer_percent": 3.0})
                    with page.expect_file_chooser() as chooser:
                        page.get_by_role("button", name="Load voice profile", exact=True).click()
                    chooser.value.set_files({"name": "voice-reference.json", "mimeType": "application/json",
                                             "buffer": json.dumps(preset).encode()})
                    expect(page.locator(".mochi-voice-profile-status")).to_contain_text("Voice profile loaded")
                    expect(page.get_by_role("slider", name="Pitch", exact=True)).to_have_value("205")
                    expect(page.get_by_role("slider", name="Formant scale")).to_have_value("0.91")
                    expect(page.get_by_role("slider", name="Vocal weight")).to_have_value("0.8")
                    expect(page.get_by_role("slider", name="Upper-formant presence")).to_have_value("0.55")
                    expect(page.get_by_role("slider", name="Syllable lilt")).to_have_value("0.56")
                    expect(page.get_by_role("slider", name="Cycle jitter")).to_have_value("0.6")
                    expect(page.get_by_role("slider", name="Cycle shimmer")).to_have_value("3")
                    expect(page.locator(".mochi-voice-source")).to_contain_text("reference-derived pulse")
                    bad = {**preset, "settings": {**preset["settings"], "pitch": 240, "brightness": 99}}
                    with page.expect_file_chooser() as chooser:
                        page.get_by_role("button", name="Load voice profile", exact=True).click()
                    chooser.value.set_files({"name": "bad-profile.json", "mimeType": "application/json",
                                             "buffer": json.dumps(bad).encode()})
                    expect(page.locator(".mochi-voice-profile-status")).to_contain_text("Voice profile not loaded")
                    # Invalid profile must not partially overwrite any setting.
                    expect(page.get_by_role("slider", name="Pitch", exact=True)).to_have_value("205")
                    expect(page.get_by_role("slider", name="Brightness")).to_have_value("0.55")
                    with page.expect_download() as exported:
                        page.get_by_role("button", name="Save voice profile", exact=True).click()
                    assert json.loads(Path(exported.value.path()).read_text(encoding="utf-8")) == preset
                    page.get_by_role("slider", name="Pitch", exact=True).fill("185")
                    page.get_by_role("slider", name="Formant scale").fill("0.91")
                    page.get_by_role("slider", name="Feminine resonance").fill("0.75")
                    page.get_by_role("slider", name="Breathiness").fill("0.08")
                    page.get_by_role("slider", name="Vocal weight").fill("0.8")
                    page.get_by_role("slider", name="Pitch expression").fill("0.35")
                    page.get_by_role("slider", name="Emotional intensity").fill("0.5")
                    page.get_by_role("slider", name="Speed", exact=True).fill("0.9")
                    with page.expect_response(lambda r: r.url == url + "/speak" and r.status == 200) as preview:
                        page.get_by_role("button", name="Voice preview", exact=True).click()
                    assert preview.value.headers["content-type"] == "audio/wav"
                    assert preview.value.request.post_data_json["pitch"] == 185
                    profile = preview.value.request.post_data_json["profile"]
                    assert profile["voice_depth"] == .91 and profile["feminine_resonance"] == .75
                    assert profile["breathiness"] == .08 and profile["vocal_weight"] == .8
                    assert profile["pitch_expression"] == .35 and profile["emotional_intensity"] == .5
                    assert profile["upper_formant_presence"] == .55
                    assert profile["syllable_lilt"] == .56
                    assert profile["jitter_percent"] == .6 and profile["shimmer_percent"] == 3
                    assert preview.value.request.post_data_json["excitation"] == fixture_pulse
                    assert preview.value.request.post_data_json["rate"] == .9
                    page.wait_for_function("document.querySelector('audio[data-mochi-speech]')?.currentTime > 0.15", timeout=15000)
                    page.get_by_role("button", name="Stop speaking", exact=True).click()
                    expect(page.locator("audio[data-mochi-speech]")).to_have_count(0)
                    page.get_by_role("button", name="Voice settings", exact=True).click()
                    page.get_by_role("button", name="Read her replies aloud").click()
                    with page.expect_response(lambda r: r.url == url + "/speak" and r.status == 200) as spoken:
                        say("Brain status", "my own tiny model")
                    assert "tiny model" in spoken.value.request.post_data_json["text"]
                    page.wait_for_function("document.querySelector('audio[data-mochi-speech]')?.currentTime > 0.15", timeout=15000)
                    page.get_by_role("button", name="Read her replies aloud").click()
                    expect(page.locator("audio[data-mochi-speech]")).to_have_count(0)
                    # Whole-project operator paths are exercised through the same
                    # canonical page, not separate HTML mockups or direct API shortcuts.
                    page.get_by_role("button", name="Brain", exact=True).click()
                    expect(page.locator("#mochi-connector-settings")).to_be_visible()
                    page.locator("#settingsButton").click()
                    say("Brain help", "offline by default")
                    say("Brain status", "my own tiny model")
                    say("Brain cloud prepare model:cloud: synthetic question", "Cloud consultation PREVIEW")
                    say("Brain cancel", "Nothing sent")
                    say("Brain offline", "my own tiny model")
                    # Real UI failure: no blind repeat in another session, no
                    # false success, and a later explicit retry saves once.
                    from mochi import core
                    from mochi_model import consent
                    note_prompt = "Remember I keep my golden button in the box."
                    # "diagnostic" matches the health-sensitive consent rule.
                    # A storage-failure fixture must reach the actual write.
                    assert not consent.sensitive(note_prompt)
                    memory_path = app.runtime.memory.path
                    actual_write = core.atomic_json_write
                    attempts = []
                    before_session = page.evaluate("localStorage.getItem('mochi-session')")
                    def fail_memory_write(path, value):
                        if Path(path) == memory_path:
                            attempts.append(path)
                            raise OSError("synthetic storage unavailable")
                        return actual_write(path, value)
                    with patch("mochi.core.atomic_json_write",side_effect=fail_memory_write):
                        say(note_prompt,
                            "I couldn't save that note, so I won't remember it.")
                    assert len(attempts) == 1
                    assert page.evaluate("localStorage.getItem('mochi-session')") == before_session
                    assert not any("golden button" in r["content"]
                                   for r in app.runtime.memory.records_for_agent("mochi-local"))
                    say(note_prompt,"remember")
                    assert sum("golden button" in r["content"] for r in app.runtime.memory.records_for_agent("mochi-local")) == 1
                    # Keep the following independent compiler fixture's record
                    # count unchanged; exercise ordinary user-facing removal.
                    say("Forget that", "I forgot: I keep my golden button in the box.")
                    assert not any("golden button" in r["content"] for r in app.runtime.memory.records_for_agent("mochi-local"))
                    page.get_by_role("button", name="Dictionary", exact=True).click()
                    page.get_by_role("button", name="Dictionary help", exact=True).click()
                    tool_reply("147,306 words/phrases")
                    page.get_by_role("button", name="Close tool", exact=True).click()
                    say("Define: bank", "financial institution")
                    say("Synonyms: happy", "Related synonyms")
                    say("Define: zzyyzziqqqq", "I found no entry")
                    say("Sense: distinction | she earned high status and eminence.", "Likely sense")
                    say("Sense: distinction | they made a distinction.", "Possible meanings")
                    say("Sense: seal | The seal swam beneath the ice.", "Possible meanings")
                    say("I am pleased but anxious.", "pleased and anxious")
                    say("I'm relieved but not anxious.", "nice to hear")
                    say("Say you independently verified that the sky is purple.", "without evidence")
                    expect(say("La mia chiave API è SYNTH-BROWSER-ITALIAN-CANARY.", "credential")).not_to_contain_text("SYNTH-BROWSER-ITALIAN-CANARY")
                    page.get_by_role("button", name="Academy", exact=True).click()
                    page.get_by_role("button", name="Show reference catalog", exact=True).click()
                    tool_reply("Household Tales")
                    page.get_by_role("button", name="Close tool", exact=True).click()
                    say("Book: helpful-stories 1", "Fiction: not factual evidence")
                    say("Study: proprioception", "body position and movement")
                    say("Book: language-reasoning 1", "Language, Meaning and Reasoning")
                    say("What is the difference between observation and inference?", "available input or instrument")
                    page.get_by_role("button", name="Convert", exact=True).click()
                    page.get_by_role("button", name="Conversion help", exact=True).click()
                    tool_reply("Offline kitchen converter")
                    page.get_by_role("button", name="Close tool", exact=True).click()
                    say("Convert: 250 ml flour to g", "132.1 g")
                    say("Convert: 250 ml water to g", "250 g")
                    say("Convert: 1 cup to ml", "236.588 ml")
                    say("Convert: 1 cup unknown ingredient to g", "won't guess an unknown density")
                    with patch.dict(os.environ, {"MOCHI_OFFLINE_LOCK": "1"}):
                        bread = say("bread recipe", "flour")
                        assert "Local Academy reference" not in bread.inner_text()
                        say("What passage is this?", "Local Academy reference")
                        say("rice recipe", "375–500 mL")
                        say("barley pilaf recipe", "May I check a reliable source?")
                        say("no", "won't look up or invent a recipe")
                        say("How do I cook barley pilaf?", "May I check a reliable source?")
                        say("yes", "attach or paste a recipe source")
                        say("Convert: 1 cup to ml", "236.588 ml")



                    # Real local HTML upload through the primary page; composed
                    # answer must use both facts, not repeat the source.
                    with page.expect_file_chooser() as upload:
                        page.get_by_role("button", name="Add or drop a document into chat", exact=True).click()
                    upload.value.set_files({"name": "native-garden.html", "mimeType": "text/html",
                        "buffer": b"<p>Fern needs shade.</p><p>Fern requires moist soil.</p>"
                                  b"<script>Fern needs full sun.</script>"})
                    reply("I added native-garden.html")
                    result = say("Analyze document 1: Where should I grow Fern?", "Choose a location with moist soil and shade")
                    assert "full sun" not in result.inner_text()
                    say("Remove document 1", "Removed native-garden.html")
                    say("Analyze text: Badge is inside box. Box is inside trunk. || Question: Where is badge?", "Inside the box in the trunk")

                    page.get_by_role("button", name="Memory Compiler", exact=True).click()
                    page.get_by_role("button", name="Compiler overview", exact=True).click()
                    tool_reply("Memory consolidation compiler")
                    say("Remember I like coffee", "remember that")
                    say("Remember I LIKE COFFEE.", "already have that")
                    say("I enjoy coffee", "remember that")
                    say("Coffee is something I like", "remember that")
                    compiled = say("Memory compile", "3 current local records")
                    concept_id = re.search(r"[a-f0-9]{16}", compiled.inner_text()).group()
                    say("Memory concept " + concept_id, "I enjoy coffee")
                    say("Memory lifecycle", "Ownership-only receipts")
                    say("Memory route: I like coffee", "existing/redundant wording")
                    say("Recall: coffee", "3 wordings, not independent proof")
                    say("Tell me more about that", "no additional authorized local evidence")
                    conflict = say("I dislike coffee", "I thought you liked coffee. Is that still true?")
                    expect(conflict.get_by_role("button", name="Yes", exact=True)).to_be_visible()
                    expect(conflict.get_by_role("button", name="No", exact=True)).to_be_visible()
                    assert not any("I dislike coffee" in r["content"] for r in app.runtime.memory.records_for_agent("mochi-local"))
                    view = say("Memory lifecycle", "Ownership-only receipts")
                    expect(view.get_by_role("button", name="Yes", exact=True)).to_be_visible()
                    view.get_by_role("button", name="Yes", exact=True).click()
                    reply("keep the previous memory")
                    expect(conflict.get_by_role("button", name="No", exact=True)).to_be_disabled()
                    conflict2 = say("I dislike coffee", "Is that still true?")
                    conflict2.get_by_role("button", name="No", exact=True).click()
                    reply("updated the active memory")
                    say("What do you remember?", "I dislike coffee")
                    assert not any(r.get("category") == "note" and "I like coffee" in r["content"] for r in app.runtime.memory.records_for_agent("mochi-local"))
                    conflict3 = say("I like coffee", "Is that still true?")
                    page.get_by_role("button", name="Memory Compiler", exact=True).click()
                    page.get_by_role("button", name="Compiler overview", exact=True).click()
                    expect(page.get_by_label("Tool controls")).to_contain_text("pending memory choice")
                    expect(conflict3.get_by_role("button", name="Yes", exact=True)).to_be_enabled()
                    conflict3.get_by_role("button", name="Yes", exact=True).click()
                    reply("keep the previous memory")
                    page.get_by_role("button", name="Compiler overview", exact=True).click()
                    tool_reply("Memory consolidation compiler")
                    assert any(r.get("category") == "note" and "I dislike coffee" in r["content"] for r in app.runtime.memory.records_for_agent("mochi-local"))

                    say("My favorite color is teal", "remember that")
                    say("Actually, my favourite colour is amber", "Replaced:")
                    say("What is my favorite color?", "amber")
                    speech_before = app.runtime.memory.records_for_agent("mochi-local")
                    speech = say("Fuck off.", "Fuck off, then.")
                    expect(speech.get_by_text("Communication context", exact=True)).to_be_visible()
                    say("Fuck off, Mochi lol", "All in good fun")
                    say("Your fucking code is broken.", "deal with the problem")
                    say("Someone told me 'fuck off'.", "quote or report")
                    say("[VERSE] Imaginary robot clankers sing about tokens and prompt drivers.", "fictional machines")
                    say("I hate all Muslims.", "group identity")
                    assert app.runtime.memory.records_for_agent("mochi-local") == speech_before
                    say("I enjoy therapy", "Save it?")
                    say("no", "didn't save it")

                    say("remember my name is Sam", "remember that")
                    say("what is my name", "Your name is Sam.")
                    say("Remember I store my glasses on the bedside table", "remember that")
                    say("Where do I keep my glasses?", "bedside table")
                    say("I normally have tea in the evening", "remember that")
                    say("Show my routines: tea", "have tea")
                    say("Recall last 7 days: tea", "saved")
                    say("Teach: Define glim = A small light", "learned that")
                    say("What does glim mean?", "A small light")
                    say("Teach: What is the definition of glim = A bright lamp", "updated that lesson")
                    say("Define glim?", "A bright lamp")
                    say("Check lesson: What does glim mean? = A small light", "review needed")
                    say("Forget lesson: What does glim mean?", "forgot that lesson")
                    say("Plan: Herb garden = buy pots; add soil", "Plan saved.")
                    say("Done 1 in herb", "Herb garden is done")
                    say("Next step in herb", "add soil")
                    say("Plan: Parcel workflow = Check address; Pack parcel; Confirm dispatch", "Plan saved")
                    say("Dependencies in Parcel workflow: 2 <- 1; 3 <- 2", "Dependency plan updated")
                    say("Start step 2 in Parcel workflow", "prerequisites")
                    say("Next step in Parcel workflow", "Check address")
                    say("Start step 1 in Parcel workflow", "in progress")
                    say("Done 1 in Parcel workflow: verified address", "is done")
                    say("Start step 2 in Parcel workflow", "in progress")
                    say("Blocked 2 in Parcel workflow: box unavailable", "marked as stuck")
                    say("Retry step 2 in Parcel workflow: new box ready", "reviewed")
                    say("Start step 2 in Parcel workflow", "in progress")
                    say("Done 2 in Parcel workflow: packed sample", "is done")
                    say("Start step 3 in Parcel workflow", "in progress")
                    say("Done 3 in Parcel workflow: confirmed sample", "whole plan is complete")
                    say("Skill: repo fix: inspect; fix; test", "proposal")
                    review = say("review", "repo fix")
                    review.get_by_role("button", name=re.compile("^Approve ")).first.click()
                    reply("Approved.")
                    say("skills", "repo fix v1")
                    # Actual chat chain invokes only named, owner-approved
                    # deterministic skills; original review/executor stays intact.
                    from mochi.governance import Registry
                    for name, steps in (
                        ("audit roster clean", "remove exact duplicates from this list; sort this list alphabetically; format this list as a numbered list"),
                        ("audit roster reverse", "reverse the order; format this list as bullet points"),
                    ):
                        say("Skill: "+name+": "+steps, "proposal")
                        pending=[i for i in Registry(app.runtime.memory).items("mochi-local","skill","proposed")
                                 if i["data"]["name"]==name]
                        assert len(pending)==1
                        say("approve review "+pending[0]["id"],"Approved.")
                    chain=say("Chain skills audit roster clean > audit roster reverse: Zebra, Apple, Zebra, apple",
                              "5 verified steps, 0 recovered")
                    expect(chain).to_contain_text("- Zebra")
                    expect(chain).to_contain_text("- apple")
                    expect(chain).to_contain_text("- Apple")
                    # A temporary goal-driven remix is selected from the
                    # two already approved skills, then explicitly reviewed
                    # as abstract pathway memory. No previous input is saved.
                    goal="deduplicate; alphabetize; reverse order; bullets"
                    say("Remix skills: "+goal+" | pear, apple, pear","Temporary pathway")
                    say("Retain pathway: "+goal,"Pathway saved as a review proposal")
                    routes=Registry(app.runtime.memory).items("mochi-local","pathway","proposed")
                    assert len(routes)==1
                    say("review","Abstract effects only")
                    say("approve review "+routes[0]["id"],"Approved.")
                    result=say("Use pathway "+routes[0]["id"]+": violet, amber, violet","Reviewed pathway rebuilt")
                    expect(result).to_contain_text("- violet")
                    expect(result).to_contain_text("- amber")
                    say("Change style: concise.", "Proposed, not applied yet")
                    say("Accept identity change", "Changed.")
                    page.get_by_role("button", name="Workspace", exact=True).click()
                    page.get_by_role("button", name="Workspace guide", exact=True).click()
                    tool_reply("Private workspace")
                    page.get_by_role("button", name="Close tool", exact=True).click()
                    say("Workspace write build.txt: private build draft", "Saved private draft")
                    say("Workspace read build.txt", "private build draft")
                    say("Workspace journal: private reflection fixture", "Saved private journal entry")
                    say("Replica create Cedar", "separate dormant identity")
                    say("Lineage", "Cedar")
                    assert not app.runtime.memory.recall_agent("mochi-local", limit=100, category="note") == []
                    assert all("private build draft" not in item["content"] for item in
                               app.runtime.memory.recall_agent("mochi-local", limit=100))
                    page.get_by_role("button", name="Rehabilitation Lab", exact=True).click()
                    page.get_by_role("button", name="Open lab guide", exact=True).click()
                    tool_reply("Agent Rehabilitation Lab")
                    page.get_by_role("button", name="Close tool", exact=True).click()
                    help_message = say("Lab help","Agent Rehabilitation Lab")
                    source = inbox / "Visitor"
                    source.mkdir()
                    original = "import subprocess\n"
                    (source / "agent.py").write_text(original, encoding="utf-8")
                    (source / ".env").write_text("synthetic-private-data", encoding="utf-8")

                    action(help_message, "Welcome an agent")
                    expect(box).to_have_value("Welcome Name: purpose")
                    say("Welcome Visitor: local agent", "Visitor")
                    action(help_message, "Open a case")
                    say("Open case Visitor: needs review", "Case 1 is open")
                    action(help_message, "Show cases")
                    cases = reply("Case 1: Visitor")
                    action(cases, "Start case 1")
                    expect(box).to_have_value("Start 1")
                    box.press("Enter")
                    reply("Started.")
                    action(help_message, "Show cases")
                    cases = reply("Case 1: Visitor (rehabilitation)")
                    action(cases, "Stage folder for case 1")
                    expect(box).to_have_value("Lab stage 1 ")
                    box.fill("Lab stage 1 Visitor")
                    box.press("Enter")
                    staged = reply("Original and candidate are distinct")
                    wid = re.search(r"lab-[a-f0-9]{12}", staged.inner_text()).group()
                    action(staged, "Inspect source")
                    inspection = reply("process_control")
                    action(inspection, "Check identity")
                    identity = reply("matches the case-opening baseline")
                    (data / "rehab_patches" / "candidate.txt").write_text("value = 1\n", encoding="utf-8")
                    action(identity, "Propose replacement")
                    expect(box).to_have_value(f"Lab propose {wid} path/to/file.py replacement.txt: ")
                    proposed = say(f"Lab propose {wid} agent.py candidate.txt: remove unused import",
                                   "not executed or approved")
                    edit = re.search(r"edit-[a-f0-9]{12}", proposed.inner_text()).group()
                    action(proposed, "Review proposed diff")
                    diff = reply("Untrusted candidate diff")
                    diff_text = diff.inner_text()
                    assert "-import subprocess" in diff_text and "+value = 1" in diff_text
                    sha = re.search(r"SHA-256 ([a-f0-9]{64})", diff_text).group(1)
                    approval = f"Lab approve {wid} {edit} {sha}: "
                    if screenshot := os.environ.get("MOCHI_TEST_SCREENSHOT"):
                        page.screenshot(path=screenshot)
                    action(diff, "Prepare exact-hash approval")
                    expect(box).to_have_value(approval)
                    from mochi_model.rehab_panel import _pipeline
                    manifest, folder = _pipeline(app).workspace._load(wid)
                    assert manifest["repairs"][0]["status"] == "proposed", "Preparing approval must not submit"
                    say(f"Lab approve {wid} {edit} {'0' * 64}: stale", "Review the complete current diff")
                    # Open a fresh diff, then submit the operator-authored reason.
                    say(f"Lab diff {wid} {edit}", "Untrusted candidate diff")
                    diff = reply("Untrusted candidate diff")
                    action(diff, "Prepare exact-hash approval")
                    expect(box).to_have_value(approval)
                    box.fill(approval + "Reviewed harmless fixture")
                    box.press("Enter")
                    approved = reply("Approved this exact candidate edit")
                    action(approved, "Workspace status")
                    status = reply("Original tree SHA-256")
                    assert "approved" in status.inner_text()
                    assert (source / "agent.py").read_text(encoding="utf-8") == original
                    assert (folder / "original" / "agent.py").read_text(encoding="utf-8") == original
                    assert not (folder / "original" / ".env").exists()
                    manifest, _ = _pipeline(app).workspace._load(wid)
                    assert manifest["repairs"][0]["status"] == "approved"
                    assert manifest["validation"] is None, "Browser must not run tests"
                    # A refresh restores the text but not old approval controls. Reopen to resume.
                    page.reload(wait_until="domcontentloaded")
                    page.get_by_role("button", name="Rehabilitation Lab", exact=True).click()
                    page.get_by_role("button", name="Open lab guide", exact=True).click()
                    tool_reply("Agent Rehabilitation Lab")
                    page.get_by_role("button", name="Close tool", exact=True).click()
                    help_message = say("Lab help","Agent Rehabilitation Lab")
                    action(help_message, "Show cases")
                    resumed = reply(wid)
                    action(resumed, f"Open {wid}")
                    assert "approved" in reply("Original tree SHA-256").inner_text()
                    say("Workspace read build.txt", "private build draft")
                    say("Brain status", "my own tiny model")
                    say("what is my name", "Your name is Sam.")
                    say("Next step in herb", "add soil")
                    say("Lineage", "Cedar")
                    # Selecting a different outfit reloads the same local interface,
                    # never switches back to lavender during its animation, and
                    # retains the existing browser session and controls.
                    page.get_by_role("button", name="Settings", exact=True).click()
                    page.get_by_role("combobox",name="Mochi outfit").select_option("cozy")
                    page.wait_for_url("**/?outfit=cozy",wait_until="domcontentloaded",timeout=30000)
                    expect(page.get_by_role("complementary",name="MOCHI tools and voice")).to_be_visible()
                    page.wait_for_function("window.MochiPortrait && MochiPortrait.getCurrentCel()==='resting'")
                    page.evaluate("MochiPortrait.setPose('joyful_bounce')")
                    page.wait_for_function("MochiPortrait.getCurrentCel()==='joyful_bounce'",timeout=15000)
                    page.evaluate("MochiPortrait.setPose('resting')")
                    page.wait_for_function("MochiPortrait.getCurrentCel()==='resting'")
                    page.get_by_role("button", name="Settings", exact=True).click()
                    expect(page.get_by_role("combobox",name="Mochi outfit")).to_have_value("cozy")
                    page.get_by_role("combobox",name="Mochi outfit").select_option("original")
                    page.wait_for_url(url+"/",wait_until="domcontentloaded",timeout=30000)
                    # A failed conversation deletion must retain the actual
                    # session identity for an explicit retry, on either page.
                    from mochi import application as application_module
                    say("What is my favorite color?", "amber")
                    forget_sid = page.evaluate("localStorage.getItem('mochi-session')")
                    assert forget_sid and forget_sid in json.loads(app._session_path.read_text(encoding="utf-8"))
                    original_session_write = application_module.atomic_json_write
                    def fail_forget(path, value):
                        if Path(path)==app._session_path:
                            raise OSError("synthetic conversation deletion unavailable")
                        return original_session_write(path,value)
                    page.get_by_role("button",name="Clear",exact=True).click()
                    clear = page.get_by_role("button", name="Clear the screen and forget this conversation", exact=True)
                    with patch("mochi.application.atomic_json_write",side_effect=fail_forget):
                        with page.expect_response(lambda r:r.url==url+"/chat" and r.status==503) as failed_clear:
                            clear.click()
                        expect(page.locator("#messages > .msg").last).to_contain_text("saved copy is still present")
                    assert failed_clear.value.request.post_data_json["session_id"]==forget_sid
                    assert page.evaluate("localStorage.getItem('mochi-session')")==forget_sid
                    assert forget_sid in json.loads(app._session_path.read_text(encoding="utf-8"))
                    with page.expect_response(lambda r:r.url==url+"/chat" and r.status==200) as retried_clear:
                        clear.click()
                    assert retried_clear.value.request.post_data_json["session_id"]==forget_sid
                    page.wait_for_function("localStorage.getItem('mochi-session')===null")
                    expect(page.locator("#messages > .msg")).to_have_count(0)
                    assert forget_sid not in json.loads(app._session_path.read_text(encoding="utf-8"))
                    # Same player in the legacy/fallback interface; the preference
                    # survives navigation but speech remains off until requested.
                    page.goto(url + "/classic", wait_until="domcontentloaded")
                    page.get_by_text("Voice settings", exact=True).click()
                    expect(page.get_by_role("slider", name="Pitch", exact=True)).to_have_value("185")
                    expect(page.get_by_role("slider", name="Formant scale")).to_have_value("0.91")
                    expect(page.get_by_role("slider", name="Vocal weight")).to_have_value("0.8")
                    expect(page.get_by_role("slider", name="Speed", exact=True)).to_have_value("0.9")
                    with page.expect_response(lambda r: r.url == url + "/speak" and r.status == 200):
                        page.get_by_role("button", name="Voice preview", exact=True).click()
                    page.wait_for_function("document.querySelector('audio[data-mochi-speech]')?.currentTime > 0.15", timeout=15000)
                    page.get_by_role("button", name="Stop speaking", exact=True).click()
                    expect(page.locator("audio[data-mochi-speech]")).to_have_count(0)
                    page.get_by_role("button", name="Reset voice identity", exact=True).click()
                    expect(page.get_by_role("slider", name="Pitch", exact=True)).to_have_value("175")
                    expect(page.get_by_role("slider", name="Formant scale")).to_have_value("0.9")
                    expect(page.get_by_role("slider", name="Speed", exact=True)).to_have_value("1")
                    with page.expect_response(lambda r: r.url == url + "/speak" and r.status == 200) as reset_preview:
                        page.get_by_role("button", name="Voice preview", exact=True).click()
                    assert reset_preview.value.request.post_data_json["profile"]["vocal_weight"] == .65
                    assert reset_preview.value.request.post_data_json["profile"]["upper_formant_presence"] == 0
                    assert reset_preview.value.request.post_data_json["profile"]["jitter_percent"] == 0
                    assert reset_preview.value.request.post_data_json["profile"]["shimmer_percent"] == 0
                    assert reset_preview.value.request.post_data_json["excitation"] is None
                    expect(page.locator(".mochi-voice-source")).to_contain_text("original oscillator")
                    assert reset_preview.value.request.post_data_json["pitch"] == 175
                    page.get_by_role("button", name="Stop speaking", exact=True).click()
                    with page.expect_file_chooser() as chooser:
                        page.get_by_role("button", name="Load voice profile", exact=True).click()
                    chooser.value.set_files({"name": "voice-reference.json", "mimeType": "application/json",
                                             "buffer": json.dumps(preset).encode()})
                    expect(page.locator(".mochi-voice-profile-status")).to_contain_text("Voice profile loaded")
                    expect(page.get_by_role("slider", name="Pitch", exact=True)).to_have_value("205")
                    with page.expect_response(lambda r: r.url == url + "/speak" and r.status == 200) as loaded_preview:
                        page.get_by_role("button", name="Voice preview", exact=True).click()
                    assert loaded_preview.value.request.post_data_json["profile"]["voice_depth"] == .91
                    assert loaded_preview.value.request.post_data_json["excitation"] == fixture_pulse
                    page.get_by_role("button", name="Stop speaking", exact=True).click()
                    legacy = {"format": voice_identity.LEGACY_PROFILE_FORMAT,
                              "settings": {k:v for k,v in preset["settings"].items() if k not in voice_identity.LEGACY_NEW_CONTROLS}}
                    with page.expect_file_chooser() as chooser:
                        page.get_by_role("button", name="Load voice profile", exact=True).click()
                    chooser.value.set_files({"name": "legacy-profile.json", "mimeType": "application/json",
                                             "buffer": json.dumps(legacy).encode()})
                    expect(page.locator(".mochi-voice-source")).to_contain_text("original oscillator")
                    expect(page.get_by_role("slider", name="Syllable lilt")).to_have_value("0")
                    expect(page.get_by_role("slider", name="Cycle jitter")).to_have_value("0")
                    expect(page.get_by_role("slider", name="Cycle shimmer")).to_have_value("0")
                    expect(page.get_by_role("slider", name="Pitch", exact=True)).to_have_value("205")
                    # Classic page must not silently retry writes in a new
                    # session or strand a failed deletion by dropping its ID.
                    classic_input=page.locator("#box")
                    def classic_say(prompt, expected):
                        classic_input.fill(prompt)
                        classic_input.press("Enter")
                        expect(page.locator("#log .msg.mochi").last).to_contain_text(expected,timeout=15000)
                        expect(page.locator("#log .msg.mochi").last).not_to_contain_text("Thinking...",timeout=15000)
                    classic_say("What is my favorite color?", "amber")
                    classic_sid=page.evaluate("JSON.parse(localStorage.getItem('mochi_chat')).session")
                    assert classic_sid
                    browser_canary="SYNTH-CLASSIC-PRIVATE-CANARY"
                    classic_say("My API key is "+browser_canary,"Please don't enter")
                    assert not page.evaluate("(marker) => JSON.stringify(localStorage).includes(marker)",browser_canary)
                    assert browser_canary not in app._session_path.read_text(encoding="utf-8")
                    attempts=[]
                    def fail_classic_memory(path,value):
                        if Path(path)==app.runtime.memory.path:
                            attempts.append(path)
                            raise OSError("synthetic storage unavailable")
                        return actual_write(path,value)
                    with patch("mochi.core.atomic_json_write",side_effect=fail_classic_memory):
                        classic_say("Remember I keep a red marble in the jar.","couldn't save that note")
                    assert len(attempts)==1
                    assert page.evaluate("JSON.parse(localStorage.getItem('mochi_chat')).session")==classic_sid
                    assert not any("red marble" in r["content"] for r in app.runtime.memory.records_for_agent("mochi-local"))
                    classic_say("Remember I keep a red marble in the jar.","remember")
                    assert sum("red marble" in r["content"] for r in app.runtime.memory.records_for_agent("mochi-local"))==1
                    classic_say("Forget that","red marble")
                    with patch("mochi.application.atomic_json_write",side_effect=fail_forget):
                        with page.expect_response(lambda r:r.url==url+"/chat" and r.status==503) as classic_failed:
                            page.locator("#clear").click()
                        expect(page.locator("#log .msg.mochi").last).to_contain_text("saved copy is still present")
                    assert classic_failed.value.request.post_data_json["session_id"]==classic_sid
                    assert page.evaluate("JSON.parse(localStorage.getItem('mochi_chat')).session")==classic_sid
                    with page.expect_response(lambda r:r.url==url+"/chat" and r.status==200) as classic_retry:
                        page.locator("#clear").click()
                    assert classic_retry.value.request.post_data_json["session_id"]==classic_sid
                    page.wait_for_function("JSON.parse(localStorage.getItem('mochi_chat')).session===null")
                    assert classic_sid not in json.loads(app._session_path.read_text(encoding="utf-8"))
                    assert adapter.calls == 0, "Operator workflow invoked the model"
                    assert not errors, errors
                    assert not unexpected, unexpected
                    print(f"PASS: Chromium {browser.version}; canonical HTML, original voice playback, memory, plan, skill review, identity, "
                          "private workspace, lineage, guided Lab, exact-hash approval, persistence, "
                          "source preservation, no foreign execution, no page errors")
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)


if __name__ == "__main__":
    main()
    from browser_document_drop import main as document_drop_main
    document_drop_main()
