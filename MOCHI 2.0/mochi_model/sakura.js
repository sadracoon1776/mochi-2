// Local background layer: no extra rendering loop and no external media.
(function cherryTree(){
 const tree=document.getElementById('mochiSakura');
 const control=document.getElementById('sakuraToggle');
 if(!tree||!control)return;
 try{control.checked=localStorage.getItem('mochi-sakura')!=='off';}catch(e){}
 const apply=()=>{tree.hidden=!control.checked;};
 control.addEventListener('change',()=>{
  apply();try{localStorage.setItem('mochi-sakura',control.checked?'on':'off');}catch(e){}
 });
 apply();
})();
