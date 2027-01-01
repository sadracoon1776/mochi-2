// Keep primary chat clear; relocate the existing controls, never duplicate them.
(function workspaceLayout(){
 const hud=window.MochiHud;
 const stage=document.getElementById('stage');
 const form=document.getElementById('chatForm');
 const settings=document.getElementById('settingsButton');
 const settingsPanel=document.getElementById('settingsPanel');
 if(!stage||!form||!settings||!settingsPanel)return;
 const quick=form.previousElementSibling;
 if(!quick||!quick.classList.contains('quick'))return;
 const rail=document.createElement('aside');
 rail.className='mochi-control-rail';hud.attr(rail,'aria-label','MOCHI tools and voice');
 const title=document.createElement('h2');hud.text(title,'MOCHI controls');
 const sub=document.createElement('p');hud.text(sub,'Local tools and voice · Green: local response or checked readiness. Amber: not checked, working or limited. Red: unavailable.');
 rail.append(title,sub);document.body.appendChild(rail);
 const mobile=document.createElement('details');mobile.className='mochi-mobile-tools';
 const summary=document.createElement('summary');hud.text(summary,'Tools & voice');
 mobile.appendChild(summary);form.before(mobile);
 const desktop=window.matchMedia('(min-width:1080px)');
 function place(){
  if(desktop.matches){rail.appendChild(quick);rail.hidden=false;mobile.hidden=true;}
  else{mobile.appendChild(quick);mobile.hidden=false;rail.hidden=true;}
 }
 desktop.addEventListener('change',place);place();
 // Preserve access for keyboard users and place the gaming control in the
 // existing floating-button family without attaching any controller or agent.
 const game=document.createElement('button');game.type='button';
 game.id='gamingButton';game.className='settings-bubble mochi-gaming-bubble';
 hud.attr(game,'aria-label','Gaming');game.setAttribute('aria-expanded','false');
 game.setAttribute('aria-controls','gamingPanel');
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
 svg.setAttribute('width','25');svg.setAttribute('height','25');svg.setAttribute('viewBox','0 0 24 24');
 svg.setAttribute('fill','none');svg.setAttribute('stroke','currentColor');svg.setAttribute('stroke-width','1.8');svg.setAttribute('stroke-linejoin','round');svg.setAttribute('aria-hidden','true');
 for(const d of ['M7 6h10c2 0 3.6 1.5 4 3.4l1.3 6.2c.5 2.3-2.1 3.9-3.9 2.3l-3.1-2.7H8.7l-3.1 2.7c-1.8 1.6-4.4 0-3.9-2.3L3 9.4C3.4 7.5 5 6 7 6Z','M7 9v5M4.5 11.5h5','M16.5 10h.01M19 12.5h.01']){
  const path=document.createElementNS(svg.namespaceURI,'path');path.setAttribute('d',d);path.setAttribute('stroke-linecap','round');svg.appendChild(path);
 }
 game.appendChild(svg);settings.after(game);
 const panel=document.createElement('section');panel.className='settings-panel mochi-gaming-panel';
 panel.id='gamingPanel';panel.hidden=true;panel.setAttribute('role','dialog');hud.attr(panel,'aria-label','Gaming interface');
 const heading=document.createElement('h2');hud.text(heading,'Gaming');
 const status=document.createElement('p');status.className='mochi-game-status';status.setAttribute('role','status');hud.text(status,'Not connected');const light=document.createElement('span');light.className='mochi-tool-light';light.dataset.signal='red';light.setAttribute('aria-hidden','true');status.prepend(light);
 const info=document.createElement('p');hud.text(info,'Reserved for your future game and MOCHI bot adapter. No game control is installed, enabled, or authorized.');
 const close=document.createElement('button');close.type='button';hud.text(close,'Close');
 panel.append(heading,status,info,close);game.after(panel);
 function toggle(open){panel.hidden=!open;game.setAttribute('aria-expanded',String(open));if(open){settingsPanel.hidden=true;settings.setAttribute('aria-expanded','false');close.focus();}}
 game.addEventListener('click',()=>toggle(panel.hidden));
 settings.addEventListener('click',()=>toggle(false));
 close.addEventListener('click',()=>{toggle(false);game.focus();});
 document.addEventListener('keydown',event=>{if(event.key==='Escape'&&!panel.hidden){toggle(false);game.focus();}});
 document.addEventListener('pointerdown',event=>{if(!panel.hidden&&!panel.contains(event.target)&&!game.contains(event.target))toggle(false);});
 const css=document.createElement('style');css.textContent=`
 .mochi-control-rail{position:fixed;left:max(12px,calc(50vw - 590px));top:max(18px,calc((100vh - 900px)/2));width:min(260px,calc((100vw - 620px)/2 - 30px));max-height:calc(100vh - 36px);overflow:auto;z-index:12;padding:14px;border:1px solid #a99abe55;border-radius:19px;background:linear-gradient(155deg,#312638,#211a2d);color:#f1e6fa;box-shadow:0 12px 36px #0006}
 .mochi-control-rail[hidden],.mochi-mobile-tools[hidden]{display:none!important}
 .mochi-control-rail h2{font-size:17px;font-weight:600;margin:0 0 4px;letter-spacing:.02em}.mochi-control-rail>p{font-size:12px;color:#c7b7d0;margin:0 0 13px}
 .mochi-control-rail .quick{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px;margin:0}
 .mochi-control-rail .quick>button{width:100%;min-height:34px;padding:6px 7px;border-color:#b797d675;overflow-wrap:anywhere;line-height:1.25;text-align:left;font-size:12px}
 .mochi-control-rail .quick>button:hover{background:#ffffff18;color:#fff}.mochi-control-rail .quick>details{grid-column:1/-1;padding:8px;border:1px solid #b797d675;border-radius:10px;min-width:0}
 .mochi-control-rail .quick>details summary{cursor:pointer}.mochi-mobile-tools>summary{font-size:12px;color:#e9d9fa;cursor:pointer;margin:6px 0}
 .mochi-gaming-bubble{top:64px;font-size:21px}.mochi-gaming-panel{top:116px;max-height:calc(100% - 132px);overflow:auto;width:min(275px,calc(100% - 24px))}
 .mochi-gaming-panel p{line-height:1.45;margin:8px 0}.mochi-game-status{color:#8a3040;font-weight:700}.mochi-gaming-panel button{padding:8px 14px;margin-top:8px}
 #settingsPanel{top:116px;max-height:calc(100% - 132px)}
 @media(min-width:1080px){#messages{min-height:122px;max-height:min(43vh,350px);font-size:14px;line-height:1.45}.chat .entry input{font-size:15px;padding:13px 12px}}
 `;document.head.appendChild(css);
})();
