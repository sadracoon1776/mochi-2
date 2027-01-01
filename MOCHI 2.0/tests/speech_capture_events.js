// Exercise the actual microphone callback using deterministic browser API doubles.
// Includes decode rejection, recorder startup failure, successful cycles, and page departure.
const fs=require('fs'), vm=require('vm'), assert=require('assert/strict'), path=require('path');
const classic=process.argv[2]==='--classic';
const raw=fs.readFileSync(classic ? path.join(__dirname,'../mochi_model/chat.html') : process.argv[2] || path.join(__dirname,'../mochi_model/bridge.js'),'utf8');
const start=raw.indexOf(classic?'function wav(samples, rate)':'  function wav(samples, rate)');
const end=raw.indexOf(classic?'\nstate.messages.forEach':"  talk.className = 'tool';", start);
assert(start>=0 && end>start);
let counts={opened:0,closed:0,tracks:0,stopped:0,uploads:0,said:0};
let activeRecorder, click, button={textContent:'',addEventListener:(event,fn)=>{assert.equal(event,'click');click=fn;}}, mode='invalid', errors=[], events={}, timer=0;
class AudioContext {
 constructor(){counts.opened++;}
 async decodeAudioData(){if(mode==='invalid')throw Error('invalid audio');return {duration:.1};}
 async close(){counts.closed++;}
}
class OfflineAudioContext {
 createBufferSource(){return {connect(){},start(){},disconnect(){},buffer:null};}
 async startRendering(){return {getChannelData:()=>new Float32Array(1600)};}
}
class MediaRecorder {
 constructor(){if(mode==='construct-error')throw Error('unable');this.state='inactive';activeRecorder=this;}
 start(){if(mode==='start-error')throw Error('unable');this.state='recording';}
 stop(){if(this.state==='inactive')throw Error('inactive');this.state='inactive';this.ondataavailable?.({data:new Blob(['abc'])});queueMicrotask(()=>this.onstop?.());}
}
const context=vm.createContext({AudioContext,OfflineAudioContext,MediaRecorder,AbortController,Blob,DataView,ArrayBuffer,Math,Number,
 navigator:{mediaDevices:{async getUserMedia(){counts.tracks++;return {getTracks:()=>[{stop(){counts.stopped++;}}]};}}},
 window:{addEventListener:(e,f)=>events[e]=f},setTimeout:()=>++timer,clearTimeout(){}, 
 addButton:(a,b,c,d)=>{click=()=>d(button);return button;},form:{},hush(){},show(x){errors.push(x);},
 async say(){counts.said++;},async upload(){counts.uploads++;return 'test';},
 $:id=>{assert.equal(id,'talk');return button;},add:(who,error)=>{assert.equal(who,'mochi');errors.push(error);},
 async send(route){assert.equal(route,'/listen');counts.uploads++;return 'test';}});
vm.runInContext('let recorder=null, micPending=false,busy=false;'+raw.slice(start,end),context);
const settle=()=>new Promise(setImmediate);
async function cycle(m){mode=m;await click();await click();await settle();await settle();}
(async()=>{
 for(let i=0;i<30;i++)await cycle('invalid');
 console.log('decode failures',JSON.stringify(counts));
 {
  assert.equal(counts.opened,counts.closed);assert.equal(counts.tracks,counts.stopped);
  for(const m of ['construct-error','start-error']){mode=m;await click();await settle();}
  assert.equal(counts.tracks,counts.stopped);
  for(let i=0;i<100;i++)await cycle('valid');
  assert.equal(counts.uploads,100);
  mode='valid';await click();activeRecorder.onerror();await settle();
  assert.equal(counts.tracks,counts.stopped);
  mode='valid';await click();activeRecorder.ondataavailable({data:new Blob([new Uint8Array(8*1024*1024+1)])});await settle();
  assert.equal(counts.tracks,counts.stopped);assert.equal(counts.uploads,100);
  assert.equal(counts.said,100);assert.equal(counts.opened,counts.closed);assert.equal(counts.tracks,counts.stopped);
  mode='valid';await click();events.pagehide();await settle();assert.equal(counts.tracks,counts.stopped);events.pageshow();
  console.log('all cycles',JSON.stringify(counts));
 }
})().catch(e=>{console.error(e);process.exitCode=1;});
