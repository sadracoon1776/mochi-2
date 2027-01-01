"""Weather tab uses only original visual effect controls; no live weather calls."""
import os,sys,tempfile,threading
from pathlib import Path
from http.server import HTTPServer
from unittest.mock import patch
from playwright.sync_api import expect,sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mochi.application import MochiApplication
from mochi_model import brain,interface
from run import build_runtime
class NoModel:
    def generate(self,**kwargs):raise AssertionError("Decorative effects cannot invoke a model")
def main():
    with tempfile.TemporaryDirectory(prefix="weather-tab-") as tmp,patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1"}):
        app=MochiApplication(build_runtime(Path(tmp)))
        app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        app.model_info={"provider":"local","model":"native-fixture"}
        server=HTTPServer(("127.0.0.1",0),type("WeatherHandler",(interface.InterfaceHandler,),{"application":app}))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=os.environ.get("MOCHI_TEST_CHROMIUM") or None,args=["--no-sandbox","--disable-background-networking","--proxy-server=http://127.0.0.1:9","--proxy-bypass-list=127.0.0.1;localhost","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
                page=browser.new_page(viewport={"width":1366,"height":850});url=f"http://127.0.0.1:{server.server_port}";posts=[];errors=[];external=[]
                page.on("request",lambda r:posts.append(r.url) if r.method=="POST" else None)
                page.on("pageerror",lambda error:errors.append(str(error)))
                def route(r):
                    if r.request.url.startswith((url+"/","data:","blob:")):r.continue_()
                    else:external.append(r.request.url);r.abort()
                page.route("**/*",route);page.goto(url+"/",wait_until="domcontentloaded")
                page.get_by_role("button",name="Settings",exact=True).click()
                appearance=page.locator("#mochi-appearance-settings");weather=page.locator("#mochi-weather-settings")
                expect(appearance).to_be_visible();expect(weather).to_be_hidden()
                for selector in ("#mochiOutfit","#liveToggle","#mapToggle",".mochi-motion-preview"):
                    expect(appearance.locator(selector)).to_have_count(1)
                for selector in ("#sakuraToggle","[data-style=waterfall]","[data-style=breeze]","[data-style=snow]","[data-petal=count]","[data-petal=speed]","[data-petal=swing]","[data-petal=size]"):
                    expect(weather.locator(selector)).to_have_count(1)
                    expect(page.locator(selector)).to_have_count(1)
                page.get_by_role("tab",name="Weather",exact=True).click()
                expect(weather).to_be_visible();expect(appearance).to_be_hidden()
                expect(weather).to_contain_text("Decorative local weather effects only")
                tree=page.locator("#mochiSakura")
                # Verify browser actually interpolates the independent background layer.
                def sample_tree():
                    return tree.evaluate("""el=>{const a=el.getAnimations()[0];if(!a)return null;const duration=a.effect.getTiming().duration,old=a.currentTime;a.pause();const poses=[0,.25,.48,.72,.99].map(t=>{a.currentTime=duration*t;return getComputedStyle(el).transform});a.currentTime=old;a.play();return {duration,poses,owners:el.getAnimations().length}}""")
                initial=sample_tree();assert initial["owners"]==1 and initial["duration"]==9000,initial
                assert len(set(initial["poses"]))>=4,initial
                assert tree.evaluate("el=>getComputedStyle(el).pointerEvents")=="none"
                weather.locator("#sakuraToggle").uncheck();expect(tree).to_be_hidden()
                assert tree.evaluate("el=>el.getAnimations().length")==0
                weather.locator("[data-style=breeze]").check()
                for key,val in (("count","60"),("speed","1.5"),("swing","0.36"),("size","1.1")):
                    weather.locator(f"[data-petal={key}]").fill(val)
                expect(page.locator(".falling-petal")).to_have_count(60)
                assert page.evaluate("PETALS.style")== "breeze"
                assert page.evaluate("PETALS.speed")==1.5
                assert abs(page.evaluate("PETALS.swing")-.36)<.001
                assert abs(page.evaluate("PETALS.size")-1.1)<.001
                weather.locator("#sakuraToggle").check();expect(tree).to_be_visible()
                tuned=sample_tree();assert tuned["owners"]==1 and 7000<tuned["duration"]<9000,tuned
                assert tuned["poses"]!=initial["poses"],(initial,tuned)
                page.emulate_media(reduced_motion="reduce")
                assert tree.evaluate("el=>el.getAnimations().length")==0
                assert tree.evaluate("el=>getComputedStyle(el).transform")=="none"
                page.emulate_media(reduced_motion="no-preference")
                assert sample_tree()["owners"]==1
                weather.locator("#sakuraToggle").uncheck()
                weather.locator("[data-style=snow]").check()
                assert page.evaluate("PETALS.style")=="snow"
                expect(page.locator(".falling-petal")).to_have_count(180)
                weather.locator("[data-petal=count]").fill("80")
                weather.locator("[data-style=waterfall]").check()
                assert page.evaluate("PETALS.style")=="waterfall"
                expect(page.locator(".falling-petal")).to_have_count(140)
                weather.locator("[data-style=breeze]").check()
                expect(weather.locator("[data-petal=count]")).to_have_value("60")
                expect(page.locator(".falling-petal")).to_have_count(60)
                weather.locator("[data-style=breeze]").uncheck()
                expect(page.locator(".falling-petal")).to_have_count(0)
                weather.locator("[data-style=breeze]").check()
                expect(page.locator(".falling-petal")).to_have_count(60)
                page.reload(wait_until="domcontentloaded")
                page.get_by_role("button",name="Settings",exact=True).click()
                page.get_by_role("tab",name="Weather",exact=True).click()
                expect(weather.locator("[data-style=breeze]")).to_be_checked()
                expect(weather.locator("[data-petal=count]")).to_have_value("60")
                expect(page.locator(".falling-petal")).to_have_count(60)
                expect(tree).to_be_hidden()
                weather.locator("#sakuraToggle").check();expect(tree).to_be_visible()
                reloaded=sample_tree();assert reloaded==tuned,(reloaded,tuned)
                weather.locator("[data-style=snow]").check()
                expect(weather.locator("[data-petal=count]")).to_have_value("80")
                expect(page.locator(".falling-petal")).to_have_count(80)
                assert sample_tree()==initial
                if shot:=os.environ.get("MOCHI_WEATHER_SCREENSHOT"):page.screenshot(path=shot)
                page.get_by_role("tab",name="Connectors",exact=True).click()
                expect(page.locator("#mochi-connector-settings")).to_be_visible()
                page.get_by_role("tab",name="Personality",exact=True).click()
                expect(page.locator("#mochi-personality-settings")).to_be_visible()
                page.get_by_role("tab",name="Appearance",exact=True).click()
                expect(appearance.locator("#mochiOutfit")).to_be_visible()
                expect(appearance.locator(".mochi-motion-preview")).to_be_visible()
                assert not posts,posts
                assert not errors,errors
                assert not external,external
                browser.close()
                print(f"Tree default: {initial}; tuned: {tuned}")
                print("PASS: four Settings tabs; existing visual weather controls, actual DOM effect counts, per-style values and cherry tree persist across reload; zero POST/network/model calls.")
        finally:server.shutdown();server.server_close()
if __name__=="__main__":main()
