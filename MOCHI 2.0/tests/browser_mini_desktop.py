"""Real offline Chromium integration for the single-chat mini desktop."""
import os,sys,tempfile,threading,base64,json
from pathlib import Path
from http.server import HTTPServer
from unittest.mock import patch
from playwright.sync_api import expect,sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mochi.application import MochiApplication
from mochi_model import brain,interface,documents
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
                page.get_by_role("button",name="Academy",exact=True).click()
                library=page.get_by_label("Local library reference");expect(library).to_be_visible()
                expect(library.locator("option")).to_have_count(30)
                library.select_option(label="From Flour to Oven: Breads, Flatbreads and Pizza")
                page.get_by_role("button",name="Open selected",exact=True).click()
                expect(board).to_contain_text("From Flour to Oven",timeout=12000)
                expect(board).to_be_visible()
                bounds=board.bounding_box();stage=page.locator("#stage").bounding_box()
                assert bounds["x"]>=stage["x"]+stage["width"] and bounds["width"]>=330 and bounds["height"]>=790,(bounds,stage)
                page.get_by_role("button",name="Close tool").click()
                box=page.locator("#chatInput")
                def say(text):
                    box.fill(text);box.press("Enter")
                    expect(page.locator("#chatForm")).to_have_attribute("aria-busy","false",timeout=12000)
                say("give me a recipe of bread")
                expect(board).to_contain_text("Local recipe");expect(board).to_contain_text("500 g")
                expect(page.locator("#messages")).to_contain_text("Displayed on the mini desktop")
                if screenshot:=os.environ.get("MOCHI_UI_SCREENSHOT"):
                    page.screenshot(path=screenshot)
                say("What is 19 plus 2?")
                expect(page.locator("#messages")).to_contain_text("21")
                # A user-selected PNG is previewed locally, never sent to the model/document endpoint.
                png=base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aN1sAAAAASUVORK5CYII=")
                page.locator('#chatForm input[type="file"]').set_input_files({"name":"local-preview.png","mimeType":"image/png","buffer":png})
                expect(board.get_by_role("button",name="Enlarge image")).to_be_visible(timeout=12000)
                board.get_by_role("button",name="Enlarge image").click()
                expect(page.locator("#mochi-image-enlarged")).to_be_visible()
                page.get_by_role("button",name="Close image").click();expect(page.locator("#mochi-image-enlarged")).to_be_hidden()
                assert not uploads
                say("https://example.invalid/bread")
                expect(board).to_contain_text("Shared link · not opened");assert not external
                raw="<html><body><p>The garden book is in the cabinet.</p><script>window.BAD=true;fetch('https://example.invalid')</script></body></html>"
                page.locator('#chatForm input[type="file"]').set_input_files({"name":"fixture.html","mimeType":"text/html","buffer":raw.encode()})
                expect(board).to_contain_text("fixture.html",timeout=12000);assert page.evaluate("window.BAD") is None
                assert len(uploads)==1
                saved=documents.folder(app)/"fixture.html.txt";assert "garden book" in saved.read_text() and "window.BAD" not in saved.read_text()
                page.get_by_role("button",name="Dictionary",exact=True).click()
                page.get_by_label("Word or term").fill("apple");page.get_by_role("button",name="Look up").click()
                expect(page.locator("#messages")).to_contain_text("apple",timeout=12000)
                page.get_by_role("button",name="Close tool").click()
                # Display translation is explicit, same-origin and does not
                # rewrite, speak, or persist a second version of the chat.
                say("Thank you")
                expect(page.locator("#messages")).to_contain_text("You're welcome.")
                page.get_by_role("button",name="Translation",exact=True).click()
                page.get_by_label("Translation language").select_option("italian")
                page.get_by_role("button",name="Translate latest reply").click()
                expect(board).to_contain_text("Prego.",timeout=12000)
                expect(board).to_contain_text("Original English: You're welcome.")
                expect(page.locator("#messages")).to_contain_text("You're welcome.")
                page.get_by_label("Translation language").select_option("sumerian")
                page.get_by_role("button",name="Translate latest reply").click()
                expect(page.get_by_label("Tool controls")).to_contain_text("outside the verified translation coverage")
                denied=page.request.post(url+"/translate-display",data={"text":"Thank you.","target":"italian"})
                assert denied.status==403
                page.get_by_role("button",name="Close tool").click()
                page.get_by_role("button",name="Readiness",exact=True).click()
                expect(page.get_by_label("Tool controls")).to_contain_text("Foreground runtime:")
                expect(page.get_by_role("button",name="Quit Mochi",exact=True)).to_have_count(0)
                page.get_by_role("button",name="Close tool").click()
                page.set_viewport_size({"width":900,"height":750})
                expect(page.locator(".mochi-control-rail")).to_be_hidden()
                expect(page.locator(".mochi-mobile-tools")).to_be_visible()
                expect(page.locator("#chatForm")).to_have_count(1)
                assert not errors,errors
                assert not external,external
                assert adapter.calls==0
                browser.close()
        finally:
            server.shutdown();server.server_close()
    print("Mini desktop browser integration passed: library, full recipe, local image enlarge, links, inert file upload, dictionary, responsive single chat; zero model calls.")
if __name__=="__main__":main()
