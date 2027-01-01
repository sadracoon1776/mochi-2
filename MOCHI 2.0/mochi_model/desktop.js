// Transient local tool controls and artifact display. Not a second chat or store.
(function(){
  const hud=window.MochiHud;
  const make=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
  const board=make('aside');board.id='mochi-mini-desktop';board.className='mochi-mini-desktop';board.hidden=true;hud.attr(board,'aria-label','Mochi mini desktop');
  const header=make('header'),title=hud.text(make('h2'),'Mini desktop'),close=hud.text(make('button'),'Close');close.type='button';hud.attr(close,'aria-label','Close mini desktop');header.append(title,close);
  const controls=make('div');controls.className='desktop-controls';controls.hidden=true;
  const output=make('section');output.className='desktop-output';hud.attr(output,'aria-label','Tool results and displayed material');
  const kind=make('p');kind.className='desktop-kind';
  const body=make('div');body.className='desktop-body';body.setAttribute('role','region');hud.attr(body,'aria-label','Displayed material');body.setAttribute('aria-live','polite');
  const actions=make('div');actions.className='desktop-actions';
  const translation=make('section');translation.className='desktop-translation';translation.hidden=true;
  hud.attr(translation,'aria-label','Automatic translation preview');translation.setAttribute('aria-live','polite');
  output.append(kind,body,actions);board.append(header,controls,output,translation);document.body.appendChild(board);
  let objectURL=null,generation=0,tool=null,toolSerial=0,translationOnly=false,closeSerial=0,passageHandler=null;
  const viewer=make('dialog');viewer.id='mochi-image-enlarged';hud.attr(viewer,'aria-label','Enlarged local image');
  const full=make('img');hud.attr(full,'alt','Enlarged shared image');const dismiss=hud.text(make('button'),'Close image');dismiss.type='button';viewer.append(dismiss,full);document.body.appendChild(viewer);
  dismiss.addEventListener('click',()=>viewer.close());
  function release(){generation++;if(viewer.open)viewer.close();full.removeAttribute('src');if(objectURL){URL.revokeObjectURL(objectURL);objectURL=null;}}
  function reset(label){release();translationOnly=false;output.hidden=false;delete kind.dataset.mochiHudText;kind.removeAttribute('lang');kind.textContent=label;body.replaceChildren();actions.replaceChildren();output.scrollTop=0;board.hidden=false;}
  function detach(force=false){
    if(tool&&!force&&tool.canLeave&&!tool.canLeave())return false;
    const old=tool;tool=null;if(old?.cleanup)old.cleanup();
    controls.replaceChildren();controls.hidden=true;hud.text(title,'Mini desktop');hud.text(close,'Close');hud.attr(close,'aria-label','Close mini desktop');board.classList.remove('desktop-tool-open');
    return true;
  }
  function clear(force=false){
    if(!detach(force))return false;
    closeSerial++;release();body.replaceChildren();actions.replaceChildren();delete kind.dataset.mochiHudText;kind.removeAttribute('lang');kind.textContent='';translation.replaceChildren();translation.hidden=true;translationOnly=false;output.hidden=false;board.hidden=true;return true;
  }
  function clearTranslation(){
    translation.replaceChildren();translation.hidden=true;
    if(translationOnly){translationOnly=false;output.hidden=false;board.hidden=true;hud.text(title,'Mini desktop');}
  }
  function showTranslation(label,value,expectedClose){
    if(expectedClose!==closeSerial||typeof value!=='string'||!value.trim()||value.length>2000)return false;
    translation.replaceChildren(make('h3',label),make('p',value));translation.hidden=false;
    if(board.hidden){
      translationOnly=true;hud.text(title,'Translation preview');output.hidden=true;board.hidden=false;
    }
    return true;
  }
  function translationToken(){return closeSerial;}
  close.addEventListener('click',()=>{if(clear()&&matchMedia('(max-width:1199px)').matches)document.getElementById('chatInput')?.focus();});
  function openTool(label,node,{canLeave,cleanup}={}){
    if(typeof label!=='string'||!(node instanceof HTMLElement)||!detach())return null;
    const id=++toolSerial;tool={id,label,canLeave,cleanup};
    hud.text(title,label);hud.text(close,'Close tool');hud.attr(close,'aria-label','Close tool');controls.replaceChildren(node);hud.refresh(node);controls.hidden=false;controls.scrollTop=0;board.classList.add('desktop-tool-open');reset('Tool results');hud.text(kind,'Tool results');body.append(hud.text(make('p'),'Choose a control above. Results stay here, not in your chat.'));
    if(matchMedia('(max-width:1199px)').matches)requestAnimationFrame(()=>{if(active(id))board.scrollIntoView({block:'nearest'});});
    return id;
  }
  function active(id){return !!tool&&tool.id===id&&!board.hidden;}
  function toolResult(id,label,value){
    if(!active(id)||typeof value!=='string'||!value.trim()||value.length>100000)return null;
    reset(label||'Tool result');const content=make('div');content.className='desktop-tool-result';const pre=make('div',value);pre.className='desktop-text';content.appendChild(pre);body.appendChild(content);copyButton(value);if(['Local reference','Local book','Local recipe'].includes(label))passageButton(pre,actions);return content;
  }
  // Local structured status views use the result area while keeping actions
  // visible in the compact controls area. Never interpret remote HTML.
  function toolView(id,label,node){
    if(!active(id)||!(node instanceof HTMLElement)||typeof label!=='string')return false;
    reset(label);hud.text(kind,label);body.appendChild(node);hud.refresh(node);return true;
  }
  function setPassageHandler(handler){passageHandler=typeof handler==='function'?handler:null;}
  // Only a deliberate selection wholly inside one visible reference text
  // is copied into the translation draft. It is not sent, saved or opened.
  function passageButton(source,container){
    const b=hud.text(make('button'),'Translate selected passage');b.type='button';
    const status=make('span');status.setAttribute('role','status');
    const selection=()=>{
      const selected=window.getSelection();
      if(!source.isConnected||!selected||selected.rangeCount!==1||selected.isCollapsed)return null;
      const range=selected.getRangeAt(0);
      if(!source.contains(range.startContainer)||!source.contains(range.endContainer))return null;
      return range.toString();
    };
    let held=null;
    b.addEventListener('pointerdown',event=>{held=selection();if(held!==null)event.preventDefault();});
    b.addEventListener('pointercancel',()=>{held=null;});
    b.addEventListener('click',()=>{
      const text=held??selection();held=null;
      if(!text?.trim()){hud.text(status,'Select text within the reference first.');return;}
      if(text.length>2400){hud.text(status,'Select at most 2400 characters.');return;}
      if(!passageHandler?.(text))hud.text(status,'Finish the current request before opening translation.');
    });
    container.append(b,status);
  }
  function copyButton(text){const b=hud.text(make('button'),'Copy');b.type='button';b.addEventListener('click',async()=>{try{await navigator.clipboard.writeText(text);hud.text(b,'Copied');}catch{hud.text(b,'Select text to copy');}});actions.appendChild(b);}
  function text(label,value){if(typeof value!=='string'||!value.trim()||value.length>100000)return false;if(tool&&!detach())return false;reset(label);const pre=make('div',value);pre.className='desktop-text';body.appendChild(pre);copyButton(value);if(['Local reference','Local book','Local recipe'].includes(label))passageButton(pre,actions);return true;}
  function link(value){try{const u=new URL(value);if(!['http:','https:'].includes(u.protocol)||u.username||u.password||!detach())return false;reset('Shared link · not opened');body.append(make('p',u.href),hud.text(make('p'),'A local reference only. No page was fetched or learned.'));copyButton(u.href);const open=hud.text(make('a'),'Open in browser (optional)');open.href=u.href;open.target='_blank';open.rel='noopener noreferrer';actions.appendChild(open);return true;}catch{return false;}}
  function file(name,size,status){if(!detach())return false;reset('Shared file');body.append(make('strong',name),make('p',Math.ceil(size/1024)+' KiB'),make('p',status||'Ready for local reference review'));return true;}
  function image(file){
    const allowed=new Set(['image/png','image/jpeg','image/webp','image/gif']);
    if(!file||!allowed.has(file.type)||!file.size||file.size>10*1024*1024){text('Image not displayed','Choose a PNG, JPEG, WebP or GIF under 10 MB.');return false;}
    if(!detach())return false;reset('Shared image · local preview only');const current=generation;
    const url=URL.createObjectURL(file);objectURL=url;
    const picture=make('img');picture.alt='Shared image: '+file.name;picture.className='desktop-image';
    picture.onload=()=>{if(generation!==current)return;if(picture.naturalWidth*picture.naturalHeight>16000000){text('Image not displayed','Image exceeds the 16-megapixel preview limit.');return;}const enlarge=hud.text(make('button'),'Enlarge image');enlarge.type='button';enlarge.appendChild(picture);enlarge.addEventListener('click',()=>{if(generation===current){full.src=url;viewer.showModal();}});body.append(enlarge,hud.text(make('p'),'Local display only; Mochi has not analyzed the pixels.'));};
    picture.onerror=()=>{if(generation===current)text('Image not displayed','The file could not be decoded as a supported image.');};
    picture.src=url;return true;
  }
  window.MochiDesktop=Object.freeze({text,link,file,image,clear,openTool,toolResult,toolView,setPassageHandler,passageButton,active,clearTranslation,showTranslation,translationToken});
  const style=make('style');style.textContent=`
  .mochi-mini-desktop{position:fixed;right:12px;top:18px;bottom:18px;width:calc((100vw - 620px)/2 - 24px);height:calc(100vh - 36px);max-height:calc(100vh - 36px);display:flex;flex-direction:column;overflow:hidden;z-index:11;padding:14px;border:1px solid #a99abe55;border-radius:19px;background:linear-gradient(155deg,#30263b,#211a2d);color:#f1e6fa;box-shadow:0 12px 36px #0006;box-sizing:border-box}
  .mochi-mini-desktop[hidden],.desktop-controls[hidden],.desktop-output[hidden],.desktop-translation[hidden]{display:none!important}.mochi-mini-desktop header{display:flex;align-items:center;justify-content:space-between;gap:8px;flex:none}.mochi-mini-desktop h2{font-size:18px;margin:0;overflow-wrap:anywhere}.mochi-mini-desktop button{font:inherit;font-size:12px;padding:7px 10px;border:1px solid #bcabce;background:transparent;color:inherit;border-radius:8px;cursor:pointer;white-space:normal}.mochi-mini-desktop button:disabled{opacity:.45;cursor:default}.mochi-mini-desktop button:hover:not(:disabled){background:#ffffff16}.desktop-kind{font-size:12px;color:#e0cbea;margin:8px 0 12px;letter-spacing:.03em}.desktop-body{font-size:14px;line-height:1.55;overflow-wrap:anywhere}.desktop-text{white-space:pre-wrap}.desktop-output{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;scrollbar-gutter:stable;padding:0 3px}.desktop-controls{flex:none;max-height:47%;overflow:auto;overscroll-behavior:contain;scrollbar-gutter:stable;margin:12px 0 8px;padding:0 3px 10px;border-bottom:1px solid #bcabce55}.desktop-controls .mochi-tool-box{display:block;min-width:0;padding:4px;border:0}.desktop-controls .mochi-tool-box>div{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.desktop-controls .mochi-tool-box>div>p,.desktop-controls .mochi-tool-box>div>label,.desktop-controls .mochi-tool-box>div>select,.desktop-controls .mochi-tool-box>div>div{grid-column:1/-1}.desktop-controls .mochi-tool-box label{display:grid;gap:3px;font-size:12px;line-height:1.35}.desktop-controls input,.desktop-controls select{width:100%;min-width:0;box-sizing:border-box;padding:7px;background:#392e47;color:#fff;border:1px solid #a99abe;border-radius:6px}.desktop-controls input[type=range]{padding:2px}.desktop-controls input[type=checkbox]{width:auto;justify-self:start}.desktop-controls p{white-space:pre-wrap;font-size:12px;line-height:1.45;margin:5px 0}.desktop-controls .mochi-tool-box p[role=status]{color:#e6c4ef}.desktop-translation{flex:none;margin-top:10px;padding:10px;border:1px solid #a99abe69;border-radius:10px;background:#ffffff08;max-height:22%;overflow:auto;overscroll-behavior:contain;overflow-wrap:anywhere}.desktop-translation h3{font-size:13px;color:#e9d2f5;margin:0 0 6px}.desktop-translation p{font-size:13px;line-height:1.45;white-space:pre-wrap;margin:0}.desktop-output[hidden]+.desktop-translation{max-height:100%}.desktop-actions{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px}.desktop-image{display:block;max-width:100%;max-height:300px;object-fit:contain}#mochi-image-enlarged{background:#211a2d;color:#fff;border:1px solid #a99abe;border-radius:14px;max-width:92vw;max-height:92vh}#mochi-image-enlarged img{display:block;max-width:85vw;max-height:80vh;object-fit:contain;margin-top:10px}#mochi-image-enlarged::backdrop{background:#000b}
  @media(max-width:1199px){.mochi-mini-desktop{position:relative;right:auto;top:auto;bottom:auto;width:min(620px,calc(100% - 24px));height:auto;max-height:none;margin:12px auto;z-index:11}.desktop-controls{max-height:42vh}.desktop-output{max-height:45vh;min-height:120px}}
  `;document.head.appendChild(style);
})();
