"""Actual Chromium Piper confirmation/cancel and mocked restart readiness."""
import json
import os
import sys
import tempfile
import threading
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import MagicMock,patch
from playwright.sync_api import expect,sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mochi.application import MochiApplication
from mochi_model import brain,bootstrap,interface,ollama_install
from run import build_runtime


class NoModel:
    def generate(self,**kwargs):raise AssertionError("Voice setup is read-only to chat")


def main():
    child=MagicMock();child.poll.return_value=None
    with tempfile.TemporaryDirectory(prefix="piper-ui-") as tmp,patch.dict(os.environ,
        {"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"0","OLLAMA_API_KEY":""}),        patch.object(ollama_install,"host_platform",return_value="windows"),        patch.object(bootstrap,"_ollama_executable",return_value=None),        patch.object(ollama_install.subprocess,"CREATE_NEW_CONSOLE",16,create=True),        patch.object(ollama_install,"_spawn_setup",return_value=child) as launch:
        app=MochiApplication(build_runtime(Path(tmp)));adapter=brain.BrainAdapter(NoModel())
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=adapter,
                          consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        app.model_info={"provider":"local","model":"piper-fixture"}
        server=HTTPServer(("127.0.0.1",0),type("PiperHandler",(interface.InterfaceHandler,),{"application":app}))
        server.local_stop_event=threading.Event()
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=os.environ.get("MOCHI_TEST_CHROMIUM") or None,
                    args=["--no-sandbox","--disable-background-networking","--proxy-server=http://127.0.0.1:9",
                          "--proxy-bypass-list=127.0.0.1;localhost","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
                page=browser.new_page(viewport={"width":1366,"height":850});url=f"http://127.0.0.1:{server.server_port}"
                errors=[];outbound=[]
                page.on("pageerror",lambda error:errors.append(str(error)))
                def route(r):
                    if r.request.url.startswith((url+"/","data:","blob:")):r.continue_()
                    else:outbound.append(r.request.url);r.abort()
                page.route("**/*",route)
                page.goto(url+"/",wait_until="domcontentloaded")
                page.get_by_role("button",name="Brain",exact=True).click()
                status=page.locator("#mochi-connector-status")
                expect(status).to_contain_text("Offline lock active")
                button=page.get_by_role("button",name="Install Piper voice",exact=True)
                dialogs=[]
                def cancel(dialog):
                    dialogs.append(dialog.message);dialog.dismiss()
                page.once("dialog",cancel);button.click()
                assert "63 MB" in dialogs[-1] and "cloud key" in dialogs[-1]
                launch.assert_not_called();assert not server.local_stop_event.is_set()
                page.once("dialog",lambda dialog:dialog.accept());button.click()
                expect(status).to_contain_text("Piper setup launched")
                assert server.local_stop_event.wait(timeout=2) and brain._locked()
                launch.assert_called_once()
                run=launch.call_args.kwargs["env"]["MOCHI_PIPER_SETUP_RUN"]
                page.route("**/health",lambda r:r.fulfill(content_type="application/json",body=json.dumps(
                    {"status":"ready","piper_setup_run":run})))
                page.route("**/voice/status",lambda r:r.fulfill(content_type="application/json",body=json.dumps(
                    {"piper_ready":True})))
                expect(status).to_contain_text("Piper assets verified and local speech smoke check passed",timeout=12000)
                expect(page.get_by_role("button",name="Open ready MOCHI")).to_be_visible()
                assert not errors,errors
                assert not outbound,outbound
                browser.close()
                print("PASS: Piper confirmation/cancel, fixed process restart, exact voice readiness receipt; no real installation.")
        finally:server.shutdown();server.server_close()


if __name__=="__main__":main()
