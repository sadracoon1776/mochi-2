"""Real Chromium HUD-language event, Italian primary reply and explicit voice locale."""
import io
import os
import sys
import tempfile
import threading
import wave
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect,sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mochi.application import MochiApplication
from mochi_model import brain,formant,interface,neural_voice
from run import build_runtime


class NoModel:
    def generate(self,**kwargs):raise AssertionError("Unexpected conversational model call")


def fixture_wav():
    stream=io.BytesIO()
    with wave.open(stream,"wb") as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(22050);wav.writeframes(b"\x00\x01"*2048)
    return stream.getvalue()


def main():
    with tempfile.TemporaryDirectory(prefix="italian-voice-ui-") as tmp,patch.dict(os.environ,
        {"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_OLLAMA_MODEL":""}),        patch.object(neural_voice,"synthesize",return_value=fixture_wav()) as synth,        patch.object(formant,"synthesize",return_value=fixture_wav()) as original:
        app=MochiApplication(build_runtime(Path(tmp)))
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),
                          consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        app.model_info={"provider":"local","model":"italian-voice-fixture"}
        server=HTTPServer(("127.0.0.1",0),type("VoiceHandler",(interface.InterfaceHandler,),{"application":app}))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=os.environ.get("MOCHI_TEST_CHROMIUM") or None,
                    args=["--no-sandbox","--enable-unsafe-swiftshader","--disable-background-networking","--proxy-server=http://127.0.0.1:9",
                          "--proxy-bypass-list=127.0.0.1;localhost","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
                page=browser.new_page(viewport={"width":1366,"height":850});url=f"http://127.0.0.1:{server.server_port}"
                external=[];errors=[];speech=[];spoken_responses=[]
                page.add_init_script("localStorage.setItem('mochi_aloud','on');localStorage.setItem('mochi_voice_engine','formant');")
                page.on("pageerror",lambda error:errors.append(str(error)))
                page.on("request",lambda r:speech.append(r.post_data_json) if r.method=="POST" and r.url.endswith("/speak") else None)
                page.on("response",lambda r:spoken_responses.append(r.status) if r.request.method=="POST" and r.url.endswith("/speak") else None)
                def route(r):
                    if r.request.url.startswith((url+"/","data:","blob:")):r.continue_()
                    else:external.append(r.request.url);r.abort()
                page.route("**/*",route)
                page.goto(url+"/",wait_until="domcontentloaded")
                box=page.locator("#chatInput");form=page.locator("#chatForm")
                def language(value):
                    page.evaluate("(language)=>window.dispatchEvent(new CustomEvent('mochi-hud-language',{detail:{language}}))",value)
                def say(text):
                    box.fill(text);box.press("Enter")
                    expect(form).to_have_attribute("aria-busy","false",timeout=15000)
                def wait_for_speech(total):
                    for _ in range(50):
                        # A request event can precede the server synthesis call.
                        if len(spoken_responses)>=total:break
                        page.wait_for_timeout(100)
                    assert len(speech)==total,speech
                    assert spoken_responses==[200]*total,spoken_responses
                language("it")
                say("Thank you")
                translated=page.locator("#messages > .msg[lang=it]").last
                expect(translated).to_contain_text("Prego.")
                expect(translated).to_contain_text("Traduzione locale verificata")
                translated.get_by_text("Originale inglese / Original English").click()
                expect(translated).to_contain_text("You're welcome.")
                assert page.evaluate("JSON.stringify(JSON.parse(sessionStorage.getItem('mochi-screen'))).includes(\"You're welcome.\")")
                assert not page.evaluate("JSON.stringify(JSON.parse(sessionStorage.getItem('mochi-screen'))).includes('Prego.')")
                wait_for_speech(1)
                assert speech[-1]["text"]=="Prego." and speech[-1]["engine"]=="piper" and speech[-1]["locale"]=="it"
                synth.assert_called_once()
                assert synth.call_args.kwargs["locale"]=="it"
                assert page.evaluate("localStorage.getItem('mochi_voice_engine')")=="formant"
                original.assert_not_called()
                say("I feel frustrated today.")
                expect(page.locator("#messages")).to_contain_text("Traduzione italiana non disponibile")
                page.wait_for_timeout(250);assert len(speech)==1
                language("en")
                say("Thank you")
                wait_for_speech(2)
                assert speech[-1]["text"]=="You're welcome." and speech[-1]["engine"]=="formant" and "locale" not in speech[-1]
                original.assert_called_once()
                page.get_by_role("button",name="Voice settings",exact=True).click()
                expect(page.get_by_role("button",name="Install Italian Piper voice",exact=True)).to_be_visible()
                assert not errors,errors
                assert not external,external
                browser.close()
                print("PASS: actual browser HUD language event, Italian primary text with retained English source, Italian-only Piper route, unsupported skip, English engine preserved.")
        finally:server.shutdown();server.server_close()


if __name__=="__main__":main()
