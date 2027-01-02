"""Browser-only opt-in translation on the same English chat, no tool replacement."""
import json,os,sys,tempfile,threading,base64
from pathlib import Path
from http.server import HTTPServer
from unittest.mock import patch
from playwright.sync_api import expect,sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mochi.application import MochiApplication
from mochi_model import brain,interface
from run import build_runtime
class NoModel:
    def __init__(self):self.calls=0
    def generate(self,**kwargs):self.calls+=1;raise AssertionError("Unexpected model call")

def main():
    with tempfile.TemporaryDirectory(prefix="auto-translation-") as tmp,patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1"}):
        app=MochiApplication(build_runtime(Path(tmp)));adapter=NoModel()
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(adapter),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        app.model_info={"provider":"local","model":"native-fixture"}
        server=HTTPServer(("127.0.0.1",0),type("AutoTranslationHandler",(interface.InterfaceHandler,),{"application":app}))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=os.environ.get("MOCHI_TEST_CHROMIUM") or None,args=["--no-sandbox","--disable-background-networking","--proxy-server=http://127.0.0.1:9","--proxy-bypass-list=127.0.0.1;localhost","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
                page=browser.new_page(viewport={"width":1366,"height":850})
                url=f"http://127.0.0.1:{server.server_port}";errors=[];external=[];requests=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.on("request",lambda r:requests.append((r.url,r.post_data_json)) if r.method=="POST" and r.url.endswith(("/chat","/panel","/translate-display")) else None)
                def route(r):
                    if r.request.url.startswith((url+"/","data:","blob:")):r.continue_()
                    else:external.append(r.request.url);r.abort()
                page.route("**/*",route);page.goto(url+"/",wait_until="domcontentloaded")
                board=page.locator("#mochi-mini-desktop");box=page.locator("#chatInput");form=page.locator("#chatForm")
                def say(q):
                    box.fill(q);box.press("Enter");expect(form).to_have_attribute("aria-busy","false",timeout=15000)
                    return page.locator("#messages > .msg:not(.user)").last
                def calls():return [body for u,body in requests if u.endswith("/translate-display")]
                def open_translation():
                    page.get_by_role("button",name="Translation",exact=True).click()
                    return board.get_by_label("Auto-translate supported replies")
                auto=open_translation();expect(auto).not_to_be_checked()
                page.get_by_role("button",name="Close tool").click()
                expect(say("Thank you")).to_contain_text("You're welcome.")
                assert not calls()
                session=page.evaluate("localStorage.getItem('mochi-session')")
                before=app.runtime.memory.records_for_agent("mochi-local")
                auto=open_translation();auto.check()
                expect(board).to_contain_text("Automatic Italian preview is on")
                page.get_by_role("button",name="Close tool").click()
                page.get_by_role("button",name="Dictionary",exact=True).click()
                board.get_by_label("Word or term").fill("apple");board.get_by_role("button",name="Look up").click()
                expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("apple")
                assert not calls()
                reply=say("Thank you")
                expect(reply).to_contain_text("You're welcome.")
                expect(board.get_by_label("Automatic translation preview")).to_contain_text("Prego.")
                assert reply.inner_text()=="You're welcome."
                assert calls()==[{"text":"You're welcome.","target":"italian"}],calls()
                expect(board.get_by_label("Word or term")).to_have_value("apple")
                expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("apple")
                if shot:=os.environ.get("MOCHI_AUTO_SCREENSHOT"):page.screenshot(path=shot)
                # Deterministic worked reasoning is unchanged, not translated,
                # and the previous preview is removed.
                expect(say("What is 19 plus 2?")).to_contain_text("21")
                expect(board.get_by_label("Automatic translation preview")).to_be_hidden()
                assert len(calls())==1
                page.get_by_role("button",name="Close tool").click()
                # Local image remains shown during ordinary translation, not
                # displaced by a result on the right.
                png=base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aN1sAAAAASUVORK5CYII=")
                form.locator('input[type="file"]').set_input_files({"name":"preview.png","mimeType":"image/png","buffer":png})
                expect(board.get_by_role("button",name="Enlarge image")).to_be_visible()
                expect(say("Thank you")).to_have_text("You're welcome.")
                expect(board.get_by_label("Automatic translation preview")).to_contain_text("Prego.")
                expect(board.get_by_role("button",name="Enlarge image")).to_be_visible()
                # Unsupported ordinary reply: project never invents a translation.
                page.get_by_role("button",name="Close mini desktop").click()
                unsupported=say("I feel frustrated today.")
                assert unsupported.inner_text()
                expect(board.get_by_label("Automatic translation preview")).to_contain_text("preview unavailable")
                assert "preview unavailable" not in unsupported.inner_text()
                assert len(calls())==3,calls()
                auto=open_translation()
                board.get_by_label("Translation language").select_option("latin")
                expect(auto).to_be_checked()
                expect(board.get_by_label("Automatic translation preview")).to_be_hidden()
                expect(say("Thank you")).to_have_text("You're welcome.")
                expect(board.get_by_label("Automatic translation preview")).to_contain_text("Latin · preview unavailable")
                assert calls()[-1]=={"text":"You're welcome.","target":"latin"}
                # Preference survives a refresh without another backend save.
                saved=page.evaluate("JSON.parse(localStorage.getItem('mochi_display_translation'))")
                assert saved=={"target":"latin","enabled":True}
                page.reload(wait_until="domcontentloaded")
                auto=open_translation();expect(auto).to_be_checked()
                expect(board.get_by_label("Translation language")).to_have_value("latin")
                # Sumerian sentence coverage is unavailable; selecting it
                # explicitly disables auto rather than guessing.
                board.get_by_label("Translation language").select_option("sumerian")
                expect(auto).to_be_disabled();expect(auto).not_to_be_checked()
                expect(board).to_contain_text("Automatic Sumerian sentence translation is unavailable")
                n=len(calls());page.get_by_role("button",name="Close tool").click()
                expect(say("Thank you")).to_contain_text("You're welcome.")
                assert len(calls())==n
                auto=open_translation();board.get_by_label("Translation language").select_option("italian")
                expect(auto).to_be_checked()
                # Switching the opt-in off during a held display request
                # cannot publish stale translated text on completion.
                held=[]
                def hold(route):held.append(route)
                page.route("**/translate-display",hold)
                box.fill("Thank you");box.press("Enter")
                expect(form).to_have_attribute("aria-busy","true")
                for _ in range(25):
                    if held:break
                    page.wait_for_timeout(40)
                assert len(held)==1
                auto.uncheck()
                held[0].continue_();page.unroute("**/translate-display",hold)
                expect(form).to_have_attribute("aria-busy","false")
                expect(board.get_by_label("Automatic translation preview")).to_be_hidden()
                n=len(calls())
                page.get_by_role("button",name="Close tool").click()
                expect(say("Thank you")).to_contain_text("You're welcome.")
                assert len(calls())==n
                expect(board.get_by_label("Automatic translation preview")).to_be_hidden()
                assert session==page.evaluate("localStorage.getItem('mochi-session')")
                assert app.runtime.memory.records_for_agent("mochi-local")==before
                assert "Prego." not in page.locator("#messages").inner_text()
                assert adapter.calls==0
                # Broader Italian is separate opt-in, session-only, and must
                # reach the existing same-origin translation button (not chat).
                english=say("I feel frustrated today.").inner_text()
                assert english and not calls()[-1].get("local_model")
                auto=open_translation()
                fluent=board.get_by_label("Use selected local model for broader Italian")
                expect(fluent).not_to_be_checked()
                local_calls=[]
                italian="Capisco che ti senti frustrato. Possiamo concentrarci prima su un solo aspetto gestibile. Qual è il principale ostacolo?"
                def local_provider(path,body=None,timeout=2):
                    local_calls.append((path,body))
                    if path=="/api/tags":return {"models":[{"name":"local-fixture:4b","size":1000}]}
                    if path=="/api/chat":
                        assert json.loads(body["messages"][1]["content"])=={"source":english}
                        assert len(body["messages"])==2
                        return {"done_reason":"stop","message":{"content":json.dumps({"translation":italian})}}
                    raise AssertionError(path)
                with patch.dict(os.environ,{"MOCHI_ALLOW_LOCAL_OLLAMA":"1"}),patch.object(brain,"_call",side_effect=local_provider):
                    app._adapters["mochi-local"].choice=("local","local-fixture:4b")
                    fluent.check()
                    board.get_by_role("button",name="Translate latest reply").click()
                    expect(board.get_by_label("Displayed material",exact=True)).to_contain_text(italian)
                    expect(board).to_contain_text("unverified local model draft")
                    expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("Original English: "+english)
                    assert calls()[-1]=={"text":english,"target":"italian","local_model":True}
                    assert [item[0] for item in local_calls]==["/api/tags","/api/chat"]
                    assert page.locator("#messages > .msg:not(.user)").last.inner_text()==english
                    # Turning it off removes the provider path. An unsupported
                    # native phrase again returns unavailable without generation.
                    fluent.uncheck()
                    board.get_by_role("button",name="Translate latest reply").click()
                    expect(board.get_by_label("Tool controls")).to_contain_text("outside the verified translation coverage")
                    assert len(local_calls)==2
                    assert calls()[-1]=={"text":english,"target":"italian"}
                    # The manual verified button still accepts a prior short
                    # reasoning reply, but never forwards that artifact to the
                    # optional provider, even with broader Italian enabled.
                    fluent.check()
                    expect(say("What is 19 plus 2?")).to_contain_text("21")
                    board.get_by_role("button",name="Translate latest reply").click()
                    expect(board.get_by_label("Tool controls")).to_contain_text("outside the verified translation coverage")
                    assert calls()[-1]["target"]=="italian" and "local_model" not in calls()[-1]
                    assert len(local_calls)==2
                    # An ordinary chat fixture exercises the automatic UI
                    # projection independently of the conversation model.
                    auto.check()
                    # Real talk.respond always attaches the boolean receipt.
                    # This mock now represents an explicitly ordinary reply.
                    with patch("mochi_model.talk.respond",return_value={"text":english,"session_id":session,"private_turn":False}):
                        expect(say("Please provide an ordinary reply.")).to_have_text(english)
                        expect(board.get_by_label("Automatic translation preview")).to_contain_text(italian)
                        expect(board.get_by_label("Automatic translation preview")).to_contain_text("unverified local model draft")
                    assert calls()[-1]=={"text":english,"target":"italian","local_model":True}
                    assert [item[0] for item in local_calls]==["/api/tags","/api/chat"]*2
                    # Missing privacy metadata is not an ordinary receipt:
                    # show the source, never forward to a provider or cache.
                    before_unknown=len(calls())
                    marker="unconfirmed-receipt-canary"
                    with patch("mochi_model.talk.respond",return_value={"text":english,"session_id":session}):
                        expect(say(marker)).to_have_text(english)
                        expect(board.get_by_label("Automatic translation preview")).to_be_hidden()
                    assert len(calls())==before_unknown and len(local_calls)==4
                    assert marker not in page.evaluate("JSON.stringify({session:{...sessionStorage},local:{...localStorage}})")
                    # All four languages are explicit. Selecting English
                    # restores the exact source and never calls translation.
                    before_english=len(calls())
                    select=board.get_by_label("Translation language")
                    assert select.locator("option").all_text_contents()==["English","Italian","Latin","Sumerian"]
                    select.select_option("english")
                    expect(auto).to_be_disabled();expect(auto).not_to_be_checked()
                    expect(board.get_by_label("Automatic translation preview")).to_be_hidden()
                    expect(board.get_by_label("Displayed material",exact=True)).to_have_text(english)
                    board.get_by_role("button",name="Translate latest reply").click()
                    assert len(calls())==before_english
                    assert len(local_calls)==4
                    select.select_option("latin")
                    expect(auto).to_be_checked();expect(fluent).to_be_disabled()
                    select.select_option("sumerian")
                    expect(auto).not_to_be_checked();expect(auto).to_be_disabled()
                    select.select_option("english")
                    board.get_by_label("Text to translate").fill("Ci siamo ? Buon anno !")
                    board.get_by_role("button",name="Translate text").click()
                    expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("Are we all set? Happy New Year!")
                    expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("Are we there yet? Happy New Year!")
                    assert calls()[-1]=={"text":"Ci siamo ? Buon anno !","target":"english","source":"it"}
                    assert len(local_calls)==4
                    source_language=board.get_by_label("Text source language")
                    target_language=board.get_by_label("Text target language")
                    expect(source_language).to_have_value("it")
                    expect(target_language).to_have_value("english")
                    assert source_language.locator("option").all_text_contents()==["Italian","Latin","Sumerian","English"]
                    assert target_language.locator("option").all_text_contents()==["English","Italian","Latin","Sumerian"]
                    typed_model=board.get_by_label("Use selected local model for typed English/Italian")
                    specialist=board.get_by_label("Use installed offline Italian specialist (experimental draft)")
                    expect(specialist).to_be_hidden()
                    # The default source package exposes no unusable
                    # specialist checkbox. Simulate locally verified asset
                    # availability, not a real installer or network call.
                    with patch("mochi_model.italian_mt.available",return_value={"en-it":True,"it-en":True}):
                        page.get_by_role("button",name="Close tool").click()
                        auto=open_translation()
                        expect(specialist).to_be_visible()
                    specialist.check()
                    expect(typed_model).not_to_be_checked()
                    board.get_by_label("Text to translate").fill("Non ho comprato tre pere.")
                    board.get_by_role("button",name="Translate text").click()
                    expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("I didn't buy three pears.")
                    assert calls()[-1]=={"text":"Non ho comprato tre pere.","target":"english","source":"it","specialist":True}
                    board.get_by_label("Text to translate").fill("Ieri ho perso il treno.")
                    board.get_by_role("button",name="Translate text").click()
                    expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("Import the exact optional Argos")
                    with patch("mochi_model.italian_mt.translate",return_value="I missed the train yesterday.") as mt:
                        board.get_by_role("button",name="Translate text").click()
                        expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("I missed the train yesterday.")
                        expect(board).to_contain_text("experimental specialist draft")
                        mt.assert_called_once()
                    assert len(local_calls)==4
                    typed_model.check()
                    expect(specialist).not_to_be_checked()
                    source_language.select_option("la")
                    expect(typed_model).to_be_disabled();expect(specialist).to_be_hidden()
                    board.get_by_label("Text to translate").fill("Puella librum legit. Quid agis?")
                    board.get_by_role("button",name="Translate text").click()
                    expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("The girl reads the book. How are you?")
                    assert calls()[-1]=={"text":"Puella librum legit. Quid agis?","target":"english","source":"la"}
                    target_language.select_option("italian")
                    board.get_by_label("Text to translate").fill("Puellae libros legunt.")
                    board.get_by_role("button",name="Translate text").click()
                    expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("Le ragazze leggono i libri.")
                    assert calls()[-1]=={"text":"Puellae libros legunt.","target":"italian","source":"la"}
                    source_language.select_option("it");target_language.select_option("latin")
                    board.get_by_label("Text to translate").fill("La ragazza legge il libro.")
                    board.get_by_role("button",name="Translate text").click()
                    expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("Puella librum legit.")
                    assert calls()[-1]=={"text":"La ragazza legge il libro.","target":"latin","source":"it"}
                    target_language.select_option("sumerian")
                    board.get_by_label("Text to translate").fill("acqua")
                    board.get_by_role("button",name="Translate text").click()
                    expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("water → acqua")
                    expect(board).to_contain_text("lexical reference only")
                    source_language.select_option("sux");target_language.select_option("latin")
                    board.get_by_label("Text to translate").fill("e2")
                    board.get_by_role("button",name="Translate text").click()
                    expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("Possible lexical matches (not a contextual translation)")
                    expect(board).to_contain_text("lexical reference only")
                    for reading in ("house → domus","water → aqua","leave (no mapped Latin guide word)","dry (no mapped Latin guide word)"):
                        expect(board.get_by_label("Displayed material",exact=True)).to_contain_text(reading)
                    assert calls()[-1]=={"text":"e2","target":"latin","source":"sux"}
                    board.get_by_label("Text to translate").fill("lugal ninda")
                    board.get_by_role("button",name="Translate text").click()
                    expect(board.get_by_label("Tool controls")).to_contain_text("Translation unavailable for this text")
                    source_language.select_option("en");target_language.select_option("english")
                    board.get_by_label("Text to translate").fill("Hello.")
                    board.get_by_role("button",name="Translate text").click()
                    expect(board.get_by_label("Displayed material",exact=True)).to_have_text("Hello.")
                    select.select_option("sumerian")
                    expect(source_language).to_have_value("en")
                    expect(target_language).to_have_value("english")
                    target_language.select_option("sumerian")
                    board.get_by_label("Text to translate").fill("bread")
                    board.get_by_role("button",name="Translate text").click()
                    expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("ninda")
                    expect(board).to_contain_text("lexical reference only")
                    assert len(local_calls)==4
                    app._adapters["mochi-local"].choice=None
                assert app.runtime.memory.records_for_agent("mochi-local")==before
                assert adapter.calls==0
                assert not errors,errors
                assert not external,external
                browser.close()
                print(f"PASS: default off; opted-in verified Italian, protected desk/image; unsupported and Sumerian handling; persisted preference; {len(calls())} explicit local display-only calls, mocked local provider only when opted in, no memory writes.")
        finally:server.shutdown();server.server_close()
if __name__=="__main__":main()
