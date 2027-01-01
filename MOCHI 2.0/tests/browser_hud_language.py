"""Real browser regression: Italian HUD labels never translate command payloads or source data."""
import os, sys, tempfile, threading
from pathlib import Path
from http.server import HTTPServer
from unittest.mock import patch
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mochi.application import MochiApplication
from mochi_model import brain,interface
from run import build_runtime

class NoModel:
    def generate(self,**kwargs):
        raise AssertionError("HUD language and local dictionary must not call a model")

def main():
    with tempfile.TemporaryDirectory(prefix="hud-language-") as tmp,patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"0"}):
        app=MochiApplication(build_runtime(Path(tmp)))
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        app.model_info={"provider":"local","model":"native-fixture"}
        server=HTTPServer(("127.0.0.1",0),type("HudLanguageHandler",(interface.InterfaceHandler,),{"application":app}))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=os.environ.get("MOCHI_TEST_CHROMIUM") or None,args=["--no-sandbox","--disable-background-networking","--proxy-server=http://127.0.0.1:9","--proxy-bypass-list=127.0.0.1;localhost","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
                page=browser.new_page(viewport={"width":1366,"height":850});url=f"http://127.0.0.1:{server.server_port}";errors=[];external=[];posts=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.on("request",lambda r:posts.append((r.url,r.post_data_json)) if r.method=="POST" and r.url.endswith(("/panel","/chat")) else None)
                def route(r):
                    if r.request.url.startswith((url+"/","data:","blob:")):r.continue_()
                    else:external.append(r.request.url);r.abort()
                page.route("**/*",route);page.goto(url+"/",wait_until="domcontentloaded")
                page.evaluate("""()=>{window.hudEvents=[];window.addEventListener('mochi-hud-language',event=>hudEvents.push(event.detail.language));}""")
                panel=page.locator("#settingsPanel")
                settings=page.locator("#settingsButton");settings.click()
                expect(settings).to_have_attribute("aria-label","Settings")
                language=page.locator("#mochiHudLanguage")
                expect(language).to_have_value("en")
                expect(language).to_have_attribute("aria-label","Interface language")
                assert language.locator("option").all_text_contents()==["English","Italiano"]
                language.select_option("it")
                expect(settings).to_have_attribute("aria-label","Impostazioni")
                expect(language).to_have_attribute("aria-label","Lingua dell’interfaccia")
                expect(panel.locator("h2")).to_have_text("Impostazioni")
                assert page.evaluate("window.hudEvents")==["it"]
                assert page.evaluate("localStorage.getItem('mochi_hud_language')")=="it"
                expect(page.locator("#chatInput")).to_have_attribute("aria-label","Scrivi a Mochi")
                expect(page.locator("#chatInput")).to_have_attribute("placeholder","Scrivi qualcosa a Mochi…")
                expect(page.get_by_role("button",name="Invia",exact=True)).to_be_visible()
                expect(page.locator(".mochi-control-rail h2")).to_have_text("Controlli di MOCHI")
                tabs=panel.get_by_role("tab")
                assert tabs.all_text_contents()==["Aspetto","Meteo","Connessioni","Personalità"]
                identifiers=[t.get_attribute("aria-controls") for t in tabs.all()]
                tabs.first.focus();tabs.first.press("End")
                expect(tabs.last).to_have_attribute("aria-selected","true")
                tabs.last.press("ArrowRight");expect(tabs.first).to_have_attribute("aria-selected","true")
                tabs.first.press("ArrowLeft");expect(tabs.last).to_have_attribute("aria-selected","true")
                tabs.last.press("Home");expect(tabs.first).to_have_attribute("aria-selected","true")
                # All four tab IDs and connector actions remain unchanged.
                assert [t.get_attribute("aria-controls") for t in tabs.all()]==identifiers
                panel.get_by_role("tab",name="Connessioni").click()
                expect(panel.get_by_role("button",name="Installa Ollama")).to_be_visible()
                expect(panel.get_by_role("button",name="Abilita chiave API cloud",exact=True)).to_be_disabled()
                expect(panel.get_by_role("button",name="Guida all’accesso cloud",exact=True)).to_be_disabled()
                expect(panel.locator("#mochi-cloud-auth-status")).to_contain_text("disabilitati in questa sessione offline")
                settings.click();expect(panel).to_be_hidden()
                page.get_by_role("button",name="Dizionario",exact=True).click()
                board=page.locator("#mochi-mini-desktop")
                expect(board.get_by_role("heading",name="Dizionario")).to_be_visible()
                board.get_by_label("Parola o termine").fill("apple")
                board.get_by_role("button",name="Cerca",exact=True).click()
                expect(board.get_by_label("Materiale mostrato",exact=True)).to_contain_text("apple",ignore_case=True)
                assert any(body and body.get("prompt")=="Define apple" for _,body in posts),posts
                expect(board.get_by_label("Stato connessione: Dizionario")).to_have_attribute("data-signal","green")
                board.get_by_role("button",name="Chiudi strumento").click()
                page.get_by_role("button",name="Disponibilità",exact=True).click()
                expect(board.get_by_role("button",name="Aggiorna disponibilità")).to_be_visible()
                expect(board.get_by_label("Stato connessione: Disponibilità")).to_have_attribute("data-signal","green")
                board.get_by_role("button",name="Chiudi strumento").click()
                page.get_by_role("button",name="Impostazioni vocali",exact=True).click()
                expect(board.get_by_label("Motore vocale",exact=True)).to_be_visible()
                board.get_by_label("Motore vocale",exact=True).select_option("formant")
                expect(board.get_by_role("button",name="Anteprima vocale")).to_be_visible()
                board.get_by_role("button",name="Chiudi strumento").click()
                # Existing entered text and unmarked content are never changed,
                # even when an exact label match would be translatable.
                page.locator("#chatInput").fill("Remember that Settings")
                page.evaluate("""()=>{const message=document.createElement('div');message.className='msg';message.textContent='Settings';document.querySelector('#messages').appendChild(message);}""")
                settings.click();language.select_option("en")
                expect(page.locator("#chatInput")).to_have_value("Remember that Settings")
                expect(page.locator("#messages > .msg").last).to_have_text("Settings")
                expect(settings).to_have_attribute("aria-label","Settings")
                expect(page.get_by_role("button",name="Dictionary",exact=True)).to_be_visible()
                assert page.evaluate("window.hudEvents")==["it","en"]
                language.select_option("it")
                page.reload(wait_until="domcontentloaded")
                expect(page.locator("#settingsButton")).to_have_attribute("aria-label","Impostazioni")
                expect(page.get_by_role("button",name="Dizionario",exact=True)).to_be_visible()
                page.locator("#settingsButton").click()
                expect(page.locator("#mochiHudLanguage")).to_have_value("it")
                page.evaluate("localStorage.setItem('mochi_hud_language','unsupported')")
                page.reload(wait_until="domcontentloaded")
                expect(page.locator("#settingsButton")).to_have_attribute("aria-label","Settings")
                assert not errors,errors
                assert not external,external
                browser.close()
                print("PASS: English/Italian persistent HUD, four-tab keyboard navigation, accessible labels, functional local commands and voice controls, unchanged user/source text, no external/model calls.")
        finally:server.shutdown();server.server_close()

if __name__=="__main__":main()
