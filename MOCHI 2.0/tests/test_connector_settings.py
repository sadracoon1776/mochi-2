"""Local-only settings and explicit one-shot Ollama cloud/API routing."""
import io
import json
import os
import re
import tempfile
import threading
import unittest
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch
import urllib.request
import urllib.error

from mochi.application import MochiApplication
from mochi_model import brain, interface, panel, talk
from run import build_runtime


class NoModel:
    def generate(self, **kwargs):
        raise AssertionError("Settings and consultation must not dispatch a native model")


class ConnectorSettingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        env = patch.dict(os.environ, {"MOCHI_OFFLINE_LOCK":"","MOCHI_BRAIN":"","MOCHI_OLLAMA_MODEL":"","OLLAMA_API_KEY":""})
        env.start()
        self.addCleanup(env.stop)
        self.app = MochiApplication(build_runtime(self.data))
        self.adapter = brain.BrainAdapter(NoModel())
        self.app.connect_agent(agent_id="mochi-local", identity={"name":"Mochi"}, adapter=self.adapter,
                               consent=True, operator_authorized=True, declared_capabilities=["text_generation"])
        self.app.model_info={"provider":"local","model":"test"}
        h=type("Handler",(interface.InterfaceHandler,),{"application":self.app,"extension_id":"a"*32})
        self.http=HTTPServer(("127.0.0.1",0),h)
        self.worker=threading.Thread(target=self.http.serve_forever,daemon=True)
        self.worker.start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.worker.join,2)
        self.addCleanup(self.http.shutdown)
        self.url=f"http://127.0.0.1:{self.http.server_port}"
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def settings(self, body=None, origin=True):
        headers={"Content-Type":"application/json"}
        if origin is True: headers["Origin"]=self.url
        elif origin: headers["Origin"]=origin
        req=urllib.request.Request(self.url+"/connectors", None if body is None else json.dumps(body).encode(), headers)
        try:
            with self.opener.open(req,timeout=4) as response: return response.status,json.load(response)
        except urllib.error.HTTPError as response:
            return response.code,json.load(response)

    def command(self,text):
        return panel.handle(self.app,"mochi-local",text)

    def test_status_and_credential_configuration_are_read_only_network_free(self):
        key="fake-test-key-not-real"
        with patch.object(brain,"_call",side_effect=AssertionError("network")), patch.object(brain,"_direct_cloud_call",side_effect=AssertionError("network")):
            status,data=self.settings()
            self.assertEqual(status,200)
            self.assertEqual(data["ordinary_mode"],"tiny")
            self.assertFalse(data["api_enabled"])
            status,data=self.settings({"action":"enable_api_key","key":key})
            self.assertEqual(status,200)
            self.assertTrue(data["api_enabled"])
            self.assertFalse(data["api_verified"])
            self.assertFalse(data["api_credentials_persisted"])
            self.assertNotIn(key,json.dumps(data))
            self.assertEqual(brain.model(self.app),None)
            self.assertIsNone(self.adapter.pending_cloud)
            self.assertFalse(any(key.encode() in p.read_bytes() for p in self.data.rglob("*") if p.is_file()))
            self.assertNotIn(key,json.dumps(self.settings()[1]))
            self.assertEqual(self.settings({"action":"disable_api_key"})[0],200)
            self.assertIsNone(self.adapter._api_key)

    def test_ssh_shapes_rejected_without_credential_echo_or_provider_probe(self):
        import base64
        # Artificial SSH-format header followed by a public dummy payload, not
        # an actual cryptographic key. It exercises bare-base64 validation.
        keytype=b"ssh-ed25519"
        blob=base64.b64encode(len(keytype).to_bytes(4,"big")+keytype+b"synthetic-not-a-key").decode()
        keys=("ssh-ed25519 synthetic-public-placeholder","-----BEGIN OPENSSH PRIVATE KEY-----",
              "ssh-ed25519-synthetic",blob)
        with patch.object(brain,"_call",side_effect=AssertionError("network")),patch.object(brain,"_direct_cloud_call",side_effect=AssertionError("network")):
            for key in keys:
                code,payload=self.settings({"action":"enable_api_key","key":key})
                self.assertEqual(code,400)
                self.assertIn("not an SSH public or private key",payload["error"])
                self.assertNotIn(key,json.dumps(payload))
                self.assertIsNone(self.adapter._api_key)
                self.assertFalse(self.settings()[1]["api_enabled"])
            with patch.dict(os.environ,{"OLLAMA_API_KEY":blob}):
                self.assertFalse(self.settings()[1]["environment_key_available"])
                self.assertEqual(self.settings({"action":"enable_api_key"})[0],400)
            self.assertFalse(any(blob.encode() in p.read_bytes() for p in self.data.rglob("*") if p.is_file()))

    def test_relay_and_direct_401_only_after_explicit_send(self):
        key="synthetic-direct-api-placeholder"
        hidden="synthetic-error-body-never-display"
        def failure(code=401):
            return urllib.error.HTTPError("https://example.invalid/"+hidden,code,hidden,{},io.BytesIO(hidden.encode()))
        before=self.app.runtime.memory.records_for_agent("mochi-local")
        for route in ("relay","direct"):
            if route=="direct":self.assertEqual(self.settings({"action":"enable_api_key","key":key})[0],200)
            name="example:cloud" if route=="relay" else "example:latest"
            mock_target="_call" if route=="relay" else "_direct_cloud_call"
            with patch.object(brain,mock_target,side_effect=failure()) as provider:
                preview=self.command("Brain cloud prepare "+name+": Explain clouds.")
                self.assertIn("not sent",preview)
                provider.assert_not_called()
                if route=="relay":self.assertIn("requires sign-in; not checked",preview)
                token=re.search(r"Brain cloud send ([a-f0-9]{12})",preview).group(1)
                reply=self.command("Brain cloud send "+token)
                provider.assert_called_once()
                self.assertIn("Open Cloud sign-in help",reply)
                self.assertIn("ollama signin" if route=="relay" else "direct API key",reply)
                self.assertNotIn(hidden,reply);self.assertNotIn(key,reply)
                state=self.settings()[1]
                self.assertEqual(state["cloud_auth_issue"],"relay_signin_required" if route=="relay" else "direct_key_required")
                self.assertFalse(state["api_verified"])
                with self.assertRaises(PermissionError):self.command("Brain cloud send "+token)
                provider.assert_called_once()
                self.assertEqual(self.app.runtime.memory.records_for_agent("mochi-local"),before)
        # HTTP 403 is not necessarily missing sign-in and does not pretend to
        # determine the user's account state.
        preview=self.command("Brain cloud prepare example:latest: Another question.")
        token=re.search(r"Brain cloud send ([a-f0-9]{12})",preview).group(1)
        with patch.object(brain,"_direct_cloud_call",side_effect=failure(403)):
            reply=self.command("Brain cloud send "+token)
            self.assertIn("HTTP 403",reply)
            self.assertNotIn("requires sign-in",reply)
        self.assertIsNone(self.settings()[1]["cloud_auth_issue"])
        self.settings({"action":"disable_api_key"})
        self.assertIsNone(self.adapter._api_key)

    def test_configuration_refuses_foreign_extension_and_missing_origin(self):
        body={"action":"enable_api_key","key":"fake-test-key-not-real"}
        for origin in (False,"https://elsewhere.invalid","chrome-extension://"+"a"*32):
            self.assertEqual(self.settings(body,origin=origin)[0],403)
        self.assertIsNone(self.adapter._api_key)

    def test_direct_cloud_requires_preview_sends_only_question_and_redacts_secret(self):
        key="fake-test-key-not-real"
        self.settings({"action":"enable_api_key","key":key})
        question="Explain clouds in two words."
        with patch.object(brain,"_call",side_effect=AssertionError("no relay")):
            preview=self.command("Brain cloud prepare gemma4:31b: "+question)
            self.assertIn("Direct HTTPS: ollama.com",preview)
            self.assertNotIn(key,preview)
            token=re.search(r"Brain cloud send ([a-f0-9]{12})",preview).group(1)
            with patch.object(brain,"_direct_cloud_call",return_value={"message":{"content":"Water droplets."}}) as call:
                reply=self.command("Brain cloud send "+token)
                call.assert_called_once()
                body, credential=call.call_args.args
                self.assertEqual(credential,key)
                self.assertEqual(body["messages"],[{"role":"user","content":question}])
                self.assertEqual(body["model"],"gemma4:31b")
                self.assertNotIn(key,reply)
                self.assertIn("untrusted reference",reply)
                self.assertTrue(self.settings()[1]["api_verified"])
                with self.assertRaises(PermissionError):
                    self.command("Brain cloud send "+token)
            self.assertIsNone(brain.model(self.app))

    def test_consultation_retention_through_html_panel_endpoint(self):
        def post(prompt, origin=None):
            request = urllib.request.Request(self.url + "/panel", json.dumps({"prompt":prompt}).encode(),
                {"Content-Type":"application/json","Origin":origin or self.url})
            try:
                with self.opener.open(request,timeout=4) as reply:
                    return reply.status, json.load(reply)
            except urllib.error.HTTPError as reply:
                return reply.code, json.load(reply)
        key = "fake-test-key-not-real"
        self.assertEqual(self.settings({"action":"enable_api_key","key":key})[0],200)
        with patch.object(brain,"_direct_cloud_call",return_value={"message":{"content":"Basalt is volcanic rock."}}):
            status, preview = post("Brain cloud prepare gemma4:31b: Explain basalt.")
            self.assertEqual(status,200)
            token = re.search(r"Brain cloud send ([a-f0-9]{12})",preview["text"]).group(1)
            status, reference = post("Brain cloud send "+token)
        self.assertEqual(status,200)
        retain = re.search(r"Brain retain ([a-f0-9]{12})",reference["text"]).group(1)
        self.assertEqual(post("Brain retain "+retain,"https://elsewhere.invalid")[0],403)
        status, kept = post("Brain retain "+retain)
        self.assertEqual(status,200)
        identity = re.search(r"mem-[a-f0-9]{12}",kept["text"]).group(0)
        self.assertEqual(self.settings({"action":"disable_api_key"})[0],200)
        with patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1"}), patch.object(brain,"_call",side_effect=AssertionError("network")):
            status, recalled = post("Brain recall reference: basalt")
            self.assertEqual(status,200)
            self.assertIn(identity,recalled["text"])
            self.assertIn("unverified",recalled["text"])
            self.assertIn("Basalt is volcanic rock.",recalled["text"])
            self.assertEqual(post("Brain forget reference "+identity)[0],200)

    def test_direct_http_is_fixed_tls_and_uses_bearer(self):
        key="fake-test-key-not-real"
        with patch.object(brain._opener,"open",return_value=io.BytesIO(b'{"message":{"content":"test"}}')) as send:
            answer=brain.ask_cloud_once("example:31b","question",route="direct",api_key=key)
            request=send.call_args.args[0]
            self.assertEqual(request.full_url,"https://ollama.com/api/chat")
            self.assertEqual(request.get_header("Authorization"),"Bearer "+key)
            self.assertEqual(json.loads(request.data)["messages"],[{"role":"user","content":"question"}])
            self.assertEqual(answer,"test")

    def test_disabled_and_offline_locked_connector_cancel_preview(self):
        key="fake-test-key-not-real"
        self.settings({"action":"enable_api_key","key":key})
        preview=self.command("Brain cloud prepare gemma4:31b: Question")
        token=re.search(r"Brain cloud send ([a-f0-9]{12})",preview).group(1)
        self.settings({"action":"disable_api_key"})
        with patch.object(brain,"_direct_cloud_call",side_effect=AssertionError("no request")):
            with self.assertRaises(PermissionError):
                self.command("Brain cloud send "+token)
            with patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1"}):
                self.assertEqual(self.settings({"action":"enable_api_key","key":key})[0],403)
                self.assertEqual(self.settings({"action":"select_local","model":"local"})[0],403)
                self.assertFalse(self.settings()[1]["api_enabled"])

    def test_local_model_is_explicit_and_native_restore_does_not_require_key(self):
        with patch.object(brain,"_call",return_value={"models":[{"name":"local-model:latest","size":100}]}):
            status,data=self.settings({"action":"select_local","model":"local-model:latest"})
            self.assertEqual(status,200)
            self.assertEqual(data["ordinary_mode"],"local")
            self.assertEqual(data["local_connection"],"reachable")
            self.assertFalse(data["api_enabled"])
        with patch.object(brain,"_call",side_effect=OSError("fixture Ollama not responding")):
            status,data=self.settings({"action":"check_local"})
            self.assertEqual(status,200)
            self.assertEqual(data["local_connection"],"unreachable")
        with patch.object(brain,"_call",side_effect=AssertionError("no discovery")):
            status,data=self.settings({"action":"native"})
            self.assertEqual(status,200)
            self.assertEqual(data["ordinary_mode"],"tiny")

    def test_served_avatar_hook_is_precise_and_non_destructive(self):
        original=interface.PLACES[0].read_bytes()
        wired=interface.wire_avatar_voice(original)
        self.assertNotEqual(original,wired)
        self.assertIn(b"const speechFrame=window.MochiSpeech?.lipFrame",wired)
        self.assertIn(b"wrap.dataset.mochiLip",wired)
        self.assertEqual(interface.wire_avatar_voice(wired),wired)
        windows = original.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        self.assertIn(b"const speechFrame=window.MochiSpeech?.lipFrame",interface.wire_avatar_voice(windows))
        self.assertEqual(interface.wire_avatar_voice(b"<html>custom</html>"),b"<html>custom</html>")
