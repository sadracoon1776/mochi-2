"""Event regression and real offline HTTP document intake for drop/picker."""
import json, os, shutil, subprocess, tempfile, threading, unittest
from pathlib import Path
from http.server import HTTPServer
from urllib.request import Request, build_opener, ProxyHandler
from unittest.mock import patch
from run import build_runtime
from mochi.application import MochiApplication
from mochi_model import brain, interface, documents

class DocumentDropTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"),"Node is required for event simulation")
    def test_main_and_fallback_event_handlers(self):
        root=Path(__file__).resolve().parents[1]
        subprocess.run(["node",str(root/"tests/document_drop_events.js")],cwd=root,check=True,capture_output=True,timeout=20)

    @unittest.skipUnless(shutil.which("node"),"Node is required for screen persistence simulation")
    def test_pending_and_private_screen_bubbles_never_persist(self):
        root=Path(__file__).resolve().parents[1]
        subprocess.run(["node",str(root/"tests/screen_retention_events.js")],cwd=root,check=True,capture_output=True,timeout=20)

    def test_local_html_parse_store_and_recall_without_provider(self):
        class NoModel:
            def generate(self,**kwargs):raise AssertionError("HTML intake should never call a provider")
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"0"}):
            app=MochiApplication(build_runtime(Path(tmp)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            app.model_info={"provider":"local","model":"native-test"}
            server=HTTPServer(("127.0.0.1",0),type("Handler",(interface.InterfaceHandler,),{"application":app}))
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            opener=build_opener(ProxyHandler({}));base=f"http://127.0.0.1:{server.server_port}"
            def post(endpoint,body,headers):
                with opener.open(Request(base+endpoint,body,headers),timeout=5) as reply:return json.load(reply)
            try:
                html=b"<html><body><p>The silver bell is inside the wooden box. The wooden box is inside the garden shed.</p><script>window.BAD=true;fetch('https://example.invalid')</script><div hidden>HIDDEN_PAYLOAD</div><a href='https://example.invalid'>visible source</a></body></html>"
                result=post("/document",html,{"Content-Type":"application/octet-stream","X-Filename":"learning.html"})
                self.assertIn("I added learning.html",result["text"])
                saved=(documents.folder(app)/"learning.html.txt").read_text()
                self.assertIn("silver bell",saved);self.assertIn("visible source",saved)
                for secret in ("HIDDEN_PAYLOAD","window.BAD","example.invalid"): self.assertNotIn(secret,saved)
                reply=post("/chat",json.dumps({"prompt":"Search documents: silver bell","session_id":"drop-test"}).encode(),{"Content-Type":"application/json"})
                self.assertIn("garden shed",reply["text"])
            finally:
                server.shutdown();server.server_close();worker.join(timeout=3)
