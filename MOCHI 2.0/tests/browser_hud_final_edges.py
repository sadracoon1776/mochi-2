"""Focused HUD risk paths: scoped Academy navigations, enable refresh, connector checks/cancel."""
import os,sys,tempfile,threading
from pathlib import Path
from http.server import HTTPServer
from unittest.mock import patch
from playwright.sync_api import expect,sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mochi.application import MochiApplication
from mochi_model import brain,interface,packs,ollama_install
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

                requests=[];connector_posts=[];library_gets=[]
                page.on("request",lambda req:requests.append(req.post_data_json) if req.method=="POST" and req.url.endswith(("/panel","/chat")) else None)
                page.on("request",lambda req:connector_posts.append(req.post_data_json) if req.method=="POST" and req.url.endswith("/connectors") else None)
                page.on("request",lambda req:library_gets.append(req.url) if req.method=="GET" and req.url.endswith("/library") else None)
                result=board.get_by_label("Displayed material",exact=True)
                controls=board.get_by_label("Tool controls")
                box=page.locator("#chatInput")
                def say(text):
                    box.fill(text);box.press("Enter")
                    expect(page.locator("#chatForm")).to_have_attribute("aria-busy","false",timeout=15000)
                def open_tool(label):
                    page.get_by_role("button",name=label,exact=True).click();expect(controls).to_be_visible()
                def close_tool():
                    page.get_by_role("button",name="Close tool").click()
                def click(label):
                    board.get_by_role("button",name=label,exact=True).click()
                def choose(title):
                    select=board.get_by_label("Local library reference")
                    option=select.locator("option").filter(has_text=title);expect(option).to_have_count(1)
                    select.select_option(value=option.get_attribute("value"))
                    return option
                def reader():
                    sid=page.evaluate("localStorage.getItem('mochi-session')")
                    return app.session_references("mochi-local",sid).get("pack_narration")
                open_tool("Academy")
                choose("MOCHI World Home Cooking");click("Open selected")
                expect(result).to_contain_text("next part",timeout=12000)
                assert reader()==("world-home-cooking",0),reader()
                choose("MOCHI Practical Home and Trail");click("Next part / page")
                expect(result).to_contain_text("Open selected first",timeout=12000)
                expect(board.get_by_label("Academy connection status")).to_have_attribute("data-signal","amber")
                assert reader()==("world-home-cooking",0),reader()
                assert requests[-1]["prompt"]=="Next part of practical-home-trail",requests[-1]
                click("Open selected");expect(result).to_contain_text("next part",timeout=12000)
                assert reader()==("practical-home-trail",0),reader()
                click("Next part / page");expect(page.locator("#chatForm")).to_have_attribute("aria-busy","false",timeout=15000)
                assert reader()==("practical-home-trail",1),reader()
                # An ordinary chat reader can change the same session while
                # Academy remains open. The scoped UI command must still fail
                # closed if its selected book isn't the active reader.
                say("Read me world-home-cooking")
                assert reader()==("world-home-cooking",0),reader()
                click("Next part / page");expect(result).to_contain_text("Open selected first",timeout=12000)
                assert reader()==("world-home-cooking",0),reader()
                # A pending chat draft is not discarded by recall.
                box.fill("unsent fixture draft")
                click("Recall selected in chat")
                expect(box).to_have_value("unsent fixture draft")
                expect(controls).to_contain_text("Your chat draft is still present")
                box.fill("");click("Recall selected in chat")
                expect(box).to_have_value("Read me practical-home-trail")
                box.fill("");close_tool()
                # Owner-controlled, actual temporary pack disable/enable. No
                # fabricated backend receipt or hidden copy of the source pack.
                say("Remove pack musical-glossary")
                marker=packs.folder(app)/".musical-glossary.disabled"
                assert marker.is_file()
                open_tool("Academy")
                opt=choose("MOCHI Musical Glossary");expect(opt).to_contain_text("disabled")
                old=len(library_gets)
                click("Enable selected bundled pack")
                expect(result).to_contain_text("No copy installed",timeout=15000)
                expect(board.get_by_label("Local library reference").locator("option").filter(has_text="MOCHI Musical Glossary")).to_contain_text("bundled pack")
                assert len(library_gets)==old+1
                assert not marker.exists() and not (packs.folder(app)/"musical-glossary.json").exists()
                expect(board.get_by_label("Local library reference").locator("option:checked")).to_contain_text("MOCHI Musical Glossary")
                # Catalog failure can be retried without reopening or guessing.
                page.route("**/library",lambda r:r.fulfill(status=503,content_type="application/json",body='{"error":"fixture unavailable"}'))
                click("Refresh library list")
                expect(board.get_by_label("Academy connection status")).to_have_attribute("data-signal","red")
                expect(board.get_by_role("button",name="Open selected",exact=True)).to_be_disabled()
                page.unroute("**/library")
                click("Refresh library list")
                expect(board.get_by_label("Academy connection status")).to_have_attribute("data-signal","green")
                expect(board.get_by_role("button",name="Open selected",exact=True)).to_be_enabled()
                expect(board.get_by_label("Local library reference").locator("option:checked")).to_contain_text("MOCHI Musical Glossary")
                close_tool()
                # Actual connector receipt from a controlled installed-model
                # roster response; no inference, real provider access or key.
                with patch.dict(os.environ,{"MOCHI_ALLOW_LOCAL_OLLAMA":"1"}),patch.object(brain,"_call",return_value={"models":[{"name":"fixture-local:latest","size":100}]}) as roster:
                    page.get_by_role("button",name="Settings",exact=True).click()
                    page.get_by_role("tab",name="Connectors",exact=True).click()
                    status=page.locator("#mochi-connector-status")
                    expect(status).to_contain_text("Offline local Ollama mode")
                    page.get_by_label("Installed Ollama model").fill("fixture-local:latest")
                    page.get_by_role("button",name="Use local Ollama",exact=True).click()
                    lamps=page.get_by_label("Connection indicators")
                    expect(lamps).to_contain_text("Installed model reachable at last check")
                    assert connector_posts[-1]["action"]=="select_local"
                    assert app._adapters["mochi-local"].choice==("local","fixture-local:latest")
                    roster.side_effect=OSError("fixture unavailable")
                    page.get_by_role("button",name="Check local connection").click()
                    expect(lamps).to_contain_text("Selected model unavailable at last check")
                    assert connector_posts[-1]["action"]=="check_local"
                    roster.side_effect=None
                    page.get_by_role("button",name="Check local connection").click()
                    expect(lamps).to_contain_text("Installed model reachable at last check")
                    page.get_by_role("button",name="Use native brain").click()
                    expect(status).to_contain_text("native MOCHI")
                    assert app._adapters["mochi-local"].choice==("tiny",None)
                    assert all(call.args[0]=="/api/tags" for call in roster.call_args_list)
                    page.get_by_role("button",name="Settings",exact=True).click()
                # Explicit cancel path from both visible Readiness voice setup
                # controls. No setup process, no connector POST, no shutdown.
                server.local_stop_event=threading.Event()
                with patch.object(ollama_install,"_spawn_setup",side_effect=AssertionError("cancel must not launch")):
                    open_tool("Readiness")
                    expect(board.get_by_label("Readiness connection status")).to_have_attribute("data-signal","green")
                    prior=len(connector_posts);dialogs=[]
                    def dismiss(dialog):
                        dialogs.append(dialog.message)
                        dialog.dismiss()
                    for label in ("Install Piper voice","Install Italian Piper voice"):
                        page.once("dialog",dismiss)
                        click(label)
                    assert len(dialogs)==2,dialogs
                    assert "English Amy" in dialogs[0] and "Italian Paola" in dialogs[1],dialogs
                    assert len(connector_posts)==prior
                    assert not server.local_stop_event.is_set()
                    close_tool()
                assert adapter.calls==0
                assert not errors,errors
                assert not external,external
                browser.close()
        finally:
            server.shutdown();server.server_close()
    print("PASS: exact Academy selected-pack scope, real enable+catalog refresh/retry, draft protection, actual local connector receipt/recovery, both Readiness install cancels.")
if __name__=="__main__":main()
