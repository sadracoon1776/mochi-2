// Isolated event-level regression for actual served upload handlers.
// Does not stand in for the separate Chromium smoke.
const fs=require("fs"),vm=require("vm"),assert=require("assert/strict");
class Element {
  constructor(){this.events={};this.files=[];}
  addEventListener(type,fn){(this.events[type]??=[]).push(fn)}
  appendChild(){}
  setAttribute(){}
  closest(){return this.zone}
  fire(type,event={}){for(const cb of this.events[type]||[]) cb(event)}
}
function setup(path, fallback){
  const document=new Element(), zone=new Element(),form=new Element(),log=new Element(),picker=new Element();
  form.zone=zone;document.createElement=()=>picker;
  const messages=[],uploads=[],previews=[];
  const upload=async(path,file,headers)=>{
    assert.equal(path,"/document");
    assert.equal(headers["X-Filename"],encodeURIComponent(file.name));
    uploads.push(file.name);
    return "I added "+file.name;
  };
  const ctx=vm.createContext({document,form,window:{MochiDesktop:{file:(name)=>previews.push(name),link:(url)=>{previews.push(url);return true;}}},show:x=>messages.push(x),upload,send:upload,add:(_who,x)=>messages.push(x),
    $:id=>({file:picker,form,log}[id]),busy:false,recorder:null,micPending:false,encodeURIComponent});
  let src=fs.readFileSync(path,"utf8");
  if(fallback)src=src.slice(src.indexOf("async function importDocument(file)"),src.indexOf('$("file").addEventListener("change"')<0?0:src.indexOf("// The recording is turned into"));
  else src=src.slice(src.indexOf("  const picker = document.createElement('input');"),src.indexOf("  const send = box.nextElementSibling;"));
  vm.runInContext(src,ctx);
  const dropZone=fallback?log:zone;
  function event(files,types=["Files"]){return{dataTransfer:{files,types,getData:()=>"https://example.invalid/ref"},prevented:false,preventDefault(){this.prevented=true}}}
  return {document,dropZone,picker,messages,uploads,previews,event,ctx};
}
async function validate(path,fallback){
  const h=setup(path,fallback), tick=()=>new Promise(resolve=>setImmediate(resolve));
  let e=h.event([{name:"reading.html",size:120}]);h.dropZone.fire("dragover",e);assert(e.prevented);
  h.dropZone.fire("drop",e);await tick();assert.deepEqual(h.uploads,["reading.html"]);assert(h.messages.at(-1).includes("I added"));
  e=h.event([],["text/uri-list"]);h.dropZone.fire("drop",e);await tick();assert(e.prevented);assert(h.messages.at(-1).includes(fallback?"not a web link":"has not been opened"));assert.deepEqual(h.uploads,["reading.html"]);if(!fallback)assert.deepEqual(h.previews,["reading.html","https://example.invalid/ref"]);
  e=h.event([{name:"bad.exe",size:30}]);h.dropZone.fire("drop",e);await tick();assert.equal(h.uploads.length,1);
  e=h.event([{name:"oversize.html",size:5_000_001}]);h.dropZone.fire("drop",e);await tick();assert.equal(h.uploads.length,1);
  e=h.event([{name:"a.html",size:1},{name:"b.html",size:1}]);h.dropZone.fire("drop",e);await tick();assert(h.messages.at(-1).includes("one document"));
  h.ctx.busy=true;h.dropZone.fire("drop",h.event([{name:"later.html",size:42}]));await tick();assert.equal(h.uploads.length,1);h.ctx.busy=false;
  h.picker.files=[{name:"picker.html",size:20}];h.picker.fire("change");await tick();assert.deepEqual(h.uploads,["reading.html","picker.html"]);
  e=h.event([{name:"outside.html",size:1}]);h.document.fire("drop",e);assert(e.prevented);assert.equal(h.uploads.length,2);
}
(async()=>{await validate("mochi_model/bridge.js",false);await validate("mochi_model/chat.html",true);console.log("PASS main and fallback document-drop event behavior");})().catch(e=>{console.error(e);process.exitCode=1});
