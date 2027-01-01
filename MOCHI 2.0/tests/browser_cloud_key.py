"""Actual Chromium regression of both local cloud-key control surfaces.

Uses a placeholder key and a synthetic local runtime. No external cloud call,
credential validation, or ordinary model dispatch is allowed.
"""
from __future__ import annotations

import os
import io
import re
import urllib.error
import sys
import tempfile
import threading
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mochi.application import MochiApplication
from mochi_model import brain,interface
from run import build_runtime


class NoModel:
    def generate(self,**kwargs):
        raise AssertionError("Credential settings cannot invoke chat")


def main():
    fake_key="fake-ui-key-not-real"
    with tempfile.TemporaryDirectory(prefix="cloud-key-") as tmp,patch.dict(
        os.environ,{"MOCHI_BRAIN":"off","MOCHI_OLLAMA_MODEL":"","MOCHI_OFFLINE_LOCK":"","OLLAMA_API_KEY":""}
    ),patch.object(brain,"_direct_cloud_call",side_effect=AssertionError("No external call")),patch.object(
        brain,"_call",side_effect=AssertionError("No local provider probe")
    ):
        data=Path(tmp);app=MochiApplication(build_runtime(data));adapter=brain.BrainAdapter(NoModel())
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=adapter,
                          consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        app.model_info={"provider":"local","model":"cloud-key-fixture"}
        server=HTTPServer(("127.0.0.1",0),type("CloudKeyHandler",(interface.InterfaceHandler,),{"application":app}))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(headless=True,executable_path=os.environ.get("MOCHI_TEST_CHROMIUM") or None,
                    args=["--no-sandbox","--disable-background-networking","--proxy-server=http://127.0.0.1:9",
                          "--proxy-bypass-list=127.0.0.1;localhost",
                          "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
                page=browser.new_page(viewport={"width":1366,"height":850})
                url=f"http://127.0.0.1:{server.server_port}";unexpected=[];errors=[];posts=[]
                page.on("pageerror",lambda error:errors.append(str(error)))
                def inspect(request):
                    if request.method=="POST" and request.url==url+"/connectors":
                        body=request.post_data_json
                        posts.append((body.get("action"),body.get("key")==fake_key))
                page.on("request",inspect)
                def route_request(route):
                    if route.request.url.startswith((url+"/","data:","blob:")):route.continue_()
                    else:unexpected.append(route.request.url);route.abort()
                page.route("**/*",route_request)
                page.goto(url+"/",wait_until="domcontentloaded")
                status=page.locator("#mochi-connector-status")
                key=page.get_by_label("Ollama cloud API key")
                enable=page.get_by_role("button",name="Enable cloud API key",exact=True)
                disable=page.get_by_role("button",name="Disable cloud API key",exact=True)

                def inspect_signin_help():
                    help_button=page.get_by_role("button",name="Cloud sign-in help",exact=True)
                    details=page.locator("#mochi-cloud-auth-help")
                    expect(page.locator("#mochi-cloud-auth-status")).to_contain_text("Local Ollama requires no sign-in")
                    expect(details).to_be_hidden()
                    help_button.click()
                    expect(help_button).to_have_attribute("aria-expanded","true")
                    expect(details).to_contain_text("ollama signin")
                    expect(details).to_contain_text("never an SSH public or private key")
                    expect(details.get_by_role("link",name="Official Ollama sign-in help")).to_have_attribute("href","https://docs.ollama.com/cloud/faq")
                    expect(details.get_by_role("link",name="Official Ollama API key settings")).to_have_attribute("href","https://ollama.com/settings/keys")
                    details.get_by_role("button",name="Already signed in — enter API key").click()
                    expect(key).to_be_focused()
                    help_button.click()
                    expect(details).to_be_hidden()
                    assert not posts

                def toggle_keys():
                    expect(status).to_contain_text("Direct cloud API: disabled")
                    expect(enable).to_be_enabled()
                    key.fill(fake_key)
                    expect(key).to_have_value(fake_key)
                    enable.click()  # real pointerdown then click, not DOM dispatch
                    expect(status).to_contain_text("enabled (key configured, not verified)")
                    expect(key).to_have_value("")
                    assert adapter._api_key==fake_key
                    assert posts[-1]==("enable_api_key",True)
                    assert not page.evaluate("(key)=>JSON.stringify(localStorage).includes(key)",fake_key)
                    assert fake_key not in page.locator("#messages").inner_text()
                    # Verify disable actually drops a previously configured
                    # process credential, not just the label.
                    disable.click()
                    expect(status).to_contain_text("Direct cloud API: disabled")
                    assert adapter._api_key is None
                    assert posts[-1]==("disable_api_key",False)

                # The previous failure happened only after relocating these
                # controls outside the original settings dialog.
                page.get_by_role("button",name="Brain",exact=True).click()
                inspect_signin_help()
                # Test a purely synthetic non-key. No real key material or
                # provider request is used.
                rejected="ssh-ed25519-synthetic-placeholder"
                key.fill(rejected);enable.click()
                expect(status).to_contain_text("not an SSH public or private key")
                expect(key).to_have_value("")
                assert adapter._api_key is None
                assert rejected not in status.inner_text()
                page.get_by_role("button",name="Refresh connector status").click()
                expect(status).to_contain_text("Direct cloud API: disabled")

                # Simulate only an approved cloud relay 401 in the actual
                # panel HTTP path, with external provider fully mocked.
                def panel_command(prompt):
                    return page.evaluate("""(prompt)=>fetch('/panel',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({prompt})}).then(r=>r.json())""",prompt)["text"]
                fixture_error=urllib.error.HTTPError("https://example.invalid/never-display",401,"fake-not-real",{},io.BytesIO(b"fixture-error-body"))
                with patch.object(brain,"_call",side_effect=fixture_error) as call:
                    preview=panel_command("Brain cloud prepare example:cloud: Explain a cloud.")
                    assert "not sent" in preview;call.assert_not_called()
                    code=re.search(r"Brain cloud send ([a-f0-9]{12})",preview).group(1)
                    response=panel_command("Brain cloud send "+code)
                    assert "Open the installed Ollama app and sign in" in response
                    assert "fixture-error-body" not in response and "never-display" not in response
                    call.assert_called_once()
                page.get_by_role("button",name="Refresh connector status").click()
                expect(page.locator("#mochi-cloud-auth-status")).to_contain_text("Ollama cloud relay requires sign-in")
                toggle_keys()
                # Closing the Brain tool still clears unsubmitted key drafts.
                key.fill(fake_key)
                page.get_by_role("button",name="Close tool").click()
                page.get_by_role("button",name="Brain",exact=True).click()
                expect(key).to_have_value("")
                page.get_by_role("button",name="Close tool").click()

                page.get_by_role("button",name="Settings",exact=True).click()
                page.get_by_role("tab",name="Connectors",exact=True).click()
                toggle_keys()
                key.fill(fake_key)
                page.get_by_role("tab",name="Appearance",exact=True).click()
                page.get_by_role("tab",name="Connectors",exact=True).click()
                expect(key).to_have_value("")

                # Native-only and optional offline Ollama launch modes remain
                # locked. Disable is harmless and can clear a stale session key.
                for local in ("0","1"):
                    with patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":local}):
                        page.get_by_role("button",name="Refresh connector status").click()
                        expect(enable).to_be_disabled()
                        expect(key).to_be_disabled()
                        expect(page.get_by_role("button",name="Cloud sign-in help",exact=True)).to_be_disabled()
                        expect(page.locator("#mochi-cloud-auth-status")).to_contain_text("disabled in this offline session")
                        expect(status).to_contain_text("Direct cloud API: disabled")
                        expect(status).to_contain_text("Offline local Ollama mode" if local=="1" else "Offline lock active")
                        expect(page.locator("#mochi-cloud-mode-note")).to_contain_text("MOCHI.bat --skip-update --skip-dependencies --no-ollama")
                        expect(disable).to_be_enabled()
                        assert adapter._api_key is None
                assert posts==[("enable_api_key",False)]+[("enable_api_key",True),("disable_api_key",False)]*2,posts
                assert not any(fake_key.encode() in item.read_bytes() or rejected.encode() in item.read_bytes() or b"fixture-error-body" in item.read_bytes() for item in data.rglob("*") if item.is_file())
                assert not unexpected,unexpected
                assert not errors,errors
                browser.close()
                print("PASS: real Brain/Settings sign-in help, synthetic relay 401, SSH rejection, enable/disable, no actual provider call or credential persistence; both offline modes locked.")
        finally:server.shutdown();server.server_close()


if __name__=="__main__":main()
