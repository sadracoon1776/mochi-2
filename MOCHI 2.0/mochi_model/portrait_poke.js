  if(face==='poke'||face==='pokeWater'){
   // The existing painted closed eyelid is transplanted only to the contacted eye.
   // No broad blush/glow, swelling, heavy brows or changes to the opposite eye.
   const [x,y,rx,ry]=eyes[side];
   swapEye(g,eyes,side,'shut');
   if(face==='pokeWater'){
    // A tiny translucent meniscus and restrained glint at the outer lower lid.
    // Rotate with the face so it stays attached to the touched eye.
    const outward=side?1:-1;
    at(x,y,()=>{
     const tx=outward*rx*.69, ty=ry*.58;
     path([[tx-outward*2,ty-.6],[tx,ty+.4],[tx+outward*1.3,ty]],
          'rgba(121,160,176,.50)',.85);
     oval(tx,ty+1.35,1.15,1.75,'rgba(184,215,230,.64)');
     oval(tx-.25,ty+.7,.45,.65,'rgba(255,255,255,.8)');
    });
   }
  }
