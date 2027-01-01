"""An ambiguous pack cannot publish a contradictory identity or review status."""
import hashlib
import io
import json
import os
import tempfile
import threading
import unittest
import warnings
import zipfile
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler

from mochi.application import MochiApplication
from mochi_model import brain, interface, packs
from run import build_runtime

M = '{"format":"mochi-knowledge-pack/1","id":"fixture-book","title":"Fixture Book"}'
K = '{"topic":"Green box","status":"unchecked_science","source":"fixture","text":"Synthetic green box.","review":true}'
S = '{"title":"Chapter 1","text":"Synthetic chapter."}'
NAMES = ("manifest.json", "knowledge.jsonl", "speech_chunks.jsonl")


def archive(manifest=M, knowledge=K, speech=S, extra=()):
    output = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(output, "w") as z:
            for name, value in zip(NAMES, (manifest, knowledge, speech)):
                z.writestr(name, value)
            for name, value in extra:
                z.writestr(name, value)
    return output.getvalue()


def duplicate(row, field):
    return row[:-1] + "," + field + "}"


def bad_cases():
    for key in ('"id":"other"', '"title":"Wrong"', '"format":"mochi-knowledge-pack/1"',
                '"id":"fixture-book"', '"\\u0069d":"fixture-book"'):
        yield "manifest-" + key, archive(manifest=duplicate(M, key))
    named = M.replace('pack/1','pack/2')[:-1]+',"retrieval_scope":"named"}'
    yield "scope", archive(manifest=duplicate(named, '"retrieval_scope":"named"'))
    yield "aliases", archive(manifest=duplicate(duplicate(named, '"aliases":[]'), '"aliases":[]'))
    for field in ('"review":false', '"review":true', '"status":"author_account"',
                  '"source":"wrong"', '"text":"different"', '"topic":"different"',
                  '"\\u0072eview":false'):
        yield "knowledge-" + field, archive(knowledge=duplicate(K, field))
    yield "nested", archive(knowledge=duplicate(K, '"ignored":{"k":1,"k":2}'))
    for field in ('"title":"duplicate"', '"text":"different"', '"keywords":[]'):
        if field.startswith('"keywords"'):
            yield "speech-" + field, archive(speech=duplicate(duplicate(S,field),field))
        else:
            yield "speech-" + field, archive(speech=duplicate(S,field))
    for name, value in zip(NAMES,(M,K,S)):
        yield "duplicate-" + name, archive(extra=((name,value),))
    yield "changed-member", archive(extra=(("knowledge.jsonl",K.replace("true","false")),))


def snapshot(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


class PackIntakeIntegrity(unittest.TestCase):
    def test_malformed_archives_rejected_before_any_admission(self):
        for name, raw in bad_cases():
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Duplicate"):
                packs._decode_pack(raw)

    def test_originals_and_valid_review_status(self):
        for value, expected in (("true",True),("false",False),("null",True),("0",True),('"false"',True)):
            with self.subTest(value=value):
                self.assertIs(packs._decode_pack(archive(knowledge=K.replace("true",value)))["knowledge"][0]["review"], expected)
        self.assertFalse(packs._decode_pack(archive(knowledge=K.replace(',"review":true','')))["knowledge"][0]["review"])
        self.assertEqual(packs._decode_pack(archive(knowledge=K+"\n"+K))["id"],"fixture-book")
        for ident in packs.BUNDLED_PACKS:
            with self.subTest(ident=ident):
                self.assertIsNotNone(packs._bundled_pack(ident))

    def test_http_refusal_preserves_every_existing_file_and_valid_installs(self):
        class NoModel:
            def generate(self, **_):
                raise AssertionError("Pack admission should not invoke a provider.")
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"0"}):
            root=Path(tmp)
            app=MochiApplication(build_runtime(root))
            app.connect_agent(agent_id="mochi-local", identity={"name":"Mochi"},
                              adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,
                              declared_capabilities=["text_generation"])
            app.model_info={"provider":"local","model":"native-test"}
            server=HTTPServer(("127.0.0.1",0),type("Handler",(interface.InterfaceHandler,),{"application":app}))
            worker=threading.Thread(target=server.serve_forever,daemon=True); worker.start()
            opener=build_opener(ProxyHandler({})); base=f"http://127.0.0.1:{server.server_port}"
            def post(body):
                request=Request(base+"/document",body,{"Content-Type":"application/octet-stream","X-Filename":"fixture.zip"})
                try:
                    with opener.open(request, timeout=5) as reply: return reply.status,json.load(reply)
                except HTTPError as exc:
                    return exc.code,json.load(exc)
            try:
                before=snapshot(root)
                for name,raw in bad_cases():
                    with self.subTest(empty=name):
                        code,response=post(raw)
                        self.assertEqual(code,400)
                        self.assertIn("Duplicate",response["error"])
                        self.assertEqual(snapshot(root),before)
                code,response=post(archive())
                self.assertEqual(code,200)
                self.assertIn("1 held back",response["text"])
                installed=snapshot(root)
                for name,raw in bad_cases():
                    with self.subTest(installed=name):
                        self.assertEqual(post(raw)[0],400)
                        self.assertEqual(snapshot(root), installed)
                self.assertIn("Nothing was rewritten",post(archive())[1]["text"])
                self.assertEqual(snapshot(root), installed)
                self.assertEqual(len(packs.saved(app)),1)
                path,decoded=packs.saved(app)[0]
                self.assertTrue(decoded["knowledge"][0]["review"])
                # Invalid owner-local persisted metadata remains untouched, skipped rather than used.
                raw=path.read_text().replace('"review": true','"review": true, "review": false')
                path.write_text(raw)
                malformed=snapshot(root)
                self.assertEqual(packs.saved(app),[])
                self.assertEqual(snapshot(root),malformed)
                self.assertEqual(path.read_text(),raw)
            finally:
                server.shutdown(); server.server_close(); worker.join(timeout=3)
