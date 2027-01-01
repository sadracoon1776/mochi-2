"""Offline real-browser drop/picker smoke; no web source fetch, no model."""
import os
import tempfile
import threading
from pathlib import Path
from http.server import HTTPServer
from unittest.mock import patch
from playwright.sync_api import sync_playwright, expect
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from run import build_runtime
from mochi.application import MochiApplication
from mochi_model import brain, interface, documents

class NoModel:
    def generate(self,**kwargs):
        raise AssertionError("Document intake must not invoke a model")

def main():
    with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"0"}):
        app=MochiApplication(build_runtime(Path(tmp)))
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        app.model_info={"provider":"local","model":"native-test"}
        server=HTTPServer(("127.0.0.1",0),type("Handler",(interface.InterfaceHandler,),{"application":app}))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                launch={"headless":True,"args":["--no-sandbox","--disable-background-networking","--proxy-server=http://127.0.0.1:9","--proxy-bypass-list=127.0.0.1;localhost","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"]}
                if binary:=os.environ.get("MOCHI_TEST_CHROMIUM"):launch["executable_path"]=binary
                browser=p.chromium.launch(**launch)
                page=browser.new_page(viewport={"width":1280,"height":850})
                url=f"http://127.0.0.1:{server.server_port}"
                unwanted=[];errors=[];uploads=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.on("request",lambda req:uploads.append(req.url) if req.method=="POST" and req.url.endswith("/document") else None)
                def route(r):
                    if r.request.url.startswith((url+"/","data:","blob:")):r.continue_()
                    else:unwanted.append(r.request.url);r.abort()
                page.route("**/*",route)
                page.goto(url+"/",wait_until="domcontentloaded")
                expect(page.locator("#chatInput")).to_be_visible()
                # Wait for the actual server bridge (not the standalone HTML).
                expect(page.locator('button[aria-label="Add or drop a document into chat"]')).to_be_visible()
                raw="<html><body><p>The amber lantern is inside the wooden box. The wooden box is inside the garden shed.</p><script>window.BAD=true;fetch('https://example.invalid')</script><div hidden>HIDDEN_PAYLOAD</div><a href='https://example.invalid'>Visible reference</a></body></html>"
                def drop(files=None,link=None,selector=".chat"):
                    data={"files":files or [],"link":link,"selector":selector}
                    page.evaluate("""({files,link,selector})=>{const dt=new DataTransfer();for(const f of files)dt.items.add(new File([f.text],f.name,{type:f.type||'text/html'}));if(link)dt.setData('text/uri-list',link);const el=document.querySelector(selector);for(const t of ['dragover','drop'])el.dispatchEvent(new DragEvent(t,{dataTransfer:dt,bubbles:true,cancelable:true}));}""",data)
                drop([{"name":"learning.html","text":raw}])
                expect(page.locator("#messages")).to_contain_text("I added learning.html",timeout=12000)
                saved=documents.folder(app)/"learning.html.txt"
                text=saved.read_text()
                assert "amber lantern" in text and "Visible reference" in text
                assert "HIDDEN_PAYLOAD" not in text and "window.BAD" not in text and "example.invalid" not in text
                assert page.evaluate("window.BAD") is None
                assert len(uploads)==1
                box=page.locator("#chatInput")
                box.fill("Search documents: amber lantern"); box.press("Enter")
                expect(page.locator("#messages")).to_contain_text("garden shed",timeout=12000)
                drop(link="https://example.invalid/not-a-file")
                expect(page.locator("#mochi-mini-desktop")).to_contain_text("Shared link · not opened")
                expect(page.locator("#messages")).to_contain_text("Shared link displayed locally")
                drop([{"name":"bad.exe","text":"data"}])
                expect(page.locator("#messages")).to_contain_text("supported document")
                drop([{"name":"one.html","text":"one"},{"name":"two.html","text":"two"}])
                expect(page.locator("#messages")).to_contain_text("one document at a time")
                assert len(uploads)==1
                # Existing picker is still the same local route.
                page.locator('#chatForm input[type="file"]').set_input_files({"name":"picker.html","mimeType":"text/html","buffer":b"<p>Picker document text.</p>"})
                expect(page.locator("#messages")).to_contain_text("I added picker.html")
                assert (documents.folder(app)/"picker.html.txt").read_text()=="Picker document text."
                assert len(uploads)==2 and not unwanted and not errors,(uploads,unwanted,errors)
                browser.close()
                print("PASS: real Chromium drop, HTML sanitized, offline recall, picker preserved, external URL refused, no external requests or JS errors.")
        finally:
            server.shutdown();server.server_close()

if __name__=="__main__":main()
