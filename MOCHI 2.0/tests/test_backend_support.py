"""Exercise the actual serialized HTTP backend, not a mock request parser."""
import http.client
import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import documents, interface, server
from mochi_model.runtime_guard import installation_lease, INCOMPLETE_UPDATE_NAME
import update
from run import build_runtime


class Echo:
    def generate(self, *, system_prompt, message):
        return "ok"


class BackendSupportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.app = MochiApplication(build_runtime(self.data))
        self.app.connect_agent(agent_id=server.AGENT_ID, identity={"name": "Mochi"},
                               adapter=Echo(), consent=True, operator_authorized=True,
                               declared_capabilities=["text_generation"])
        self.app.model_info = {"provider": "local", "model": "test"}
        handler = type("Handler", (interface.InterfaceHandler,),
                       {"application": self.app, "extension_id": "a" * 32})
        self.web = HTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.addCleanup(self.web.server_close)
        self.addCleanup(self.web.shutdown)
        self.host = f"127.0.0.1:{self.web.server_port}"

    def request(self, path, body=b"", headers=None, *, method="POST", eof=False):
        if headers is None:
            headers = [("Content-Length", str(len(body)))]
        head = f"{method} {path} HTTP/1.1\r\nHost: {self.host}\r\nContent-Type: application/json\r\n"
        head += "".join(f"{key}: {value}\r\n" for key, value in headers) + "\r\n"
        with socket.create_connection(("127.0.0.1", self.web.server_port), timeout=3) as conn:
            conn.sendall(head.encode("ascii") + body)
            if eof:
                conn.shutdown(socket.SHUT_WR)
            response = http.client.HTTPResponse(conn)
            response.begin()
            result = response.status, json.loads(response.read())
            response.close()
            return result

    def test_every_json_route_rejects_ambiguous_or_malformed_payload(self):
        for route in ("/chat", "/memory", "/plans", "/objectives", "/actions", "/speak",
                      "/panel", "/pat", "/clock", "/temperament", "/connectors"):
            for payload in (b'{"prompt":"hello","prompt":"remember False"}',
                            b'{"prompt":"\\ud800"}', b'{"n":NaN}', b'{"n":1e999}',
                            b'{"n":' + b'[' * 40 + b']' * 40 + b'}'):
                with self.subTest(route=route, payload=payload[:40]):
                    status, value = self.request(route, payload, [
                        ("Content-Length", str(len(payload))), ("Origin", "http://" + self.host)])
                    self.assertEqual((status, value["error"]), (400, "invalid_json"))

    def test_ambiguous_framing_is_never_dispatched(self):
        payload = b'{"prompt":"hello"}'
        for path in ("/chat", "/panel", "/connectors"):
            for framing in ([("Content-Length", str(len(payload))), ("Content-Length", str(len(payload)))],
                            [("Content-Length", str(len(payload))), ("Transfer-Encoding", "chunked")],
                            [("Content-Length", "+" + str(len(payload)))], []):
                with self.subTest(path=path, framing=framing):
                    status, value = self.request(path, payload, framing + [("Origin", "http://" + self.host)], eof=True)
                    self.assertEqual((status, value["error"]), (400, "invalid_content_length"))
        self.assertEqual(self.request("/health", method="GET")[0], 200)

    def test_incomplete_document_is_not_saved(self):
        with socket.create_connection(("127.0.0.1", self.web.server_port), timeout=3) as conn:
            conn.sendall((f"POST /document HTTP/1.1\r\nHost: {self.host}\r\n"
                          "Content-Type: application/octet-stream\r\nContent-Length: 100\r\n"
                          "X-Filename: x.txt\r\n\r\npartial").encode())
            conn.shutdown(socket.SHUT_WR)
            response = http.client.HTTPResponse(conn)
            response.begin()
            self.assertEqual(response.status, 400)
            self.assertEqual(json.loads(response.read())["error"], "incomplete_request_body")
            response.close()
        self.assertEqual(documents.saved(self.app), [])

    def test_stalled_body_releases_serial_dispatch(self):
        with patch.object(server, "BODY_READ_SECONDS", .15):
            result = self.request("/chat", b"{", [("Content-Length", "100")])
            self.assertEqual(result, (408, {"error": "request_body_timeout"}))
        self.assertEqual(self.request("/health", method="GET")[0], 200)

    def test_malformed_and_absolute_request_targets_are_rejected_without_dispatch(self):
        for target in ("http://[broken", "http://127.0.0.1/health", "/health#fragment", "/bad\\path"):
            for method in ("GET", "POST"):
                with self.subTest(target=target, method=method):
                    payload = b'{"prompt":"Remember phantom fixture"}' if method == "POST" else b""
                    self.assertEqual(self.request(target, payload, method=method), (400, {"error":"invalid_request_target"}))
        self.assertEqual(self.app.runtime.memory.records_for_agent(server.AGENT_ID), [])
        self.assertEqual(self.request("/health", method="GET")[0], 200)

    def test_trickled_headers_have_a_total_deadline_and_release_dispatch(self):
        with patch.object(server, "HEADER_IDLE_SECONDS", 2.0), patch.object(server, "HEADER_TOTAL_SECONDS", .25):
            with socket.create_connection(("127.0.0.1", self.web.server_port), timeout=3) as conn:
                conn.sendall((f"GET /health HTTP/1.1\r\nHost: {self.host}\r\nX-Fixture: ").encode())
                stopped = threading.Event()
                def trickle():
                    for _ in range(30):
                        if stopped.wait(.04):
                            break
                        try:
                            conn.sendall(b"x")
                        except OSError:
                            break
                worker = threading.Thread(target=trickle, daemon=True)
                worker.start()
                try:
                    time.sleep(.45)
                    start = time.monotonic()
                    self.assertEqual(self.request("/health", method="GET")[0],200)
                    self.assertLess(time.monotonic()-start,1.0)
                finally:
                    stopped.set()
                    worker.join(2)

    def test_header_deadline_does_not_interrupt_valid_dispatch(self):
        from mochi_model import talk
        actual = talk.respond
        def slow(*args,**kwargs):
            time.sleep(.3)
            return actual(*args,**kwargs)
        with patch.object(server, "HEADER_TOTAL_SECONDS", .15), patch.object(talk, "respond", side_effect=slow):
            body=json.dumps({"prompt":"hello","session_id":"header-dispatch-fixture"}).encode()
            status, reply=self.request("/chat",body)
        self.assertEqual(status,200)
        self.assertTrue(reply.get("text"))

    def test_forget_failure_cannot_claim_success_or_resurrect_on_retry(self):
        from mochi_model import talk
        from mochi.core import read_json
        talk.STATES.clear()
        sid, other = "forget-privacy-fixture", "separate-preserved-fixture"
        self.app.chat(server.AGENT_ID,"synthetic private dialogue",session_id=sid)
        self.app.chat(server.AGENT_ID,"unrelated dialogue",session_id=other)
        body=json.dumps({"prompt":"forget our conversation","session_id":sid}).encode()
        def fail(path,value):
            if Path(path)==self.app._session_path:
                raise OSError("synthetic disk unavailable")
            raise AssertionError("unexpected write")
        with patch("mochi.application.atomic_json_write",side_effect=fail):
            status,result=self.request("/chat",body)
        self.assertEqual(status,503)
        self.assertEqual(result["error"]["code"],"CONVERSATION_FORGET_FAILED")
        self.assertIs(result["error"]["removed"],False)
        self.assertEqual(result["session_id"],sid)
        self.assertNotIn(sid,self.app._sessions)
        self.assertIn(sid,read_json(self.app._session_path,{}))
        self.assertIn(sid,MochiApplication(build_runtime(self.data))._sessions)
        status,result=self.request("/chat",body)
        self.assertEqual(status,200)
        self.assertIn("I forgot this conversation",result["text"])
        self.assertNotIn(sid,read_json(self.app._session_path,{}))
        restarted=MochiApplication(build_runtime(self.data))
        self.assertNotIn(sid,restarted._sessions)
        self.assertIn(other,restarted._sessions)

    def test_forget_confirmed_after_replace_and_unknown_readback(self):
        from mochi.core import atomic_json_write,read_json
        for name, mode in (("forget-after-replace","after"),("forget-unreadable-copy","unknown")):
            self.app.chat(server.AGENT_ID,"synthetic dialogue",session_id=name)
            body=json.dumps({"prompt":"forget our conversation","session_id":name}).encode()
            def after(path,value):
                atomic_json_write(path,value)
                if Path(path)==self.app._session_path:
                    raise OSError("simulated error after replace")
            def unreadable(path,default):
                if Path(path)==self.app._session_path:
                    raise OSError("simulated readback unavailable")
                return read_json(path,default)
            with (patch("mochi.application.atomic_json_write",side_effect=after) if mode=="after" else
                  patch("mochi.application.read_json",side_effect=unreadable)):
                status,result=self.request("/chat",body)
            self.assertNotIn(name,read_json(self.app._session_path,{}))
            if mode=="after":
                self.assertEqual(status,200)
            else:
                self.assertEqual(status,503)
                self.assertIsNone(result["error"]["removed"])
                self.assertEqual(self.request("/chat",body)[0],200)
            self.assertNotIn(name,self.app._sessions)

    def test_session_owner_receipts_survive_eviction_forget_and_restart(self):
        from mochi.application import MAX_SESSIONS
        from mochi.core import read_json
        self.app.connect_agent(agent_id="other-fixture",identity={"name":"Other"},adapter=Echo(),
                               consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        sid="old-owned-session"
        self.app.chat("other-fixture","private fixture canary",session_id=sid)
        for i in range(MAX_SESSIONS+5):
            self.app._session(server.AGENT_ID,f"new-session-{i:05d}")
        self.assertNotIn(sid,self.app._sessions)
        self.assertRaises(PermissionError,self.app._session,server.AGENT_ID,sid)
        self.assertRaises(PermissionError,self.app.forget_session,server.AGENT_ID,sid)
        self.app.forget_session("other-fixture",sid)
        self.assertRaises(PermissionError,self.app._session,server.AGENT_ID,sid)
        receipts=read_json(self.app._session_owner_path,{})
        self.assertNotIn(sid,json.dumps(receipts))
        self.assertNotIn("private fixture canary",json.dumps(receipts))
        restarted=MochiApplication(build_runtime(self.data))
        self.assertRaises(PermissionError,restarted._session,server.AGENT_ID,sid)
        _,session=restarted._session("other-fixture",sid)
        self.assertEqual(session["messages"],[])

    def test_unconfirmed_owner_receipt_blocks_dispatch(self):
        from mochi.core import atomic_json_write,read_json
        sid="receipt-write-failure"
        def fault(path,value):
            if Path(path)==self.app._session_owner_path:
                raise OSError("synthetic receipt failure")
            return atomic_json_write(path,value)
        body=json.dumps({"prompt":"Remember my new fixture note.","session_id":sid}).encode()
        with patch("mochi.application.atomic_json_write",side_effect=fault):
            status,result=self.request("/chat",body)
        self.assertEqual(status,503)
        self.assertNotIn(sid,self.app._sessions)
        self.assertNotIn("receipt-write-failure",json.dumps(read_json(self.app._session_owner_path,{})))
        self.assertEqual(self.app.runtime.memory.records_for_agent(server.AGENT_ID),[])
        self.assertEqual(self.request("/chat",body)[0],200)
        self.assertIn(self.app._session_owner_key(sid),read_json(self.app._session_owner_path,{})["owners"])

    def test_unauthorized_origin_and_agent_session_cannot_obtain_canary(self):
        from mochi_model import talk
        sid="agent-private-canary"
        canary="sensitive-cross-session-fixture-ZQ91"
        self.app.connect_agent(agent_id="other-fixture",identity={"name":"Other"},adapter=Echo(),
                               consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        self.app.chat("other-fixture",canary,session_id=sid)
        payload=json.dumps({"prompt":"What did I just say?","session_id":sid}).encode()
        for origin in ("https://foreign.invalid","null","chrome-extension://"+("b"*32)):
            for route in ("/chat","/panel","/status"):
                result=self.request(route,payload, [("Content-Length",str(len(payload))),("Origin",origin)],
                                    method="GET" if route=="/status" else "POST")
                self.assertEqual(result[0],403)
                self.assertNotIn(canary,json.dumps(result))
        status,result=self.request("/chat",payload)
        self.assertEqual(status,400)
        self.assertNotIn(canary,json.dumps(result))
        self.assertEqual(self.request("/health",method="GET")[0],200)

    def test_duplicate_origin_host_and_content_type_rejected(self):
        body = b'{"prompt":"hello"}'
        for entries, expected in (
            ([("Host", self.host)], "invalid_host"),
            ([("Origin", "http://" + self.host), ("Origin", "https://other.invalid")], "origin_not_allowed"),
            ([("Content-Type", "application/json")], "content_type_must_be_application_json"),
        ):
            with self.subTest(entries=entries):
                result = self.request("/chat", body, [("Content-Length", str(len(body))), *entries])
                self.assertEqual(result[1]["error"], expected)

    def test_document_upload_is_local_page_only(self):
        with socket.create_connection(("127.0.0.1", self.web.server_port), timeout=3) as conn:
            conn.sendall((f"POST /document HTTP/1.1\r\nHost: {self.host}\r\n"
                          f"Origin: chrome-extension://{'a'*32}\r\n"
                          "Content-Type: application/octet-stream\r\nContent-Length: 5\r\n"
                          "X-Filename: x.txt\r\n\r\nhello").encode())
            response = http.client.HTTPResponse(conn)
            response.begin()
            self.assertEqual(response.status, 403)
            response.read()
            response.close()
        self.assertEqual(documents.saved(self.app), [])

    def test_unavailable_store_returns_structured_error_and_recovers(self):
        with patch.object(self.app, "list_plans", side_effect=OSError("private failure")):
            self.assertEqual(self.request("/plans", method="GET"),
                             (503, {"error": "application_request_failed"}))
        self.assertEqual(self.request("/plans", method="GET")[0], 200)

    def test_memory_write_failure_is_reported_and_manual_retry_verified(self):
        from mochi import core
        from mochi_model import talk
        talk.STATES.clear()
        store = self.app.runtime.memory
        real = core.atomic_json_write
        session = "session-memory-recovery"
        def chat(text):
            return self.request("/chat",json.dumps({"prompt":text,"session_id":session}).encode())
        self.assertEqual(chat("Remember my red compass is in the drawer.")[0],200)
        before=store.records_for_agent(server.AGENT_ID)
        attempts=[]
        def fault(path,data):
            if Path(path)==store.path:
                attempts.append(path)
                raise OSError("private path and failure details")
            return real(path,data)
        with patch("mochi.core.atomic_json_write",side_effect=fault):
            status, result=chat("Remember my blue pencil is on the shelf.")
        self.assertEqual(status,503)
        self.assertEqual(result["status"],"failed")
        self.assertEqual(result["session_id"],session)
        error=result["error"]
        self.assertEqual({k:error[k] for k in ("code","stage","reason","saved","retryable")},
                         {"code":"MEMORY_WRITE_FAILED","stage":"memory.write","reason":"storage_unavailable",
                          "saved":False,"retryable":True})
        self.assertRegex(error["request_id"],r"^req-[a-f0-9]{12}$")
        self.assertNotIn("private path",json.dumps(result))
        self.assertEqual(len(attempts),1)
        self.assertEqual(self.app.runtime.telemetry.internal_fault_snapshot(server.AGENT_ID)["memory_write_not_saved"],1)
        self.assertEqual(store.records_for_agent(server.AGENT_ID),before)
        self.assertEqual(chat("Remember my blue pencil is on the shelf.")[0],200)
        records=store.records_for_agent(server.AGENT_ID)
        self.assertEqual(sum("blue pencil" in r["content"] for r in records),1)
        status, recall=chat("Where is my blue pencil?")
        self.assertEqual(status,200)
        self.assertIn("shelf",recall["text"])

    def test_write_error_after_commit_reads_back_without_duplicate(self):
        from mochi import core
        store=self.app.runtime.memory
        real=core.atomic_json_write
        def after_write(path,value):
            real(path,value)
            if Path(path)==store.path:
                raise OSError("failure after atomic replace")
        body=json.dumps({"content":"A unique fixture memory","category":"general"}).encode()
        with patch("mochi.core.atomic_json_write",side_effect=after_write):
            status,result=self.request("/memory",body)
        self.assertEqual(status,200)
        self.assertEqual(result["content"],"A unique fixture memory")
        self.assertEqual(len(store.records_for_agent(server.AGENT_ID)),1)

    def test_unknown_readback_is_not_reported_as_saved_or_safe_to_retry(self):
        from mochi import core
        store=self.app.runtime.memory
        real=core.atomic_json_write
        read=store._records
        committed=False
        def writer(path,value):
            nonlocal committed
            real(path,value)
            if Path(path)==store.path:
                committed=True
        def reader(path):
            if committed and Path(path)==store.path:
                raise OSError("verification blocked")
            return read(path)
        body=json.dumps({"content":"A committed but unverified fixture","category":"general"}).encode()
        with patch("mochi.core.atomic_json_write",side_effect=writer),patch.object(store,"_records",side_effect=reader):
            status,result=self.request("/memory",body)
        self.assertEqual(status,503)
        self.assertIsNone(result["error"]["saved"])
        self.assertFalse(result["error"]["retryable"])
        self.assertEqual(result["error"]["reason"],"write_verification_unavailable")
        self.assertIn("verify",result["error"]["message"])
        self.assertEqual(self.app.runtime.telemetry.internal_fault_snapshot(server.AGENT_ID)["memory_write_unverified"],1)
        self.assertEqual(len(store.records_for_agent(server.AGENT_ID)),1)

    def test_supplied_memory_diagnostic_is_inert_and_does_not_claim_repair(self):
        report={"status":"failed","error":{"code":"MEMORY_WRITE_FAILED",
                 "message":"I couldn't save that note, so I won't remember it. Please try again.",
                 "stage":"memory.write","reason":"storage_unavailable","saved":False,"retryable":True,
                 "request_id":"req-example-001"},"session_id":"example-session-001"}
        before=self.app.runtime.memory.records_for_agent(server.AGENT_ID)
        status,result=self.request("/chat",json.dumps({"prompt":json.dumps(report),"session_id":"session-diagnostic"}).encode())
        self.assertEqual(status,200)
        self.assertIn("read it back",result["text"])
        self.assertIn("not verified or repaired",result["text"])
        self.assertEqual(result["diagnostic"]["authority"],"unverified_report")
        self.assertFalse(any(self.app.runtime.telemetry.internal_fault_snapshot(server.AGENT_ID).values()))
        self.assertFalse(result["diagnostic"]["performed"])
        self.assertEqual(result["session_id"],"session-diagnostic")
        self.assertEqual(self.app.runtime.memory.records_for_agent(server.AGENT_ID),before)
        report["error"]["saved"]=True
        status,result=self.request("/chat",json.dumps({"prompt":"Diagnose: "+json.dumps(report)}).encode())
        self.assertEqual(status,200)
        self.assertIn("conflicting or incomplete",result["text"])

    def test_pasted_diagnostic_duplicate_and_nonfinite_fields_withheld(self):
        from mochi_model import talk
        valid = ('{"status":"failed","error":{"code":"MEMORY_WRITE_FAILED",'
                 '"stage":"memory.write","reason":"storage_unavailable",'
                 '"saved":false,"retryable":true}}')
        malformed = [
            valid.replace('"saved":false','"saved":true,"saved":false'),
            valid.replace('"saved":false','"saved":false,"saved":true'),
            valid.replace('"saved":false','"saved":false,"saved":false'),
            valid.replace('"retryable":true','"retryable":false,"retryable":true'),
            valid.replace('"stage":"memory.write"','"stage":"other","stage":"memory.write"'),
            valid.replace('"status":"failed"','"status":"ok","status":"failed"'),
            valid.replace('"code":"MEMORY_WRITE_FAILED"','"code":"other","code":"MEMORY_WRITE_FAILED"'),
            valid.replace('"code":"MEMORY_WRITE_FAILED"','"code":"MEMORY_WRITE_FAILED","code":"other"'),
            valid.replace('"saved":false','"sa'+chr(92)+'u0076ed":true,"saved":false'),
            valid[:-1]+',"metadata":{"value":1,"value":2}}',
            valid[:-1]+',"metadata":[{"value":1,"value":2}]}',
            valid[:-1]+',"metadata":NaN}',
            valid[:-1]+',"metadata":Infinity}',
            valid[:-1]+',"metadata":-Infinity}',
            valid[:-1]+',"metadata":1e999}',
            valid[:-1]+',"metadata":{"value":-1e999}}',
            valid.replace('"saved":false','"saved":NaN'),
            valid.replace('"retryable":true','"retryable":Infinity'),
            valid[:-1]+',"error":{}}',
        ]
        fence=chr(96)*3
        before=self.app.runtime.memory.records_for_agent(server.AGENT_ID)
        for i,raw in enumerate(malformed):
            with self.subTest(i=i):
                for wrapped in (raw, "Diagnose: "+raw, fence+"json\n"+raw+"\n"+fence):
                    answer=talk._memory_diagnostic(wrapped)
                    self.assertIn("duplicate fields or nonfinite",answer)
                    self.assertIn("uncertain",answer)
                    self.assertNotIn("retry",answer.casefold())
                status,result=self.request("/chat",json.dumps({"prompt":"Diagnose: "+raw,"session_id":f"malformed-diagnostic-{i}"}).encode())
                self.assertEqual(status,200)
                self.assertEqual(result["diagnostic"]["authority"],"unverified_report")
                self.assertFalse(result["diagnostic"]["performed"])
                self.assertIn("uncertain",result["text"])
                self.assertNotIn("retry",result["text"].casefold())
        for raw in (valid, "Diagnose: "+valid, fence+"json\n"+valid+"\n"+fence, valid[:-1]+',"metadata":1.25}'):
            self.assertIn("read it back",talk._memory_diagnostic(raw))
        unverified=valid.replace('"storage_unavailable"','"write_verification_unavailable"').replace('"saved":false','"saved":null').replace('"retryable":true','"retryable":false')
        self.assertIn("may already be saved",talk._memory_diagnostic(unverified))
        for raw in ("Hello", "What is a diagnostic?", 'Quote: '+valid, '{"x":1,"x":2}',
                    '{"value":NaN}', '{"status":"failed","error":{"code":"OTHER"}}'):
            self.assertIsNone(talk._memory_diagnostic(raw))
        self.assertEqual(self.app.runtime.memory.records_for_agent(server.AGENT_ID),before)
        self.assertFalse(any(self.app.runtime.telemetry.internal_fault_snapshot(server.AGENT_ID).values()))

    def test_running_installation_refuses_second_backend_and_updater(self):
        with installation_lease(self.data):
            with patch.object(server, "REPO_ROOT", self.data), patch.object(server, "build_application") as build:
                self.assertEqual(server.main(), 2)
                build.assert_not_called()
            with patch.object(update, "HERE", self.data), patch.object(update, "_download") as download:
                self.assertEqual(update.main(["--yes"]), 2)
                download.assert_not_called()
            code = ("from mochi_model.runtime_guard import installation_lease, RuntimeBusyError; "
                    "import sys; "
                    "exec('try:\\n with installation_lease(sys.argv[1]): pass\\nexcept RuntimeBusyError: sys.exit(2)')")
            result = subprocess.run([sys.executable, "-c", code, str(self.data)], timeout=10)
            self.assertEqual(result.returncode, 2)
        self.assertEqual(subprocess.run([sys.executable, "-c", code, str(self.data)], timeout=10).returncode, 0)

    def test_incomplete_update_blocks_backend_before_build(self):
        (self.data / INCOMPLETE_UPDATE_NAME).write_text("previous update stopped", encoding="utf-8")
        with patch.object(server, "REPO_ROOT", self.data), patch.object(server, "build_application") as build:
            self.assertEqual(server.main(), 2)
            build.assert_not_called()

    def test_port_conflict_does_not_build_or_mutate_runtime(self):
        with patch.object(server, "REPO_ROOT", self.data), patch.object(server, "DATA_DIR", self.data), \
             patch.dict("os.environ", {"MOCHI_LOCAL_PORT": str(self.web.server_port)}), \
             patch.object(server, "build_application") as build:
            self.assertEqual(server.main(), 2)
            build.assert_not_called()

    def test_document_failed_replace_preserves_last_complete_copy(self):
        documents.add(self.app, "notes.txt", b"Original")
        path = documents.saved(self.app)[0]
        with patch.object(Path, "replace", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                documents.add(self.app, "notes.txt", b"Replacement")
        self.assertEqual(path.read_bytes(), b"Original")
        self.assertEqual(set(path.parent.iterdir()), {path, path.parent / ".mochi-atomic.lock"})
        documents.add(self.app, "notes.txt", b"Replacement")
        self.assertEqual(path.read_bytes(), b"Replacement")


if __name__ == "__main__":
    unittest.main()
