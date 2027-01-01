// A read-only, transient companion display. It is not another conversation.
(function(){
  const make=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
  const board=make('aside');board.id='mochi-mini-desktop';board.className='mochi-mini-desktop';board.hidden=true;board.setAttribute('aria-label','Mochi mini desktop');
  const header=make('header'),title=make('h2','Mini desktop'),close=make('button','Close');close.type='button';close.setAttribute('aria-label','Close mini desktop');header.append(title,close);
  const kind=make('p');kind.className='desktop-kind';
  const body=make('div');body.className='desktop-body';body.setAttribute('role','region');body.setAttribute('aria-label','Displayed material');
  const actions=make('div');actions.className='desktop-actions';
  board.append(header,kind,body,actions);document.body.appendChild(board);
  let objectURL=null, generation=0;
  const viewer=make('dialog');viewer.id='mochi-image-enlarged';viewer.setAttribute('aria-label','Enlarged local image');
  const full=make('img');full.alt='Enlarged shared image';const dismiss=make('button','Close image');dismiss.type='button';viewer.append(dismiss,full);document.body.appendChild(viewer);
  dismiss.addEventListener('click',()=>viewer.close());
  function release(){generation++;if(viewer.open)viewer.close();full.removeAttribute('src');if(objectURL){URL.revokeObjectURL(objectURL);objectURL=null;}}
  function reset(label){release();kind.textContent=label;body.replaceChildren();actions.replaceChildren();board.hidden=false;}
  function clear(){release();body.replaceChildren();actions.replaceChildren();board.hidden=true;}
  close.addEventListener('click',clear);
  function copyButton(text){const b=make('button','Copy');b.type='button';b.addEventListener('click',async()=>{try{await navigator.clipboard.writeText(text);b.textContent='Copied';}catch{b.textContent='Select text to copy';}});actions.appendChild(b);}
  function text(label,value){if(typeof value!=='string'||!value.trim()||value.length>100000)return false;reset(label);const pre=make('div',value);pre.className='desktop-text';body.appendChild(pre);copyButton(value);return true;}
  function link(value){try{const u=new URL(value);if(!['http:','https:'].includes(u.protocol)||u.username||u.password)return false;reset('Shared link · not opened');body.append(make('p',u.href),make('p','A local reference only. No page was fetched or learned.'));copyButton(u.href);const open=make('a','Open in browser (optional)');open.href=u.href;open.target='_blank';open.rel='noopener noreferrer';actions.appendChild(open);return true;}catch{return false;}}
  function file(name,size,status){reset('Shared file');body.append(make('strong',name),make('p',Math.ceil(size/1024)+' KiB'),make('p',status||'Ready for local reference review'));return true;}
  function image(file){
    const allowed=new Set(['image/png','image/jpeg','image/webp','image/gif']);
    if(!file||!allowed.has(file.type)||!file.size||file.size>10*1024*1024){text('Image not displayed','Choose a PNG, JPEG, WebP or GIF under 10 MB.');return false;}
    reset('Shared image · local preview only');const current=generation;
    const url=URL.createObjectURL(file);objectURL=url;
    const picture=make('img');picture.alt='Shared image: '+file.name;picture.className='desktop-image';
    picture.onload=()=>{if(generation!==current)return;if(picture.naturalWidth*picture.naturalHeight>16000000){text('Image not displayed','Image exceeds the 16-megapixel preview limit.');return;}const enlarge=make('button','Enlarge image');enlarge.type='button';enlarge.appendChild(picture);enlarge.addEventListener('click',()=>{if(generation===current){full.src=url;viewer.showModal();}});body.append(enlarge,make('p','Local display only; Mochi has not analyzed the pixels.'));};
    picture.onerror=()=>{if(generation===current)text('Image not displayed','The file could not be decoded as a supported image.');};
    picture.src=url;return true;
  }
  window.MochiDesktop=Object.freeze({text,link,file,image,clear});
  const style=make('style');style.textContent=`
  .mochi-mini-desktop{position:fixed;right:12px;top:18px;bottom:18px;width:calc((100vw - 620px)/2 - 24px);max-height:calc(100vh - 36px);overflow:auto;z-index:11;padding:14px;border:1px solid #a99abe55;border-radius:19px;background:linear-gradient(155deg,#30263b,#211a2d);color:#f1e6fa;box-shadow:0 12px 36px #0006;box-sizing:border-box}
  .mochi-mini-desktop[hidden]{display:none!important}.mochi-mini-desktop header{display:flex;align-items:center;justify-content:space-between;gap:8px}.mochi-mini-desktop h2{font-size:17px;margin:0}.mochi-mini-desktop button{font:inherit;font-size:12px;padding:6px 9px;border:1px solid #bcabce;background:transparent;color:inherit;border-radius:8px;cursor:pointer}.desktop-kind{font-size:12px;color:#cdb8db;margin:8px 0 12px}.desktop-body{font-size:14px;line-height:1.55;overflow-wrap:anywhere}.desktop-text{white-space:pre-wrap}.desktop-actions{display:flex;gap:6px;margin-top:10px}.desktop-image{display:block;max-width:100%;max-height:300px;object-fit:contain}.mochi-mini-desktop #mochi-image-enlarged{max-width:95vw}#mochi-image-enlarged{background:#211a2d;color:#fff;border:1px solid #a99abe;border-radius:14px;max-width:92vw;max-height:92vh}#mochi-image-enlarged img{display:block;max-width:85vw;max-height:80vh;object-fit:contain;margin-top:10px}#mochi-image-enlarged::backdrop{background:#000b}
  @media(max-width:1199px){.mochi-mini-desktop{position:relative;right:auto;top:auto;bottom:auto;width:min(620px,calc(100% - 24px));max-height:50vh;margin:12px auto;z-index:11}}
  `;document.head.appendChild(style);
})();
