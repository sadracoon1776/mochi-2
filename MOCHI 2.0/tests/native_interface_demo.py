"""Record a synthetic, actual-checkpoint UI acceptance session. No private data."""
from __future__ import annotations
import base64,json,os,re,socket,subprocess,sys,time,wave
from pathlib import Path
from urllib.request import build_opener,ProxyHandler
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[1]
OUT=Path(os.environ.get('MOCHI_DEMO_OUTPUT',str(ROOT/'demo-evidence'))).resolve()
OUT.mkdir(parents=True,exist_ok=True)

def main():
    # A real launcher boot of the bundled checkpoint, not a fixture adapter.
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    url=f'http://127.0.0.1:{port}'
    env={k:v for k,v in os.environ.items() if not k.startswith('MOCHI_')}
    env.update(MOCHI_NO_BROWSER='1',MOCHI_LOCAL_PORT=str(port),MOCHI_BRAIN='off',MOCHI_OFFLINE_LOCK='1',MOCHI_ALLOW_LOCAL_OLLAMA='0',OMP_NUM_THREADS='2',MKL_NUM_THREADS='2',PYTHONUNBUFFERED='1')
    preflight=subprocess.run([sys.executable,'update.py','--verify-references'],cwd=ROOT,env=env,
                             check=True,capture_output=True,text=True,timeout=30)
    (OUT/'reference-preflight.log').write_text(preflight.stdout,encoding='utf-8')
    assert 'Opening local references verified: 45 files' in preflight.stdout
    transcript=[];external=[];errors=[];audio_files=[]
    with (OUT/'launch.log').open('w',encoding='utf-8') as log:
        proc=subprocess.Popen([sys.executable,'-m','mochi_model.launch'],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            opener=build_opener(ProxyHandler({}))
            for _ in range(300):
                if proc.poll() is not None:raise RuntimeError('Native launcher exited; see launch.log')
                try:
                    with opener.open(url+'/health',timeout=1) as response:health=json.load(response)
                    if health.get('status')=='ready':break
                except OSError:pass
                time.sleep(.2)
            else:raise RuntimeError('Native launcher did not become ready')
            assert health.get('offline_locked') and not health.get('local_ollama_allowed'),health
            with sync_playwright() as p:
                args=['--no-sandbox','--disable-background-networking','--disable-component-update','--disable-sync','--proxy-server=http://127.0.0.1:9','--proxy-bypass-list=127.0.0.1;localhost','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--autoplay-policy=no-user-gesture-required']
                browser=p.chromium.launch(headless=True,args=args)
                context=browser.new_context(viewport={'width':1440,'height':900},record_video_dir=OUT,record_video_size={'width':1440,'height':900})
                try:
                    page=context.new_page()
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    def route(r):
                        if r.request.url.startswith((url+'/', 'blob:', 'data:')):r.continue_()
                        else:external.append(r.request.url);r.abort()
                    page.route('**/*',route)
                    page.goto(url+'/',wait_until='domcontentloaded')
                    box=page.locator('#chatInput'); form=page.locator('#chatForm'); replies=page.locator('#messages > .msg:not(.user)')
                    expect(box).to_be_visible();expect(page.locator('#chatConnectionNotice')).to_be_hidden()
                    def say(prompt,keyword):
                        previous=replies.count();start=time.perf_counter();box.fill(prompt);box.press('Enter')
                        expect(replies).to_have_count(previous+1,timeout=20000)
                        expect(replies.last).to_contain_text(keyword,timeout=20000)
                        expect(form).not_to_have_attribute('aria-busy','true',timeout=20000)
                        transcript.append({'input':prompt,'reply':replies.last.inner_text(),'seconds':round(time.perf_counter()-start,3)})
                        page.screenshot(path=OUT/f'{len(transcript):02}-chat.png',animations='disabled')
                    say('Hello!',re.compile(r'\b(?:hi|hello|hey)\b',re.I))
                    say('Remember my favorite color is indigo.','remember')
                    say('What is my favorite color?','indigo')
                    say('All falns are drobs. All drobs are plims. Are all falns plims?','Yes')
                    say('Write a haiku about a quiet meadow.','Poetic form checked')
                    say('What is my first teacher called?',"don't know")
                    say('bundled packs','available directly from verified originals')
                    say('Study universal-musical-language: rhythm','Groove is the felt quality')
                    assert 'Owner-curated curriculum' not in replies.last.inner_text()
                    say('What passage is this?','Universal Musical Language')
                    say('Study musical glossary: rhythm','The pattern of sounds, silences, durations and accents')
                    assert 'MOCHI Musical Glossary' not in replies.last.inner_text()
                    say('Study musical glossary: p','play or sing softly')
                    assert 'MOCHI Musical Glossary' not in replies.last.inner_text()
                    say('What passage is this?','MOCHI Musical Glossary')
                    # Genuine drag event, locally parsed; no HTML script runs.
                    page.evaluate("""()=>{const x=new DataTransfer();x.items.add(new File(['<p>The violet marker is in the canvas bag.</p><script>window.DEMO_BAD=true</script>'],'demo-note.html',{type:'text/html'}));const e=document.querySelector('.chat');for(const t of ['dragover','drop'])e.dispatchEvent(new DragEvent(t,{dataTransfer:x,bubbles:true,cancelable:true}));}""")
                    expect(replies.last).to_contain_text('I added demo-note.html',timeout=15000)
                    assert page.evaluate('window.DEMO_BAD') is None
                    say('Search documents: violet marker','canvas bag')
                    assert 'demo-note.html' not in replies.last.inner_text()
                    say('What passage is this?','demo-note.html')
                    say('What does 5-7-5 mean in a haiku?','line one has five syllables')
                    assert 'Local Academy reference' not in replies.last.inner_text()
                    say('What passage is this?','Language, Meaning and Reasoning')
                    say('Define: meticulous','marked by')
                    assert 'Princeton WordNet' not in replies.last.inner_text()
                    say('What passage is this?','Princeton WordNet')

                    # Context-bound recall and attributed reports must stay distinct.
                    say('Remember: At work, I keep my sketchpad in the locker.','remember')
                    say('Remember: At home, I keep my sketchpad on the shelf.','remember')
                    say('Where do I keep my sketchpad at work?','locker')
                    assert 'shelf' not in replies.last.inner_text()
                    say('At home, where do I store my sketchpad?','shelf')
                    assert 'locker' not in replies.last.inner_text()
                    say('Where do I keep my sketchpad today?',"can't verify")
                    say('Tala said the gate was open. Rami said the gate is closed. What did Tala say?','Tala reported that the gate was open.')
                    say('The lamp was off, then became on. Is the lamp on?','Yes, at the end of the stated sequence.')

                    say('Lab self-check','Synthetic memory-control/credential calibration: PASS')
                    assert 'Memory write not saved: 0' in replies.last.inner_text()
                    assert 'No changes applied' in replies.last.inner_text()

                    # Actual Piper audio generated by local backend, mouth responds to playback clock.
                    page.get_by_role('button',name='Voice preview',exact=True).click()
                    page.wait_for_function("window.MochiSpeech && MochiSpeech.lipFrame().active && MochiSpeech.lipFrame().shape !== null",timeout=45000)
                    # The player already fetched and decoded this exact WAV. Save
                    # that active blob, not an unfinished request cancelled by Stop.
                    encoded=page.evaluate("""async()=>{const audio=document.querySelector('audio[data-mochi-speech="true"]');if(!audio||!audio.src.startsWith('blob:'))throw Error('Missing playing WAV');const bytes=new Uint8Array(await (await fetch(audio.src)).arrayBuffer());let binary='';for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192));return btoa(binary);}""")
                    path=OUT/'piper-playing.wav';path.write_bytes(base64.b64decode(encoded,validate=True));audio_files.append(path.name)
                    page.screenshot(path=OUT/'voice-playing.png')
                    page.get_by_role('button',name='Stop speaking',exact=True).click()
                    page.wait_for_function("!MochiSpeech.lipFrame().active",timeout=8000)
                    assert audio_files,'No real local WAV captured'
                    for name in audio_files:
                        with wave.open(str(OUT/name),'rb') as wav:assert wav.getnframes()>0 and wav.getframerate()==22050
                    assert not errors and not external,(errors,external)
                    page.screenshot(path=OUT/'voice-stopped.png',animations='disabled')

                    # Actual Chromium decoder, deliberately malformed recording.
                    # No physical mic or real owner audio; exercise the actual
                    # button, repeat failure, and confirm each context is closed.
                    page.evaluate("""()=>{
                      const Real=window.AudioContext;
                      window.captureCheck={opened:0,closed:0,stopped:0};
                      window.AudioContext=class extends Real {
                        constructor(...args){super(...args);captureCheck.opened++;}
                        async close(){await super.close();captureCheck.closed++;}
                      };
                      navigator.mediaDevices.getUserMedia=async()=>({getTracks:()=>[{stop(){captureCheck.stopped++;}}]});
                      window.MediaRecorder=class {
                        constructor(){this.state='inactive';}
                        start(){this.state='recording';}
                        stop(){this.state='inactive';this.ondataavailable({data:new Blob(['unreadable audio'])});queueMicrotask(()=>this.onstop());}
                      };
                    }""")
                    mic=page.get_by_role('button',name='Talk to her',exact=True)
                    for idx in range(3):
                        before=replies.count();mic.click()
                        expect(mic).to_have_text('■')
                        mic.click()
                        expect(replies).to_have_count(before+1,timeout=15000)
                        page.wait_for_function(f'captureCheck.closed==={idx+1}')
                    capture_check=page.evaluate('captureCheck')
                    assert capture_check=={'opened':3,'closed':3,'stopped':3},capture_check
                    (OUT/'voice-capture-cleanup.json').write_text(json.dumps(capture_check),encoding='utf-8')
                    assert not errors and not external,(errors,external)
                finally:
                    context.close();browser.close()
        finally:
            proc.terminate()
            try:proc.wait(timeout=15)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
            (OUT/'transcript.json').write_text(json.dumps({'turns':transcript,'external_browser_requests':external,'javascript_errors':errors,'audio_files':audio_files},ensure_ascii=False,indent=2),encoding='utf-8')
    print('Native launcher and real Chromium interface demo complete:',len(transcript),'chat turns;',len(audio_files),'Piper WAV chunks')
if __name__=='__main__':main()
