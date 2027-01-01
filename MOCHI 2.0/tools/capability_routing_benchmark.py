"""Matched loopback HTTP benchmark; synthetic roster, never live AI or cloud."""
import json, statistics, sys, threading, time
try:
    import resource
except ImportError:  # Windows: RSS not measured by this harness
    resource = None
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch
from urllib.request import urlopen

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"tests"))
sys.path.insert(0, str(ROOT))
from test_connector_settings import ConnectorSettingsTests
from mochi_model import brain

MODEL="fixture-local:latest"
class Roster(BaseHTTPRequestHandler):
    count=0
    available=True
    def log_message(self,*args): pass
    def do_GET(self):
        type(self).count+=1
        rc=200 if type(self).available and self.path=="/api/tags" else 503
        data=json.dumps({"models":[{"name":MODEL,"size":100}]} if rc==200 else {}).encode()
        self.send_response(rc)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)
def io():
    if not Path("/proc/self/io").exists(): return {}
    return {l.split(":")[0]:int(l.split(":")[1]) for l in Path("/proc/self/io").read_text().splitlines()}
def rss():
    if resource is None:
        return None
    scale=1024**2 if sys.platform=="darwin" else 1024
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/scale,2)
def files(d):
    return {str(p.relative_to(d)):p.read_bytes() for p in d.rglob("*") if p.is_file()}
def measure(fn,n):
    start=time.perf_counter();cpu=time.process_time(); prior=io();c0=Roster.count;times=[];correct=0;wrong_ready=0
    for i in range(n):
        t=time.perf_counter();ok,wrong=fn(i);times.append((time.perf_counter()-t)*1000)
        correct+=int(ok);wrong_ready+=int(wrong)
    after=io()
    return {"cases":n,"correct":correct,"wrong_ready":wrong_ready,"roster_http_requests":Roster.count-c0,
            "generation_calls":0,"wall_ms":round((time.perf_counter()-start)*1000,3),
            "cpu_ms":round((time.process_time()-cpu)*1000,3),"p50_ms":round(statistics.median(times),3),
            "p95_ms":round(sorted(times)[int(n*.95)-1],3),
            "process_write_bytes":after["write_bytes"]-prior["write_bytes"] if "write_bytes" in prior and "write_bytes" in after else None,
            "process_peak_rss_mib":rss()}
if __name__=="__main__":
    f=ConnectorSettingsTests();f.setUp()
    provider=HTTPServer(("127.0.0.1",0),Roster)
    thr=threading.Thread(target=provider.serve_forever,daemon=True);thr.start()
    try:
        with patch.object(brain,"URL",f"http://127.0.0.1:{provider.server_port}"), patch.object(brain,"_direct_cloud_call",side_effect=AssertionError("cloud forbidden")):
            def caps():
                with urlopen(f.url+"/capabilities",timeout=4) as r:
                    return json.load(r)["capabilities"]["local_ollama"]["state"]
            def selection(i):
                code,data=f.settings({"action":"select_local","model":MODEL})
                actual=caps()
                return code==200 and data["ordinary_mode"]=="local" and actual=="ready",False
            # Warm both local endpoint and provider; not measured.
            selection(-1)
            original=files(f.data)
            select=measure(selection,120)
            def recovery(i):
                Roster.available=(i%3!=1)
                with brain.provider_turn(): model=brain.model(f.app,"mochi-local")
                actual=caps()
                expected="ready" if Roster.available else "unavailable"
                return model==(MODEL if Roster.available else None) and actual==expected,actual=="ready" and not Roster.available
            recover=measure(recovery,90)
            out={"scope":"Actual loopback HTTP settings/readiness and synthetic local roster. No neural inference, no live provider, no owner data.",
                 "selection":select,"failure_recovery":recover,"durable_files_unchanged":original==files(f.data)}
            print(json.dumps(out,indent=2))
    finally:
        provider.shutdown();provider.server_close();thr.join();f.doCleanups()
