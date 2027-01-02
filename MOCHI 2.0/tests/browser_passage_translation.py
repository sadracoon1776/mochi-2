"""Actual Chromium selected-passage preview, no provider or persistence."""
import os,sys,tempfile,threading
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
    def generate(self,**kwargs):self.calls+=1;raise AssertionError("unexpected provider")
def main():
    with tempfile.TemporaryDirectory(prefix="mini-desktop-") as tmp,patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_ALLOW_LOCAL_OLLAMA":"0","MOCHI_OFFLINE_LOCK":"1"}):
        data=Path(tmp);app=MochiApplication(build_runtime(data));adapter=NoModel()
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(adapter),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        app.model_info={"provider":"local","model":"native-fixture"}
        server=HTTPServer(("127.0.0.1",0),type("FriendlyHandler",(interface.InterfaceHandler,),{"application":app}))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=os.environ.get("MOCHI_TEST_CHROMIUM") or None,args=["--no-sandbox","--disable-background-networking","--proxy-server=http://127.0.0.1:9","--proxy-bypass-list=127.0.0.1;localhost","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
                page=browser.new_page(viewport={"width":1366,"height":850});url=f"http://127.0.0.1:{server.server_port}";errors=[];external=[];uploads=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.on("request",lambda req:uploads.append(req.url) if req.method=="POST" and req.url.endswith("/document") else None)
                def route(r):
                    if r.request.url.startswith((url+"/","data:","blob:")):r.continue_()
                    else:external.append(r.request.url);r.abort()
                page.route("**/*",route);page.goto(url+"/",wait_until="domcontentloaded")
                board=page.locator("#mochi-mini-desktop");expect(board).to_be_hidden()
                expect(page.locator("#chatForm")).to_have_count(1)
                expect(page.locator(".mochi-control-rail")).to_be_visible()

                requests=[]
                page.on("request",lambda req:requests.append(req.post_data_json) if req.method=="POST" and req.url.endswith("/translate-passage") else None)
                def select_text(locator,limit=None):
                    return locator.evaluate("""(node,limit)=>{
                        const text=node.firstChild; const range=document.createRange();
                        range.selectNodeContents(node);
                        if(limit!==null&&text.nodeType===Node.TEXT_NODE)range.setEnd(text,Math.min(limit,text.length));
                        const selection=getSelection();selection.removeAllRanges();selection.addRange(range);
                        return selection.toString();
                    }""",limit)
                def open_translation():
                    page.get_by_role("button",name="Translation",exact=True).click()
                    board.get_by_text("Passage translation",exact=True).click()
                def draft():
                    return board.get_by_label("Passage excerpt",exact=True)
                def start(source,target):
                    board.get_by_label("Passage source language",exact=True).select_option(source)
                    board.get_by_label("Passage target language",exact=True).select_option(target)
                    board.get_by_role("button",name="Translate passage",exact=True).click()
                    expect(page.locator("#chatForm")).to_have_attribute("aria-busy","false",timeout=12000)
                result=board.get_by_label("Displayed material",exact=True)
                # Existing verified book reader; selection is copied only into
                # an explicit draft and never sent until both languages chosen.
                page.get_by_role("button",name="Academy",exact=True).click()
                lib=page.get_by_label("Local library reference")
                lib.select_option(label="On Liberty")
                board.get_by_role("button",name="Open selected",exact=True).click()
                expect(result).to_contain_text("John Stuart Mill",timeout=12000)
                pre=result.locator(".desktop-text").first
                chosen=select_text(pre,30)
                assert chosen.strip()
                board.get_by_role("button",name="Translate selected passage",exact=True).click()
                expect(draft()).to_have_value(chosen)
                assert not requests
                board.get_by_role("button",name="Translate passage",exact=True).click()
                expect(board.get_by_label("Passage translation status")).to_contain_text("Choose both passage languages")
                assert not requests
                start("en","italian")
                expect(result.locator(".mochi-passage-unit .desktop-text").first).to_have_text(chosen)
                assert requests[-1]=={"text":chosen,"source":"en","target":"italian"}
                # Partial result with a negated unsupported unit and exact
                # retained original. No misleading full translation label.
                source="Hello!\n\nThe girl does not read the book. Thank you."
                draft().fill(source)
                start("en","italian")
                units=result.locator(".mochi-passage-unit")
                expect(units).to_have_count(3)
                assert [units.nth(i).get_attribute("data-passage-status") for i in range(3)]==["meaning_preserved","unavailable","meaning_preserved"]
                expect(units.nth(0)).to_contain_text("Ciao!")
                expect(units.nth(1)).to_contain_text("does not")
                expect(units.nth(1)).not_to_contain_text("La ragazza")
                expect(units.nth(2)).to_contain_text("Grazie.")
                assert "".join(units.nth(i).locator(".desktop-text").text_content() for i in range(3))==source
                draft().fill("Ci siamo?\n\nBuon anno!")
                start("it","english")
                units=result.locator(".mochi-passage-unit")
                expect(units).to_have_count(2)
                expect(units.first).to_have_attribute("data-passage-status","unavailable")
                expect(units.first).to_contain_text("Are we all set?")
                expect(units.first).to_contain_text("Are we there yet?")
                expect(units.last).to_have_attribute("data-passage-status","meaning_preserved")
                expect(units.last).to_contain_text("Happy New Year!")
                draft().fill("e2\n\nlugal ninda")
                start("sux","latin")
                expect(result.locator(".mochi-passage-unit").first).to_contain_text("Glossary only · not a translation")
                expect(result.locator(".mochi-passage-unit").first).to_contain_text("house → domus")
                expect(result.locator(".mochi-passage-unit").last).to_have_attribute("data-passage-status","unavailable")
                draft().fill("Hello! API\nkey = fixture-secret.")
                start("en","italian")
                expect(result).to_contain_text("Protected text was not translated or saved.")
                expect(result).not_to_contain_text("fixture-secret")
                # Uploaded document is retrieved through the existing local
                # search path, then the selected excerpt uses the same draft.
                page.get_by_role("button",name="Close tool").click()
                page.locator('#chatForm input[type="file"]').set_input_files({"name":"passage-demo.txt","mimeType":"text/plain","buffer":b"Hello! The amber lantern is in the garden shed. Thank you."})
                expect(page.locator("#messages")).to_contain_text("I added passage-demo.txt")
                box=page.locator("#chatInput");box.fill("Search documents: amber lantern");box.press("Enter")
                expect(page.locator("#chatForm")).to_have_attribute("aria-busy","false",timeout=12000)
                latest=page.locator("#messages > .msg:not(.user)").last
                expect(latest).to_contain_text("garden shed")
                reference=latest.locator("span").first
                doc_selection=select_text(reference)
                count=len(requests)
                latest.get_by_role("button",name="Translate selected passage",exact=True).click()
                expect(draft()).to_have_value(doc_selection)
                assert len(requests)==count
                before={str(p.relative_to(data)):p.read_bytes() for p in data.rglob("*") if p.is_file()}
                start("en","latin")
                after={str(p.relative_to(data)):p.read_bytes() for p in data.rglob("*") if p.is_file()}
                assert before==after
                assert requests[-1]=={"text":doc_selection,"source":"en","target":"latin"}
                # Native Infinity Chess execution from the ordinary chat
                # entry: an exact title miss reroutes, then a verified
                # document heading is shown without provider or new memory.
                page.get_by_role("button",name="Close tool").click()
                for query, expected in (
                    ("Find chapter 4 of Ancient rhetoric & poetic", "THE TEACHING OF RHETORIC"),
                    ("Find chapter 4 of Ancient rhetoric and poetic — Charles Sears Baldwin (1924)", "THE TEACHING OF RHETORIC"),
                    ("Find chapter 4 of master textbook", "Communication, collaboration and teaching others"),
                    ("Find chapter 999 of rhetoric", "unavailable"),
                ):
                    box.fill(query);box.press("Enter")
                    expect(page.locator("#chatForm")).to_have_attribute("aria-busy","false",timeout=12000)
                    latest=page.locator("#messages > .msg:not(.user)").last
                    expect(latest).to_contain_text(expected)
                    expect(latest).to_contain_text("Infinity Chess:")
                assert not errors,errors
                assert not external,external
                assert adapter.calls==0
                if screenshot:=os.environ.get("MOCHI_PASSAGE_SCREENSHOT"):
                    page.screenshot(path=screenshot)
                browser.close()
        finally:
            server.shutdown();server.server_close()
    print("PASS: actual book and document selections; explicit source/target; mixed passage preview, lexical-only and protected text; zero model, external request or translation write.")
if __name__=="__main__":main()
