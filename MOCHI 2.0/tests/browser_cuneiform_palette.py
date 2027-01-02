"""Actual browser sign lookup, font, Unicode compound copy/paste and privacy."""
import hashlib,os,sys,tempfile,threading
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
    def generate(self,**kwargs):self.calls+=1;raise AssertionError("Unexpected provider")

def main():
    with tempfile.TemporaryDirectory(prefix="cuneiform-palette-") as tmp,patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_ALLOW_LOCAL_OLLAMA":"0","MOCHI_OFFLINE_LOCK":"1"}):
        root=Path(tmp);app=MochiApplication(build_runtime(root));adapter=NoModel()
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(adapter),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        app.model_info={"provider":"local","model":"native-fixture"}
        server=HTTPServer(("127.0.0.1",0),type("Handler",(interface.InterfaceHandler,),{"application":app}))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=os.environ.get("MOCHI_TEST_CHROMIUM") or None,args=["--no-sandbox","--disable-background-networking","--proxy-server=http://127.0.0.1:9","--proxy-bypass-list=127.0.0.1;localhost","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
                page=browser.new_page(viewport={"width":1366,"height":850},permissions=["clipboard-read","clipboard-write"])
                base=f"http://127.0.0.1:{server.server_port}";external=[];errors=[];posts=[];font=[]
                page.on("pageerror",lambda err:errors.append(str(err)))
                def route(r):
                    req=r.request
                    if req.url.startswith((base+"/","data:","blob:")):
                        if req.method=="POST":posts.append((req.url,req.post_data_json))
                        if req.url==base+"/cuneiform/font":font.append(req.url)
                        r.continue_()
                    else:external.append(req.url);r.abort()
                page.route("**/*",route);page.goto(base+"/",wait_until="domcontentloaded")
                board=page.locator("#mochi-mini-desktop");form=page.locator("#chatForm")
                def snapshot():
                    return {str(f.relative_to(root)):hashlib.sha256(f.read_bytes()).hexdigest() for f in root.rglob("*") if f.is_file()}
                def open_palette():
                    page.get_by_role("button",name="Translation",exact=True).click()
                    board.get_by_text("Cuneiform sign palette",exact=True).click()
                def find(q):
                    board.get_by_label("Cuneiform sign query",exact=True).fill(q)
                    board.get_by_role("button",name="Find sign",exact=True).click()
                    expect(form).to_have_attribute("aria-busy","false",timeout=12000)
                def codepoints(value):
                    return [ord(ch) for ch in value]
                def draft():return board.get_by_label("Cuneiform draft",exact=True)
                before=snapshot()
                assert not font and not posts
                open_palette();assert not font and not posts
                find("gu2")
                expect(board.get_by_label("Cuneiform lookup status")).to_contain_text("Explicit spelling alias")
                expect(board.get_by_label("Cuneiform font status")).to_have_text("Local cuneiform font loaded.")
                assert page.evaluate("document.fonts.check('24px \"Mochi Cuneiform\"', '𒄘')")
                expect(board.get_by_label("Cuneiform matches")).to_contain_text("U+12118")
                board.get_by_role("button",name="Insert GU₂",exact=True).click()
                assert codepoints(draft().input_value())==[0x12118]
                board.get_by_role("button",name="Clear cuneiform draft",exact=True).click()
                find("o0002304")
                expect(board.get_by_label("Cuneiform matches")).to_contain_text("U+122A9 U+121B3")
                board.get_by_role("button",name="Insert |SAL.KUR|",exact=True).click()
                assert codepoints(draft().input_value())==[0x122A9,0x121B3]
                board.get_by_role("button",name="Select draft for copying",exact=True).click()
                # Trusted keyboard events on the selected draft, not a string injection.
                page.keyboard.press("Control+c")
                copied=page.evaluate("navigator.clipboard.readText()")
                assert codepoints(copied)==[0x122A9,0x121B3],repr(copied)
                query=board.get_by_label("Cuneiform sign query",exact=True)
                query.fill("");query.focus();page.keyboard.press("Control+v")
                expect(query).to_have_value(copied)
                board.get_by_role("button",name="Find sign",exact=True).click()
                expect(form).to_have_attribute("aria-busy","false",timeout=12000)
                expect(board.get_by_label("Cuneiform matches")).to_contain_text("|SAL.KUR|")
                find("an₂")
                expect(board.get_by_label("Cuneiform lookup status")).to_contain_text("No exact sign reference")
                find("PRIVATE-FIXTURE-NOT-A-SIGN")
                expect(board.get_by_label("Cuneiform matches")).to_be_empty()
                assert not any("PRIVATE-FIXTURE-NOT-A-SIGN" in x for x in page.evaluate("Object.values(sessionStorage).concat(Object.values(localStorage))"))
                assert all(url==base+"/cuneiform/sign" for url,_ in posts)
                assert len(font)==1 and adapter.calls==0 and not external and not errors
                assert snapshot()==before
                board.get_by_role("button",name="Clear cuneiform draft",exact=True).click()
                expect(draft()).to_have_value("")
                page.get_by_role("button",name="Close tool").click()
                open_palette();expect(draft()).to_have_value("")
                find("AN")
                expect(board.get_by_label("Cuneiform matches")).to_contain_text("U+1202D")
                assert len(font)==1
                # Existing typed translation unaffected by the independent palette.
                board.get_by_label("Text source language").select_option("it")
                board.get_by_label("Text target language").select_option("english")
                board.get_by_label("Text to translate").fill("Buon anno!")
                board.get_by_role("button",name="Translate text",exact=True).click()
                expect(board.get_by_label("Displayed material",exact=True)).to_contain_text("Happy New Year!")
                assert not external and not errors and adapter.calls==0
                browser.close()
                print("PASS: exact cuneiform sign lookup, local font, ordered compound glyph insert/copy/paste, no query persistence or provider calls, existing translator unchanged.")
        finally:
            server.shutdown();server.server_close()
if __name__=="__main__":main()
