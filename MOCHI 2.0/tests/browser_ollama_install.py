"""Real Chromium platform confirmation and handoff UI, mocked setup process."""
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
    def generate(self,**kwargs):raise AssertionError("Installer must not dispatch conversation")


def main():
    child=MagicMock();child.poll.return_value=None
    with tempfile.TemporaryDirectory(prefix="ollama-install-ui-") as tmp,patch.dict(
        os.environ,{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"0","OLLAMA_API_KEY":""}
    ),patch.object(ollama_install,"host_platform",return_value="windows"),patch.object(
        bootstrap,"_ollama_executable",return_value=None),patch.object(ollama_install.subprocess,"CREATE_NEW_CONSOLE",16,create=True),patch.object(
        ollama_install,"_spawn_setup",return_value=child) as launch,patch.object(brain,"_call",side_effect=AssertionError("No provider probe")):
        app=MochiApplication(build_runtime(Path(tmp)));adapter=brain.BrainAdapter(NoModel())
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=adapter,
                          consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        app.model_info={"provider":"local","model":"setup-fixture"}
        server=HTTPServer(("127.0.0.1",0),type("SetupHandler",(interface.InterfaceHandler,),{"application":app}))
        server.local_stop_event=threading.Event()
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=os.environ.get("MOCHI_TEST_CHROMIUM") or None,
                    args=["--no-sandbox","--disable-background-networking","--proxy-server=http://127.0.0.1:9",
                          "--proxy-bypass-list=127.0.0.1;localhost","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
                page=browser.new_page(viewport={"width":1366,"height":850})
                url=f"http://127.0.0.1:{server.server_port}";errors=[];outbound=[]
                page.on("pageerror",lambda error:errors.append(str(error)))
                def route(request):
                    if request.request.url.startswith((url+"/","data:","blob:")):request.continue_()
                    else:outbound.append(request.request.url);request.abort()
                page.route("**/*",route)
                page.goto(url+"/",wait_until="domcontentloaded")
                page.get_by_role("button",name="Brain",exact=True).click()
                expect(page.locator("#mochi-connector-status")).to_contain_text("Offline lock active")
                lamps=page.get_by_label("Connection indicators")
                expect(lamps).to_contain_text("Native runtime: Ready · Local command runner responded")
                expect(lamps).to_contain_text("Local Ollama: Disabled · Native-only offline lock.")
                expect(lamps).to_contain_text("Cloud key: Disabled · Cloud access disabled by offline lock.")
                expect(lamps.locator('[data-state="green"]')).to_have_count(1)
                expect(lamps.locator('[data-state="red"]')).to_have_count(2)
                page.get_by_role("button",name="Install Ollama",exact=True).click()
                popup=page.get_by_role("dialog",name="Install Ollama")
                expect(popup).to_be_visible();expect(popup).to_contain_text("398 MB");expect(popup).to_contain_text("4 GB")
                choice=popup.get_by_label("Ollama installation platform")
                expect(choice).to_have_value("windows")
                proceed=popup.get_by_role("button",name="Proceed with installation")
                expect(proceed).to_be_enabled()
                cloud=popup.get_by_label("Allow optional cloud-key controls after setup")
                expect(cloud).not_to_be_checked()
                choice.select_option("android16")
                expect(popup).to_contain_text("no official Ollama installer")
                expect(proceed).to_be_disabled()
                choice.select_option("linux")
                expect(popup).to_contain_text("cross-platform installation is not allowed")
                expect(proceed).to_be_disabled()
                popup.get_by_role("button",name="Cancel").click()
                launch.assert_not_called();assert not server.local_stop_event.is_set()
                page.get_by_role("button",name="Close tool").click()
                page.get_by_role("button",name="Settings",exact=True).click()
                page.get_by_role("tab",name="Connectors",exact=True).click()
                page.get_by_role("button",name="Install Ollama",exact=True).click()
                expect(choice).to_have_value("windows")
                cloud.check()
                proceed.click()
                expect(page.locator("#mochi-connector-status")).to_contain_text("Installing Ollama in a separate process")
                expect(lamps).to_contain_text("Local Ollama: installing / checking")
                assert server.local_stop_event.wait(timeout=2);assert brain._locked()
                launch.assert_called_once()
                env=launch.call_args.kwargs["env"]
                run=env["MOCHI_OLLAMA_SETUP_RUN"]
                assert launch.call_args.args[0][-1]=="--allow-cloud-key"
                assert "OLLAMA_API_KEY" not in env
                assert adapter._api_key is None
                # Only the new runtime's matching setup receipt is accepted.
                page.route("**/health",lambda r:r.fulfill(content_type="application/json",body=json.dumps(
                    {"status":"ready","ollama_setup_run":run})))
                page.route("**/connectors",lambda r:r.fulfill(content_type="application/json",body=json.dumps(
                    {"ordinary_mode":"local","local_model":"qwen2.5:0.5b","offline_locked":False,"api_enabled":False})))
                expect(page.locator("#mochi-connector-status")).to_contain_text("Local starter smoke check passed",timeout=12000)
                expect(lamps.locator('[data-state="green"]')).to_have_count(2)
                expect(lamps).to_contain_text("Cloud key: disabled")
                expect(page.get_by_role("button",name="Open ready MOCHI")).to_be_visible()
                assert not errors,errors
                assert not outbound,outbound
                browser.close()
                print("PASS: real platform modal, cancel/mismatch/Android fail closed, mocked fixed process handoff, exact ready receipt and truthful connection lights.")
        finally:server.shutdown();server.server_close()


if __name__=="__main__":main()
