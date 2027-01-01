"""Observational headless DOM/heap counters; no hardware memory/GPU guarantee."""
import base64,json,os,sys,tempfile,threading
from pathlib import Path
from http.server import HTTPServer
from unittest.mock import patch
from playwright.sync_api import expect,sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mochi.application import MochiApplication
from mochi_model import brain,interface
from run import build_runtime
class NoModel:
    def generate(self,**kwargs):raise AssertionError("Visual tool navigation must not call a model")
def main():
    with tempfile.TemporaryDirectory(prefix="desktop-resources-") as tmp,patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1"}):
        app=MochiApplication(build_runtime(Path(tmp)))
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        app.model_info={"provider":"local","model":"native-fixture"}
        server=HTTPServer(("127.0.0.1",0),type("ResourceHandler",(interface.InterfaceHandler,),{"application":app}))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=os.environ.get("MOCHI_TEST_CHROMIUM") or None,args=["--no-sandbox","--disable-background-networking","--proxy-server=http://127.0.0.1:9","--proxy-bypass-list=127.0.0.1;localhost","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
                page=browser.new_page(viewport={"width":1366,"height":850});url=f"http://127.0.0.1:{server.server_port}";errors=[];external=[];posts=[]
                page.on("pageerror",lambda e:errors.append(str(e)));page.on("request",lambda r:posts.append(r.url) if r.method=="POST" else None)
                def route(r):
                    if r.request.url.startswith((url+"/","data:","blob:")):r.continue_()
                    else:external.append(r.request.url);r.abort()
                page.route("**/*",route)
                # Test-only wrapper observes ownership/revocation of actual
                # object URLs; it does not alter production control flow.
                page.add_init_script("""(() => {
                  window.__localBlobs=new Set();
                  const create=URL.createObjectURL.bind(URL), revoke=URL.revokeObjectURL.bind(URL);
                  URL.createObjectURL=(...args)=>{const value=create(...args);window.__localBlobs.add(value);return value;};
                  URL.revokeObjectURL=value=>{window.__localBlobs.delete(value);return revoke(value);};
                })();""")
                page.goto(url+"/",wait_until="domcontentloaded");page.wait_for_function("MochiPortrait.getCurrentCel()==='resting'")
                board=page.locator("#mochi-mini-desktop");nav=lambda label:page.get_by_role("button",name=label,exact=True).click()
                # Warm the same existing controls and close them; later counts
                # compare this active tab to itself, rather than a cold page.
                nav("Voice settings");nav("Brain");nav("Settings");page.get_by_role("tab",name="Weather").click();nav("Settings")
                cdp=page.context.new_cdp_session(page)
                def sample():
                    cdp.send("HeapProfiler.collectGarbage")
                    return {"heap":cdp.send("Runtime.getHeapUsage"),"dom":cdp.send("Memory.getDOMCounters"),
                        "ui":page.evaluate("""()=>({
                          images:document.images.length,
                          canvases:document.querySelectorAll('#character canvas.live-canvas').length,
                          active:document.querySelectorAll('#character img[data-pose].active').length,
                          chats:document.querySelectorAll('#chatForm').length,
                          desks:document.querySelectorAll('#mochi-mini-desktop').length,
                          connectors:document.querySelectorAll('#mochi-connector-settings').length,
                          blobs:window.__localBlobs.size
                        })""")}
                page.wait_for_timeout(1000);before=sample()
                samples=[]
                for batch in range(2):
                    for _ in range(5):
                        for label in ("Dictionary","Convert","Translation","Voice settings","Brain"):
                            nav(label)
                            expect(board).to_be_visible()
                        nav("Settings");page.get_by_role("tab",name="Weather").click();nav("Settings")
                    # Open/close and replace real image previews. Each object
                    # URL must be released before another image or tool is shown.
                    png=base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aN1sAAAAASUVORK5CYII=")
                    for i in range(10):
                        page.evaluate("""([name,bytes])=>MochiDesktop.image(new File([new Uint8Array(bytes)],name,{type:'image/png'}))""",[f"fixture{i}.png",list(png)])
                        expect(board.get_by_role("button",name="Enlarge image")).to_be_visible()
                        if i%2==0:
                            board.get_by_role("button",name="Enlarge image").click()
                            page.get_by_role("button",name="Close image").click()
                        nav("Dictionary");page.get_by_role("button",name="Close tool").click()
                        assert page.evaluate("window.__localBlobs.size")==0
                    # Existing single pose owner repeatedly interrupts its own
                    # transitions; wait beyond the old hold timers before GC.
                    page.evaluate("""async()=>{
                        for(let i=0;i<30;i++){
                            MochiPortrait.setPose(['joyful_bounce','dreamy','thinking','bashful'][i%4]);
                            await new Promise(r=>setTimeout(r,30));
                        }
                        MochiPortrait.setPose('resting');
                    }""")
                    page.wait_for_function("MochiPortrait.getCurrentPose()==='resting' && MochiPortrait.getCurrentCel()==='resting'")
                    page.wait_for_timeout(5500)
                    assert page.evaluate("MochiPortrait.getCurrentPose()")=="resting"
                    samples.append(sample())
                after=sample()
                print(json.dumps({"before":before,"batches":samples,"after":after},sort_keys=True))
                for k in ("images","canvases","active","chats","desks","connectors","blobs"):
                    assert all(before["ui"][k]==row["ui"][k] for row in samples+[after]),(k,before,after)
                assert after["ui"]["active"]==1 and after["ui"]["chats"]==after["ui"]["desks"]==1 and after["ui"]["blobs"]==0
                assert not errors,errors
                assert not external,external
                assert not posts,posts
                browser.close()
                print("PASS: two batches of 30 pane cycles, 10 local images with URL cleanup, 30 rapid pose changes each, stable actual image/canvas/active-owner/single-chat counts; observational CDP heap and DOM only.")
        finally:server.shutdown();server.server_close()
if __name__=="__main__":main()
