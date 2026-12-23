/* Comparator preview-quality heuristic. Pure math functions are exercised in node tests. */
(function(root,factory){const m=factory();if(typeof module==='object'&&module.exports)module.exports=m;else root.ComparatorSharpness=m})(typeof globalThis!=='undefined'?globalThis:this,function(){
  const mean=a=>a.reduce((s,x)=>s+x,0)/Math.max(1,a.length);
  function smooth(a,w,h){
    const out=new Float32Array(a.length);
    for(let y=1;y<h-1;y++)for(let x=1;x<w-1;x++){
      let i=y*w+x;
      out[i]=(a[i-w-1]+2*a[i-w]+a[i-w+1]+2*a[i-1]+4*a[i]+2*a[i+1]+a[i+w-1]+2*a[i+w]+a[i+w+1])/16;
    }
    return out;
  }
  function metrics(a,w,h){
    if(w<96||h<96||a.length!==w*h)return null;
    const avg=mean(a), contrast=Math.sqrt(mean(Array.from(a,x=>(x-avg)**2)));
    if(contrast<12)return null; // nearly blank/flat preview
    const low=smooth(a,w,h), coarse=smooth(low,w,h), grads=[], residual=[], fingerprint=[];
    for(let y=3;y<h-3;y++)for(let x=3;x<w-3;x++){
      let i=y*w+x;
      const grad=Math.hypot(low[i+1]-low[i-1],low[i+w]-low[i-w]);
      const broad=Math.hypot(coarse[i+1]-coarse[i-1],coarse[i+w]-coarse[i-w]);
      if(broad>=Math.max(6,contrast*.18))grads.push(grad/contrast);
      if(broad<Math.max(3,contrast*.07))residual.push(Math.abs(a[i]-low[i]));
    }
    if(grads.length<Math.max(50,a.length*.015))return null;
    grads.sort((a,b)=>b-a);
    const score=mean(grads.slice(0,Math.max(1,Math.floor(grads.length*.25))));
    for(let by=0;by<16;by++)for(let bx=0;bx<16;bx++){
      const x0=Math.max(3,Math.floor(bx*w/16)),x1=Math.min(w-3,Math.ceil((bx+1)*w/16));
      const y0=Math.max(3,Math.floor(by*h/16)),y1=Math.min(h-3,Math.ceil((by+1)*h/16));
      let sum=0,count=0;
      for(let y=y0;y<y1;y++)for(let x=x0;x<x1;x++){sum+=coarse[y*w+x];count++}
      fingerprint.push((sum/Math.max(1,count)-avg)/contrast);
    }
    return {score,noise:mean(residual),avg,contrast,fingerprint};
  }
  function decide(frames,w,h,baseline){
    const m=frames.map(a=>metrics(a,w,h));
    const neutral=reason=>({preferred:null,scores:m.map(x=>x?Math.round(x.score*100):null),confidence:'neutral',reason});
    if(m.length<2||m.some(x=>!x))return neutral('Insufficient comparable detail.');
    const ref=m[0];
    if(m.some(x=>Math.abs(ref.avg-x.avg)>24||Math.max(ref.contrast,x.contrast)/Math.min(ref.contrast,x.contrast)>1.35||
      mean(x.fingerprint.map((v,i)=>Math.abs(v-ref.fingerprint[i])))>.23))return neutral('Composition, exposure or edit may differ.');
    const minNoise=Math.min(...m.map(x=>x.noise));
    if(m.some(x=>x.noise>4.5&&x.noise>Math.max(1,minNoise)*1.8))return neutral('Noise or compression may distort the sharpness comparison.');
    const order=m.map((x,i)=>({i,score:x.score})).sort((a,b)=>b.score-a.score);
    const comparison=Number.isInteger(baseline)&&m[baseline]&&baseline!==order[0].i?m[baseline].score:order[1].score;
    const margin=order[0].score/Math.max(.0001,comparison)-1;
    if(margin<.15)return neutral('No clear difference in visible detail.');
    return {preferred:order[0].i,scores:m.map(x=>Math.round(x.score*100)),confidence:margin>=.3?'high':'moderate',reason:'Sharper visible edges at matching preview size.'};
  }
  function fromImages(images,baseline){
    if(images.length<2||images.some(im=>!im.naturalWidth||!im.naturalHeight))return {preferred:null,scores:[],confidence:'neutral',reason:'Previews unavailable.'};
    const ratios=images.map(x=>x.naturalWidth/x.naturalHeight), ratio=ratios[0];
    if(ratios.some(x=>Math.abs(x/ratio-1)>.04))return {preferred:null,scores:[],confidence:'neutral',reason:'Different framing or crop.'};
    let w=Math.min(320,...images.map(x=>x.naturalWidth)),h=Math.round(w/ratio);
    if(h>320){h=320;w=Math.round(h*ratio)}
    if(h>Math.min(...images.map(x=>x.naturalHeight))){h=Math.min(...images.map(x=>x.naturalHeight));w=Math.round(h*ratio)}
    if(Math.min(w,h)<96)return {preferred:null,scores:[],confidence:'neutral',reason:'Preview resolution is too small.'};
    const canvas=document.createElement('canvas');canvas.width=w;canvas.height=h;
    const ctx=canvas.getContext('2d',{willReadFrequently:true});
    ctx.imageSmoothingEnabled=true;ctx.imageSmoothingQuality='high';
    const frames=images.map(im=>{
      ctx.clearRect(0,0,w,h);ctx.drawImage(im,0,0,w,h);
      let rgba=ctx.getImageData(0,0,w,h).data,gray=new Float32Array(w*h);
      for(let i=0;i<gray.length;i++){let j=i*4;gray[i]=.2126*rgba[j]+.7152*rgba[j+1]+.0722*rgba[j+2]}
      return gray;
    });
    return decide(frames,w,h,baseline)
  }
  return {metrics,decide,fromImages,smooth};
});
