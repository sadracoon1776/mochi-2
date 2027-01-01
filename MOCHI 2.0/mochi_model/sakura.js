// Local background layer: no extra rendering loop and no external media.
(function cherryTree(){
 const tree=document.getElementById('mochiSakura');
 const control=document.getElementById('sakuraToggle');
 if(!tree||!control)return;
 try{control.checked=localStorage.getItem('mochi-sakura')!=='off';}catch(e){}
 // Reuse the Weather controls; the tree has one independent CSS animation.
 const breeze=document.querySelector('[data-style="breeze"]');
 const speed=document.querySelector('[data-petal="speed"]');
 const swing=document.querySelector('[data-petal="swing"]');
 const applyWind=()=>{
  const active=breeze?.checked&&speed&&swing;
  const wind=active?Math.max(.2,Math.min(.65,Number(swing.value)||.46))/.46:1;
  const pace=active?Math.max(.4,Math.min(2,Number(speed.value)||1)):1;
  tree.style.setProperty('--tree-period',`${Math.max(7,Math.min(13,9/Math.sqrt(pace)))}s`);
  for(const [name,degrees] of [['lean',-.45],['gust',.65],['settle',.14],['rotate-back',-.18],['rotate-forward',.2]])
   tree.style.setProperty(`--tree-${name}`,`${degrees*wind}deg`);
 };
 const apply=()=>{tree.hidden=!control.checked;applyWind();};
 document.querySelectorAll('[data-style]').forEach(input=>input.addEventListener('change',applyWind));
 [speed,swing].filter(Boolean).forEach(input=>input.addEventListener('input',applyWind));
 control.addEventListener('change',()=>{
  apply();try{localStorage.setItem('mochi-sakura',control.checked?'on':'off');}catch(e){}
 });
 apply();
})();
