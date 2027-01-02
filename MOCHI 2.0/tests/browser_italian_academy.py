"""Actual offline Academy title selection and verified Italian section navigation."""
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
    def generate(self,**kwargs):self.calls+=1;raise AssertionError("Unexpected provider")

def main():
    with tempfile.TemporaryDirectory(prefix="italian-academy-") as tmp,patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_ALLOW_LOCAL_OLLAMA":"0","MOCHI_OFFLINE_LOCK":"1"}):
        root=Path(tmp);app=MochiApplication(build_runtime(root));adapter=NoModel()
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(adapter),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        app.model_info={"provider":"local","model":"native-fixture"}
        server=HTTPServer(("127.0.0.1",0),type("Handler",(interface.InterfaceHandler,),{"application":app}))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=os.environ.get("MOCHI_TEST_CHROMIUM") or None,args=["--no-sandbox","--disable-background-networking","--proxy-server=http://127.0.0.1:9","--proxy-bypass-list=127.0.0.1;localhost","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
                page=browser.new_page(viewport={"width":1366,"height":850})
                base=f"http://127.0.0.1:{server.server_port}";external=[];errors=[];posts=[]
                page.on("pageerror",lambda err:errors.append(str(err)))
                def route(r):
                    req=r.request
                    if req.url.startswith((base+"/","data:","blob:")):
                        if req.method=="POST":posts.append((req.url,req.post_data_json))
                        r.continue_()
                    else:external.append(req.url);r.abort()
                page.route("**/*",route);page.goto(base+"/",wait_until="domcontentloaded")
                board=page.locator("#mochi-mini-desktop")
                form=page.locator("#chatForm")
                box=page.locator("#chatInput")
                result=board.get_by_label("Displayed material",exact=True)
                def send(text):
                    box.fill(text)
                    page.get_by_role("button",name="Send",exact=True).click()
                    expect(form).to_have_attribute("aria-busy","false",timeout=15000)
                def latest():
                    return page.locator("#messages > .msg:not(.user)").last
                def choose(title,command):
                    page.get_by_role("button",name="Academy",exact=True).click()
                    select=board.get_by_label("Local library reference")
                    select.select_option(label=title)
                    board.get_by_role("button",name="Recall selected in chat",exact=True).click()
                    expect(box).to_have_value(command)
                    page.get_by_role("button",name="Send",exact=True).click()
                    expect(form).to_have_attribute("aria-busy","false",timeout=15000)
                    page.get_by_role("button",name="Close tool").click()
                choose("La libertà","Book: liberty-it 1")
                expect(latest()).to_contain_text("Reader page 1/222")
                send("what chapters does it have?")
                expect(latest()).to_contain_text("printed page 21")
                send("chapter 2")
                expect(result).to_contain_text("Printed edition page 21")
                expect(result).to_contain_text("LA LIBERTÀ DI PENSIERO E DI DISCUSSIONE")
                page.get_by_role("button",name="Close mini desktop").click()
                choose("Storia delle scienze ad uso dei licei scientifici","Book: storia-scienze-it 1")
                expect(latest()).to_contain_text("Reader page 1/249")
                send("list sections")
                expect(latest()).to_contain_text("Section 8:")
                send("section 4")
                expect(result).to_contain_text("Printed edition page 51")
                expect(result).to_contain_text("LA SCIENZA NEL PERIODO ROMANO")
                page.get_by_role("button",name="Close mini desktop").click()
                send("chapter 4")
                expect(latest()).to_contain_text("not chapters")
                # Exact English edition remains independent.
                send("On Liberty")
                expect(result).to_contain_text("Reader page 1/219")
                send("chapter 2")
                expect(result).to_contain_text("OF THE LIBERTY OF THOUGHT AND DISCUSSION")
                assert not external and not errors and adapter.calls==0
                browser.close()
                print("PASS: offline Italian books, exact selected chapters and sections, printed page receipts, English edition unchanged.")
        finally:
            server.shutdown();server.server_close()
if __name__=="__main__":main()
