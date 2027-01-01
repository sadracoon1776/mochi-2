"""Supplemental actual Chromium paths with mocked device/deletion APIs."""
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

                box=page.locator("#chatInput")
                form=page.locator("#chatForm")
                def say(text):
                    box.fill(text)
                    page.get_by_role("button",name="Send",exact=True).click()
                    expect(form).to_have_attribute("aria-busy","false",timeout=15000)
                def open_tool(label):
                    page.get_by_role("button",name=label,exact=True).click()
                    expect(board.get_by_label("Tool controls")).to_be_visible()
                def close_tool():
                    page.get_by_role("button",name="Close tool").click()
                result=board.get_by_label("Displayed material",exact=True)
                # Clipboard and microphone APIs are deterministic doubles:
                # never read/write the machine clipboard or record real audio.
                page.evaluate("""() => {
                    Object.defineProperty(navigator,'clipboard',{configurable:true,value:{
                        writeText:async text=>{window.__testClipboard=text;}
                    }});
                    Object.defineProperty(navigator,'mediaDevices',{configurable:true,value:{
                        getUserMedia:async()=>{throw Error('synthetic denied');}
                    }});
                }""")
                page.get_by_role("button",name="Talk to her",exact=True).click()
                expect(page.locator("#messages")).to_contain_text("couldn't use the microphone")
                say("give me a recipe of bread")
                expect(board).to_contain_text("Local recipe")
                board.get_by_role("button",name="Copy",exact=True).click()
                expect(board.get_by_role("button",name="Copied",exact=True)).to_be_visible()
                assert "500 g" in page.evaluate("window.__testClipboard")
                page.get_by_role("button",name="Close mini desktop").click()
                latest=page.locator("#messages > .msg:not(.user)").last
                latest.locator("summary").click()
                latest.get_by_role("button",name="Reopen on mini desktop").click()
                expect(board).to_contain_text("Local recipe")
                page.get_by_role("button",name="Close mini desktop").click()
                open_tool("Dictionary")
                say("give me a recipe of bread")
                page.locator("#messages > .msg:not(.user)").last.get_by_role("button",name="Display on mini desktop").click()
                expect(board).to_contain_text("Local recipe")
                page.get_by_role("button",name="Close mini desktop").click()
                say("Skill: discard audit fixture: inspect; verify")
                open_tool("Review")
                reject=result.get_by_role("button",name=__import__("re").compile("^Reject "))
                expect(reject).to_have_count(1)
                reject.click()
                expect(result).to_contain_text("Rejected",timeout=12000)
                close_tool()
                open_tool("Voice settings")
                toggle=board.get_by_role("button",name="Read her replies aloud",exact=True)
                old=toggle.get_attribute("aria-pressed")
                toggle.click()
                expect(toggle).to_have_attribute("aria-pressed",str(old=="false").lower())
                toggle.click()
                expect(toggle).to_have_attribute("aria-pressed",old)
                board.get_by_role("button",name="Use original oscillator").click()
                expect(board.locator(".mochi-voice-source")).to_contain_text("original oscillator")
                close_tool()
                # Clear executes only against a mock response and explicitly
                # checks exact conversation deletion intent, never a real file.
                before=app.runtime.memory.records_for_agent("mochi-local")
                captured=[]
                def mock_clear(route):
                    body=route.request.post_data_json
                    if body.get("prompt")=="forget our conversation":
                        captured.append(body)
                        route.fulfill(status=200,content_type="application/json",body='{"reply":"Forgot."}')
                    else:
                        route.continue_()
                page.route("**/chat",mock_clear)
                open_tool("Clear")
                board.get_by_role("button",name="Clear the screen and forget this conversation").click()
                expect(page.locator("#messages > .msg")).to_have_count(0)
                assert len(captured)==1 and captured[0]["session_id"]
                assert before==app.runtime.memory.records_for_agent("mochi-local")
                assert not errors,errors
                assert not external,external
                assert adapter.calls==0
                browser.close()
        finally:
            server.shutdown();server.server_close()
    print("Supplemental edge buttons passed: Send, mic denial, copy, reopen/display desktop, Reject, voice toggle/oscillator and mocked Clear.")
if __name__=="__main__":main()
