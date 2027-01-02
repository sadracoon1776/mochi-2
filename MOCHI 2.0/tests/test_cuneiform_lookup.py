import json, unittest, tempfile
from pathlib import Path
from unittest.mock import patch
from mochi_model import cuneiform_lookup as lookup

class Tests(unittest.TestCase):
    def test_all_exact(self):
        rows=lookup._read_pack(Path(lookup.__file__).with_name('palette.json.zlib'))['entries']
        for row in rows:
            for query in [row['id'],row['name'],row['glyph'],*row['readings']]:
                result=lookup.lookup(query)
                self.assertEqual(result['status'],'sign_reference')
                self.assertIn(row,result['matches'])
                self.assertEqual(result['match_route'],'exact')
    def test_distinct_and_aliases(self):
        for a,b,same in [('ab','ap',True),('ab','ab₂',False),('gu','gu₂',False),('gu2','gu₂',True),('eb','ib',True)]:
            x=lookup.lookup(a);y=lookup.lookup(b)
            self.assertEqual(x['matches']==y['matches'],same)
        self.assertEqual(lookup.lookup('gu2')['match_route'],'ascii_subscript')
        self.assertEqual(lookup.lookup('AN')['matches'][0]['name'],'AN')
    def test_no_guessed_sentences(self):
        for q in ('a gu₂','an₂','ez₂','gú','this is a sentence','<script>','\x00','a'*65):
            self.assertIn(lookup.lookup(q)['status'],('not_found','invalid_query'))
    def test_return_does_not_change_cache(self):
        answer=lookup.lookup('gu');answer['matches'][0]['readings'].clear()
        self.assertIn('gu',lookup.lookup('gu')['matches'][0]['readings'])
    def test_corruption_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'bad.zlib';p.write_bytes(b'x'*lookup.PACK_BYTES)
            with self.assertRaises(ValueError):lookup._read_pack(p)
            p.write_bytes(b'x'*(lookup.PACK_BYTES+1))
            with self.assertRaises(ValueError):lookup._read_pack(p)
    def test_cache_loads_only_once(self):
        lookup._indexes.cache_clear()
        with patch.object(lookup,'_read_pack',wraps=lookup._read_pack) as call:
            for q in ('ab','gu','AN','xyz','am')*20:lookup.lookup(q)
            self.assertEqual(call.call_count,1)

    def test_compound_preserves_order_and_no_semantic_inference(self):
        r=lookup.lookup("o0002304")["matches"][0]
        self.assertEqual([ord(c) for c in r["glyph"]],[0x122A9,0x121B3])
        self.assertEqual(lookup.lookup(r["glyph"])["matches"],[r])
        self.assertNotEqual(lookup.lookup(r["glyph"][::-1])["matches"],[r])
        self.assertEqual(lookup.lookup("\ue000")["status"],"not_found")
        self.assertNotIn("translation",lookup.lookup("AN"))

    def test_http_local_only_no_persistence_or_provider(self):
        import hashlib, threading, os
        from http.server import HTTPServer
        from urllib.request import Request, build_opener, ProxyHandler
        from urllib.error import HTTPError
        from mochi.application import MochiApplication
        from mochi_model import brain, interface
        from run import build_runtime
        class NoModel:
            def generate(self,**kwargs):raise AssertionError("Unexpected provider")
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"0"}):
            root=Path(tmp);app=MochiApplication(build_runtime(root))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            app.model_info={"provider":"local","model":"fixture"}
            server=HTTPServer(("127.0.0.1",0),type("Handler",(interface.InterfaceHandler,),{"application":app}))
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            base=f"http://127.0.0.1:{server.server_port}";opener=build_opener(ProxyHandler({}))
            def snapshot():
                return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}
            def post(body,origin=base):
                headers={"Content-Type":"application/json"}
                if origin:headers["Origin"]=origin
                with opener.open(Request(base+"/cuneiform/sign",json.dumps(body).encode(),headers),timeout=5) as r:
                    self.assertEqual(r.headers["Cache-Control"],"no-store")
                    return json.load(r)
            try:
                before=snapshot()
                self.assertEqual(post({"query":"gu2"})["matches"][0]["glyph"],"𒄘")
                self.assertEqual(post({"query":"synthetic-not-a-sign-private-marker"})["matches"],[])
                for body,origin,code in (({"query":"gu"},None,403),({"query":"gu"},"https://example.invalid",403),({"query":"gu","model":True},base,400),({"query":"a"*2048},base,413)):
                    with self.assertRaises(HTTPError) as err:post(body,origin)
                    self.assertEqual(err.exception.code,code)
                with opener.open(base+"/cuneiform/font",timeout=5) as r:
                    self.assertEqual(r.headers["Content-Type"],"font/otf")
                    self.assertEqual(r.headers["Cross-Origin-Resource-Policy"],"same-origin")
                    self.assertEqual(hashlib.sha256(r.read()).hexdigest(),lookup.FONT_SHA)
                self.assertEqual(snapshot(),before)
            finally:
                server.shutdown();server.server_close();worker.join(timeout=3)

if __name__=='__main__':unittest.main()
