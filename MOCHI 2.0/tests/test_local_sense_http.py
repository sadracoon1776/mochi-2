"""Actual HTTP transport to a disposable loopback fixture, not model quality."""
import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, interface, talk
from run import build_runtime


class LocalSenseHTTPTests(unittest.TestCase):
    def test_panel_first_and_loopback_fail_closed(self):
        class NoModel:
            def generate(self,**kwargs):raise AssertionError("Unexpected tiny model request")
        with tempfile.TemporaryDirectory() as td, patch.dict("os.environ",{
            "MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"1",
            "MOCHI_BRAIN":"ollama","MOCHI_OLLAMA_MODEL":"qwen-test",
            "MOCHI_PROVIDER_MAX_CALLS":"4","MOCHI_PROVIDER_CHAT_MAX_TOKENS":"500",
        }),patch.object(talk,"STATES",{}):
            app=MochiApplication(build_runtime(Path(td)))
            adapter=brain.BrainAdapter(NoModel())
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=adapter,consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            app.model_info={"provider":"local","model":"qwen-test"}
            before=app.runtime.memory.records_for_agent("mochi-local")
            state={"mode":"ok","requests":[]}
            class Fixture(BaseHTTPRequestHandler):
                def log_message(self,*args):pass
                def raw(self,status,body,headers=None):
                    self.send_response(status)
                    for k,v in (headers or {}).items():self.send_header(k,v)
                    self.send_header("Content-Type","application/json")
                    self.send_header("Content-Length",str(len(body)))
                    self.end_headers()
                    try:self.wfile.write(body)
                    except (BrokenPipeError,ConnectionResetError):pass
                def do_GET(self):
                    state["requests"].append((self.path,None))
                    if self.path!="/api/tags":
                        self.raw(404,b'{}');return
                    mode=state["mode"]
                    roster={"models":[{"name":"qwen-test","size":123,"remote":mode=="cloud"}]}
                    self.raw(200,json.dumps(roster).encode())
                def do_POST(self):
                    body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    state["requests"].append((self.path,body))
                    if self.path!="/api/chat":
                        self.raw(404,b'{}');return
                    mode=state["mode"]
                    if mode=="redirect":
                        self.raw(302,b'{}',{"Location":"/trap"});return
                    if mode=="malformed":
                        self.raw(200,b'not-json');return
                    if mode=="oversize":
                        self.raw(200,b'x'*2_000_001);return
                    if mode=="unavailable":
                        self.raw(503,b'{}');return
                    data=json.loads(body["messages"][1]["content"])
                    pick=next(row["id"] for row in data["candidates"] if "marine mammals" in row["definition"])
                    if mode=="revoked":adapter.choice=("tiny",None)
                    index=999 if mode=="invalid_id" else pick
                    response={"done_reason":"stop","message":{"content":json.dumps({"candidate":index})}}
                    self.raw(200,json.dumps(response).encode())
            provider=HTTPServer(("127.0.0.1",0),Fixture)
            thread=threading.Thread(target=provider.serve_forever,daemon=True);thread.start()
            handler=type("SenseHandler",(interface.InterfaceHandler,),{"application":app})
            web=HTTPServer(("127.0.0.1",0),handler)
            app_thread=threading.Thread(target=web.serve_forever,daemon=True);app_thread.start()
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            def post(path,prompt,idx):
                req=urllib.request.Request(f"http://127.0.0.1:{web.server_port}/{path}",json.dumps({
                    "prompt":prompt,"session_id":f"loopback-sense-{idx:03d}"
                }).encode(),headers={"Content-Type":"application/json"})
                with opener.open(req,timeout=5) as result:
                    self.assertEqual(result.status,200)
                    return json.load(result)
            prompt="Sense: seal | The seal swam beneath the ice."
            try:
                with patch.object(brain,"URL",f"http://127.0.0.1:{provider.server_port}"):
                    for idx,mode in enumerate(("ok","redirect","malformed","oversize","unavailable","invalid_id","revoked","cloud")):
                        with self.subTest(mode=mode):
                            state.update(mode=mode,requests=[])
                            adapter.choice=None
                            self.assertIsNone(post("panel",prompt,idx)["text"])
                            self.assertEqual(state["requests"],[])
                            result=post("chat",prompt,idx)
                            self.assertIn("Possible meanings",result["text"])
                            posted=state["requests"]
                            paths=[path for path,_ in posted]
                            self.assertEqual(paths,["/api/tags"] if mode=="cloud" else ["/api/tags","/api/chat"])
                            if mode=="ok":
                                self.assertIn("Local Ollama suggestion (not verified)",result["text"])
                                self.assertIn("marine mammals",result["text"])
                                body=posted[1][1]
                                self.assertEqual(body["options"]["num_predict"],32)
                                self.assertEqual(body["keep_alive"],"30s")
                                self.assertEqual(len(body["messages"]),2)
                                payload=json.loads(body["messages"][1]["content"])
                                self.assertEqual(set(payload),{"term","sentence","candidates"})
                                self.assertEqual(payload["term"],"seal")
                            else:self.assertNotIn("Local Ollama suggestion",result["text"])
                    adapter.choice=None
                    state.update(mode="ok",requests=[])
                    result=post("chat","Sense: distinction | she earned high status and eminence.",99)
                    self.assertIn("Likely sense",result["text"])
                    self.assertEqual(state["requests"],[])
                    port=provider.server_port
                provider.shutdown();provider.server_close();thread.join(timeout=2)
                with patch.object(brain,"URL",f"http://127.0.0.1:{port}"):
                    result=post("chat",prompt,100)
                    self.assertIn("Possible meanings",result["text"])
                    self.assertNotIn("Local Ollama suggestion",result["text"])
                self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),before)
            finally:
                if thread.is_alive():provider.shutdown()
                provider.server_close();thread.join(timeout=2)
                web.shutdown();web.server_close();app_thread.join(timeout=2)
