"""Actual Chromium acceptance of the existing three outfits and motion controls."""
import hashlib
import statistics
import os
import sys
import tempfile
import threading
from pathlib import Path
from http.server import HTTPServer
from unittest.mock import patch
from playwright.sync_api import expect,sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mochi.application import MochiApplication
from mochi_model import brain,interface
from run import build_runtime

class NoModel:
    def generate(self,**kwargs):
        raise AssertionError("Visual preview must never invoke the model")

def main():
    with tempfile.TemporaryDirectory(prefix="motion-settings-") as tmp,patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1"}):
        app=MochiApplication(build_runtime(Path(tmp)))
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        app.model_info={"provider":"local","model":"native-fixture"}
        server=HTTPServer(("127.0.0.1",0),type("MotionSettingsHandler",(interface.InterfaceHandler,),{"application":app}))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=os.environ.get("MOCHI_TEST_CHROMIUM") or None,
                    args=["--no-sandbox","--disable-background-networking","--proxy-server=http://127.0.0.1:9","--proxy-bypass-list=127.0.0.1;localhost","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
                page=browser.new_page(viewport={"width":1366,"height":850})
                url=f"http://127.0.0.1:{server.server_port}"
                errors=[];external=[];posts=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.on("request",lambda r:posts.append(r.url) if r.method=="POST" else None)
                def route(r):
                    if r.request.url.startswith((url+"/","data:","blob:")):r.continue_()
                    else:external.append(r.request.url);r.abort()
                page.route("**/*",route);page.goto(url+"/",wait_until="domcontentloaded")
                poses=page.evaluate("MochiPortrait.poseNames")
                emotions=page.evaluate("MochiPortrait.emotionNames")
                assert len(poses)==8 and len(emotions)>=12
                initial_mem=app.runtime.memory.records_for_agent("mochi-local")
                hashes={};pose_checks=0;emotion_checks=0;observed_intervals=[];rapid_checks=0
                outfits=("original","cozy","elegant")
                for index,outfit in enumerate(outfits):
                    # Brain uses the *same* connector controls, then restores
                    # the original settings layout, never cloning settings.
                    page.get_by_role("button",name="Brain",exact=True).click()
                    expect(page.locator("#mochi-mini-desktop #mochi-connector-settings")).to_be_visible()
                    page.get_by_role("button",name="Settings",exact=True).click()
                    expect(page.locator("#settingsPanel")).to_be_visible()
                    expect(page.locator("#mochi-mini-desktop")).to_be_hidden()
                    expect(page.locator("#settingsPanel #mochi-connector-settings")).to_have_count(1)
                    select=page.get_by_label("Mochi outfit")
                    expect(select.locator("option")).to_have_count(3)
                    assert [o["value"] for o in select.locator("option").evaluate_all("(nodes)=>nodes.map(o=>({value:o.value}))")]==["original","cozy","elegant"]
                    if select.input_value()!=outfit:
                        select.select_option(outfit)
                        page.wait_for_url(url+("/" if outfit=="original" else "/?outfit="+outfit),wait_until="domcontentloaded",timeout=30000)
                        page.get_by_role("button",name="Settings",exact=True).click()
                    expect(page.get_by_label("Mochi outfit")).to_have_value(outfit)
                    page.wait_for_function("MochiPortrait.getCurrentCel()==='resting'")
                    hashes[outfit]=hashlib.sha256(page.locator('img[data-pose="resting"]').get_attribute("src").encode()).hexdigest()
                    if outfit!="original":
                        from mochi_model.wardrobe import _bundle
                        expected=_bundle(outfit)
                        for pose in poses:
                            assert page.locator(f'img[data-pose="{pose}"]').get_attribute("src")==("data:image/webp;base64,"+expected[pose]["data"])
                    page.evaluate("""() => {
                      const node=document.getElementById('character');
                      window.__motionFrames=[];
                      window.__motionObserver=new MutationObserver(()=>{
                        const cel=node.dataset.mochiCel;
                        const old=window.__motionFrames.at(-1);
                        if(cel&&(!old||old.cel!==cel))window.__motionFrames.push({cel,t:performance.now()});
                      });
                      window.__motionObserver.observe(node,{attributes:true,attributeFilter:['data-mochi-cel']});
                    }""")
                    stacks=page.evaluate("CEL_STACKS")
                    for label in ("Live motion","Show body map"):
                        expect(page.get_by_text(label,exact=True)).to_be_visible()
                    page.get_by_role("tab",name="Weather",exact=True).click()
                    for label in ("Waterfall","Breeze","Snowfall","Cherry tree"):
                        expect(page.get_by_text(label,exact=True)).to_be_visible()
                    for key in ("count","speed","swing","size"):
                        expect(page.locator(f'input[data-petal="{key}"]')).to_be_visible()
                    page.get_by_role("tab",name="Appearance",exact=True).click()
                    # Use the actual existing live toggle, no new artwork.
                    live=page.locator("#liveToggle")
                    if live.is_checked():live.uncheck()
                    dropdown=page.get_by_label("Existing motion or expression")
                    expect(dropdown.locator("option")).to_have_count(len(poses)+len(emotions))
                    for pose in poses:
                        if pose=="resting":continue
                        dropdown.select_option("pose:"+pose)
                        page.evaluate("window.__motionFrames=[]")
                        page.get_by_role("button",name="Preview motion").click()
                        page.wait_for_function("(pose)=>MochiPortrait.getCurrentCel()===pose",arg=pose,timeout=12000)
                        assert page.evaluate("MochiPortrait.getAnimationPhase()")=="hold"
                        entered=page.evaluate("window.__motionFrames")
                        expected=[*stacks[pose],pose]
                        assert [item["cel"] for item in entered][-len(expected):]==expected,(outfit,pose,entered,expected)
                        observed_intervals.extend(b["t"]-a["t"] for a,b in zip(entered,entered[1:]))
                        page.evaluate("window.__motionFrames=[]")
                        page.get_by_role("button",name="Return to resting").click()
                        page.wait_for_function("MochiPortrait.getCurrentCel()==='resting'")
                        assert page.evaluate("MochiPortrait.getAnimationPhase()")=="rest"
                        returned=page.evaluate("window.__motionFrames")
                        expected_back=[*reversed(stacks[pose]),"resting"]
                        assert [item["cel"] for item in returned][-len(expected_back):]==expected_back,(outfit,pose,returned,expected_back)
                        observed_intervals.extend(b["t"]-a["t"] for a,b in zip(returned,returned[1:]))
                        pose_checks+=1
                    chosen=emotions if outfit=="original" else [name for name in ("excited","sad","embarrassed","love") if name in emotions]
                    profiles=page.evaluate("MochiPortrait.emotionProfiles")
                    aliases={"affectionate":"love","anticipation":"thinking","confused":"curious","relieved":"comfortable"}
                    for emotion in chosen:
                        dropdown.select_option("emotion:"+emotion)
                        page.get_by_role("button",name="Preview motion").click()
                        target=profiles[aliases.get(emotion,emotion)]["pose"]
                        page.wait_for_function("(pose)=>MochiPortrait.getCurrentCel()===pose",arg=target,timeout=12000)
                        page.get_by_role("button",name="Return to resting").click()
                        page.wait_for_function("MochiPortrait.getCurrentCel()==='resting'")
                        emotion_checks+=1
                    # Interrupt several real tracks faster than one cel
                    # interval, then return to rest. No stale timer may land
                    # us in an earlier pose after the hold window.
                    page.evaluate("""() => {
                      window.__motionFrames=[];
                      MochiPortrait.setPose('joyful_bounce');
                      setTimeout(()=>MochiPortrait.setPose('thinking'),45);
                      setTimeout(()=>MochiPortrait.setPose('dreamy'),90);
                    }""")
                    page.wait_for_function("MochiPortrait.getCurrentCel()==='dreamy'",timeout=12000)
                    page.get_by_role("button",name="Return to resting").click()
                    page.wait_for_function("MochiPortrait.getCurrentCel()==='resting'")
                    page.wait_for_timeout(5300)
                    assert page.evaluate("MochiPortrait.getCurrentPose()")=="resting"
                    rapid_checks+=1
                    # One actual natural automatic idle return per outfit.
                    dropdown.select_option("pose:joyful_bounce")
                    page.get_by_role("button",name="Preview motion").click()
                    page.wait_for_function("MochiPortrait.getCurrentCel()==='joyful_bounce'",timeout=12000)
                    page.wait_for_function("MochiPortrait.getCurrentCel()==='resting'",timeout=12000)
                    live.check()
                    if index+1<len(outfits):
                        dropdown.select_option("pose:joyful_bounce")
                        # Observe exact first intermediate within Chromium
                        # so a delayed Playwright poll cannot miss the 155ms
                        # cel; use the existing selector's change handler.
                        page.evaluate("""([first,next])=>{
                          const node=document.getElementById('character');
                          const observer=new MutationObserver(()=>{
                            if(MochiPortrait.getCurrentCel()===first){
                              observer.disconnect();
                              const select=document.getElementById('mochiOutfit');
                              select.value=next;select.dispatchEvent(new Event('change',{bubbles:true}));
                            }
                          });
                          observer.observe(node,{attributes:true,attributeFilter:['data-mochi-cel']});
                          MochiPortrait.setPose('joyful_bounce');
                        }""",[stacks["joyful_bounce"][0],outfits[index+1]])
                        page.wait_for_url(url+"/?outfit="+outfits[index+1],wait_until="domcontentloaded",timeout=30000)
                        page.wait_for_function("MochiPortrait.getCurrentCel()==='resting'",timeout=12000)
                    else:
                        page.get_by_role("button",name="Settings",exact=True).click()
                    expect(page.locator("#messages > .msg")).to_have_count(0)
                assert len(set(hashes.values()))==3,hashes
                assert not posts,posts
                assert not errors,errors
                assert not external,external
                assert app.runtime.memory.records_for_agent("mochi-local")==initial_mem
                if screenshot:=os.environ.get("MOCHI_POSE_SCREENSHOT"):
                    page.get_by_role("button",name="Settings",exact=True).click()
                    page.screenshot(path=screenshot)
                browser.close()
                print(f"PASS: 3 distinct original/cozy/elegant outfits, {pose_checks} complete ordered cel transits, {emotion_checks} emotion previews, 3 automatic returns, {rapid_checks} rapid interruptions and two costume switches during animation, no POST/provider/memory writes.")
                ordered=sorted(observed_intervals)
                print(f"Headless DOM cel interval sample n={len(ordered)} median={statistics.median(ordered):.1f}ms p95={ordered[int(.95*(len(ordered)-1))]:.1f}ms max={max(ordered):.1f}ms; not a GPU smoothness measurement.")
        finally:server.shutdown();server.server_close()
if __name__=="__main__":main()
