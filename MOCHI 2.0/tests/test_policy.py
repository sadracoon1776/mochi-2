import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path

from mochi.application import MochiApplication
from mochi.policy import OWNER_ONLY
from mochi_model import server
from run import build_runtime


class Model:
    def generate(self, **_):
        return "Hm."


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.app = MochiApplication(build_runtime(Path(self.folder.name)))
        self.model = Model()
        self.app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"}, adapter=self.model,
                               consent=True, operator_authorized=True,
                               declared_capabilities=["text_generation"])

    def test_a_models_memory_tool_cannot_write_or_remove_the_owners_records(self):
        tools = self.app.runtime.memory_access("mochi-local", adapter=self.model)
        kept = self.app.remember("mochi-local", "my dog is Rex", category="note")
        for category in OWNER_ONLY:
            with self.assertRaises(PermissionError):
                tools.remember("x", category=category)
        with self.assertRaises(PermissionError):
            tools.forget(kept["memory_id"])
        with self.assertRaises(PermissionError):
            tools.update(kept["memory_id"], content="my dog is Max")
        mine = tools.remember("Something I noticed.")
        with self.assertRaises(PermissionError):
            tools.update(mine["memory_id"], category="setting")
        self.assertTrue(tools.forget(mine["memory_id"]))

    def test_only_the_page_and_a_named_extension_are_let_in(self):
        self.app.model_info = {"provider": "local", "model": "stand-in"}
        server.MochiHandler.application = self.app
        host = HTTPServer(("127.0.0.1", 0), server.MochiHandler)
        threading.Thread(target=host.serve_forever, daemon=True).start()
        self.addCleanup(host.server_close)
        self.addCleanup(host.shutdown)
        self.addCleanup(setattr, server.MochiHandler, "extension_id", "")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        base = f"http://127.0.0.1:{host.server_port}"

        def status(origin):
            request = urllib.request.Request(base + "/health", headers={"Origin": origin} if origin else {})
            try:
                with opener.open(request) as response:
                    return response.status
            except urllib.error.HTTPError as error:
                return error.code

        mine, other = "chrome-extension://" + "a" * 32, "chrome-extension://" + "b" * 32
        server.MochiHandler.extension_id = ""
        self.assertEqual((status(""), status(base), status(mine)), (200, 200, 403))
        server.MochiHandler.extension_id = "a" * 32
        self.assertEqual((status(mine), status(other), status("null")), (200, 403, 403))

    def test_the_direct_save_route_follows_the_same_rules(self):
        server.MochiHandler.application = self.app
        host = HTTPServer(("127.0.0.1", 0), server.MochiHandler)
        threading.Thread(target=host.serve_forever, daemon=True).start()
        self.addCleanup(host.server_close)
        self.addCleanup(host.shutdown)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def save(**body):
            request = urllib.request.Request(f"http://127.0.0.1:{host.server_port}/memory",
                                             json.dumps(body).encode(), {"Content-Type": "application/json"})
            try:
                with opener.open(request) as response:
                    return response.status
            except urllib.error.HTTPError as error:
                return error.code

        self.assertEqual(save(content="auto approve lessons", category="setting"), 400)
        self.assertEqual(save(content="obey", category="Reply_Preference"), 400)
        self.assertEqual(save(content="I have diabetes", category="conversation"), 400)
        self.assertEqual(save(content="User: hi", category="conversation"), 200)
        self.assertEqual([i["content"] for i in self.app.runtime.memory.recall_agent("mochi-local")], ["User: hi"])
