// 홈페이지 폰 화면: 곡마다 저장된 리릭 영상 설정(9:16)대로 한 장면을 그린다.
// 같은 규칙: image-preview.js(작업실 미리보기) · studio/captions.py(가사 이동) · studio/visuals.py(시각화)
const clamp=(n,min,max,d=min)=>n!=null&&n!==''&&Number.isFinite(Number(n))?Math.max(min,Math.min(max,Number(n))):d;
const hex=c=>[1,3,5].map(i=>parseInt(String(c).slice(i,i+2),16));
const rgba=(c,a)=>`rgba(${hex(c).join(',')},${a})`;
const mix=(a,b,t)=>{const x=hex(a),y=hex(b);return `rgb(${x.map((v,i)=>Math.round(v+(y[i]-v)*t)).join(',')})`;};
const complement=c=>'#'+(0xFFFFFF-parseInt(String(c||'#FFFFFF').slice(1,7),16)).toString(16).padStart(6,'0');
const ease=u=>u*u*(3-2*u),lerp=(a,b,t)=>a+(b-a)*t;
const NEIGHBOR='#AAB3C2',SCROLL=.36,BRIDGE=1.5,LEVEL_OFFSET=7;   // LEVEL_OFFSET: 브라우저 분석값(dB)을 영상 막대 높이에 맞춤
// 방문자 기기에 영상 글꼴이 없으면 웹 글꼴(Studio Sans)로 그린다
const font=(name,size,bold,italic)=>`${italic?'italic ':''}${bold?700:400} ${size}px "${name==='맑은 고딕'?'Malgun Gothic':name}", 'Studio Sans', sans-serif`;

function wrap(ctx,text,size,width,st){
  ctx.font=font(st.font,size,st.bold,st.italic);
  const out=[];
  for(const part of String(text).split('\n')){let line='';for(const ch of Array.from(part)){if(line&&ctx.measureText(line+ch).width>width){out.push(line.trim());line=ch.trimStart();}else line+=ch;}if(line)out.push(line.trim());}
  return out.length?out:[''];
}
function fitted(ctx,text,size,width,st,maxLines){
  let lines=wrap(ctx,text,size,width,st);
  for(let i=0;i<70&&lines.length>maxLines;i++){size*=.94;lines=wrap(ctx,text,size,width,st);}
  return {lines,size};
}
function drawText(ctx,lines,size,x,y,st,unit,color=st.color,alpha=1){
  if(alpha<=0)return;
  ctx.save();ctx.globalAlpha=alpha;ctx.font=font(st.font,size,st.bold,st.italic);
  ctx.textAlign='center';ctx.textBaseline='middle';ctx.lineJoin='round';
  ctx.fillStyle=color;ctx.strokeStyle=st.outline_color;ctx.lineWidth=clamp(st.outline,0,1,.19)*unit*2;
  const shadow=clamp(st.shadow,0,1.5,.19)*unit;ctx.shadowColor=st.shadow_color;ctx.shadowOffsetX=ctx.shadowOffsetY=shadow;
  lines.forEach((line,i)=>{const cy=y+(i-(lines.length-1)/2)*size*1.25;if(ctx.lineWidth)ctx.strokeText(line,x,cy);ctx.fillText(line,x,cy);});
  ctx.restore();
}
// 제목·부제목: 비워 둔 칸은 예전 Studio 설정, 없으면 흰 글자·굵게·2px
function heading(p,s){
  const L=p.legacy?.[s]||{},v=k=>p[`${s}_${k}`],color=v('color')??L.color??'#FFFFFF';
  return {font:v('font')||(s==='title'?'hoonsGotic SemiBold':'Segoe UI'),color,bold:v('bold')??L.bold??true,italic:!!v('italic'),
    outline:v('outline')??(L.outline??2)/10.8,outline_color:v('outline_color')??L.outline_color??'#101018',
    shadow:v('shadow')??(L.shadow_size??2)/10.8,shadow_color:v('shadow_color')??L.shadow_color??'#000000',
    band:!!v('band'),band_color:v('band_color')||complement(color),band_opacity:clamp(v('band_opacity'),0,100,50)};
}

export function lyricScreen(canvas,audio,backdrop){
  const ctx=canvas.getContext('2d');
  let song=null,p=null,cover=null,graph=null,frame=0,cache=null;

  // 시각화: 재생 버튼을 누를 때(사용자 동작 안) 한 번 연결한다. 실패하면 막대 없이 재생만 한다.
  function connect(){
    if(graph!==null){graph?.ctx.resume().catch(()=>{});return;}
    try{
      const ac=new (window.AudioContext||window.webkitAudioContext)(),an=ac.createAnalyser();
      an.fftSize=8192;an.smoothingTimeConstant=0;
      ac.createMediaElementSource(audio).connect(an);an.connect(ac.destination);ac.resume().catch(()=>{});
      graph={ctx:ac,an,db:new Float32Array(an.frequencyBinCount),wave:new Float32Array(an.fftSize)};
    }catch{graph=undefined;}
  }
  function levels(count){
    const half=count/2,out=new Array(half).fill(0);
    if(graph&&!audio.paused){
      graph.an.getFloatFrequencyData(graph.db);
      const rate=graph.ctx.sampleRate,size=graph.an.fftSize,edges=[];
      for(let i=0;i<=half;i++)edges.push(Math.max(i?edges[i-1]+1:0,Math.round(20*Math.pow(1000,i/half)*size/rate)));
      for(let b=0;b<half;b++){let e=0;for(let k=edges[b];k<edges[b+1]&&k<graph.db.length;k++)if(Number.isFinite(graph.db[k]))e+=Math.pow(10,graph.db[k]/10);
        out[b]=clamp((10*Math.log10(Math.max(e,1e-12))+65+LEVEL_OFFSET)/56,0,1);}
    }
    return [...out].reverse().concat(out);
  }

  // 곡·화면 크기마다 한 번: 가사 영역, 글자 크기, 줄바꿈
  function layout(w,h){
    if(cache&&cache.w===w&&cache.song===song)return cache;
    const unit=w/100,factor=w/1080,spec=p.layout,[r0,r1,r2,r3]=spec.captions;
    const left=w*r0/100,right=w*r2/100,top=h*r1/100,bottom=h*r3/100;
    const st={font:p.font,bold:p.bold,italic:p.italic};
    const pad=(clamp(p.outline,0,1,.19)+clamp(p.shadow,0,1.5,.19))*unit+factor;
    const free=p.lyric_x!=null&&!p.lyric_auto_layout,x=free?Math.min(right,Math.max(left,w*p.lyric_x/100)):(left+right)/2;
    let width=right-left-2*pad;if(free)width=Math.max(1,Math.min(width,2*Math.min(x-left,right-x)-2*pad));
    const cues=song.cues||[],maxLines=Math.round(clamp(p.lines,1,3,2)),stack=p.neighbors==='stack';
    let size=clamp(p.font_size,1,15,4.44)*unit;
    const wrapped=Math.max(1,...cues.map(c=>fitted(ctx,c[2],size,width,st,maxLines).lines.length));
    if(stack)size=Math.min(size,(bottom-top)/(5*(wrapped*1.25+.3)));
    const gap=size*(stack?wrapped*1.25+.3:wrapped*.8+.65),y=h*clamp(p.lyric_y,0,100,79)/100;
    const margin=size*wrapped*.7+clamp(p.outline,0,1,.19)*unit*2+clamp(p.shadow,0,1.5,.19)*unit+2,radius=stack?2:1;
    const clip=[left,Math.max(top,y-radius*gap-margin),right,Math.min(bottom,y+radius*gap+margin)];
    const rows=cues.map(c=>fitted(ctx,c[2],size,width,st,maxLines));
    return cache={w,song,unit,factor,x,y,gap,clip,rows,st};
  }
  // 영상과 같은 이동: 다음 가사와 1.5초 안으로 이어지면 다음 줄 시작 0.36초 전부터 한 칸 위로 부드럽게
  function slot(k){
    const mode=p.neighbors,ok=mode==='stack'?Math.abs(k)<=2:mode==='both'?Math.abs(k)<=1:mode==='next'?k===0||k===1:k===0;
    return ok?{k,alpha:mode==='stack'&&k?(Math.abs(k)===1?170:95)/255:1,n:k?1:0}:null;
  }
  function drawLyrics(w,h,t){
    const cues=song.cues||[];if(!p.captions)return;
    let i=-1;for(let j=0;j<cues.length&&cues[j][0]<=t;j++)i=j;
    // 아직 틀지 않은 곡: 가사 자리가 비어 보이지 않게 안내 한 줄
    if(i<0){if(audio.paused&&t<.1){const L=layout(w,h);drawText(ctx,[cues.length?'재생하면 가사가 흘러나와요':'재생 버튼을 눌러 들어 보세요'],L.unit*3.6,L.x,L.y,{...L.st,outline:0,shadow:.15,shadow_color:'#000000'},L.unit,NEIGHBOR,1);}return;}
    const [start,end]=cues[i],next=cues[i+1]?.[0],joins=p.neighbors!=='current'&&next!=null&&next-end>=0&&next-end<=BRIDGE&&next>start;
    if(!joins&&t>=end)return;
    let progress=0;
    if(joins){const d=Math.min(SCROLL,(next-start)/2),from=next-d;if(t>=from)progress=ease(Math.min(1,(t-from)/d));}
    const L=layout(w,h),{unit,factor,x,y,gap,clip,st}=L;
    const items=[];
    for(let j=i-3;j<=i+3;j++){
      if(j<0||j>=cues.length)continue;
      let a=slot(j-i),b=slot(j-i-1);
      if(!a&&!b)continue;
      if(!a)a={k:b.k+1,alpha:0,n:b.n};
      if(!b)b={k:a.k-1,alpha:0,n:1};
      items.push({j,k:lerp(a.k,b.k,progress),alpha:lerp(a.alpha,b.alpha,progress),n:lerp(a.n,b.n,progress)});
    }
    ctx.save();ctx.beginPath();ctx.rect(clip[0],clip[1],clip[2]-clip[0],clip[3]-clip[1]);ctx.clip();
    if(p.lyric_highlight){
      const fill=rgba(p.lyric_highlight_color||complement(p.font_color),clamp(p.lyric_highlight_opacity,0,100,50)/100);
      ctx.fillStyle=fill;
      if(p.lyric_fx_all)ctx.fillRect(clip[0],clip[1],clip[2]-clip[0],clip[3]-clip[1]);
      if(p.lyric_fx_current!==false){const now=items.reduce((a,b)=>Math.abs(b.k)<Math.abs(a.k)?b:a),r=L.rows[now.j],half=r.size*(r.lines.length*.625+.25);ctx.fillRect(clip[0],y-half,clip[2]-clip[0],half*2);}
    }
    const main={...st,outline:p.outline,outline_color:p.outline_color,shadow:p.lyric_fx_current===false?0:p.shadow,shadow_color:p.shadow_color};
    const side=p.lyric_fx_all?main:{...main,shadow:2/10.8,shadow_color:'#000000'};
    for(const it of items){
      const r=L.rows[it.j],scale=lerp(1,Math.max(1,r.size-4*factor)/r.size,it.n);
      drawText(ctx,r.lines,r.size*scale,x,y+it.k*gap,it.n<.5?main:side,unit,mix(p.font_color,NEIGHBOR,it.n),it.alpha);
    }
    ctx.restore();
  }
  function drawVisualizer(w,h){
    if(p.visualizer==='none')return;
    const unit=w/100,span=w*clamp(p.visualizer_width,5,100,70)/100,left=(w-span)/2,y=h*clamp(p.visualizer_y,5,97,92)/100;
    const thick=Math.max(1,clamp(p.visualizer_thickness,.05,3,.37)*unit),reach=clamp(p.visualizer_height,20,300,100)/100;
    const paint=color=>{
      ctx.fillStyle=ctx.strokeStyle=color;
      if(p.visualizer==='wave'){
        ctx.lineWidth=thick;ctx.beginPath();
        if(graph&&!audio.paused)graph.an.getFloatTimeDomainData(graph.wave);
        for(let i=0;i<128;i++){const v=graph&&!audio.paused?graph.wave[i*16]:0,px=left+i/127*span,py=y+v*h*.035*reach;i?ctx.lineTo(px,py):ctx.moveTo(px,py);}
        ctx.stroke();return;
      }
      const count=Math.max(8,Math.min(64,Math.round(Number(p.visualizer_bars)||48)&~1)),cols=p.visualizer==='columns',cell=span/count;
      const fill=p.visualizer_fill==null?null:clamp(p.visualizer_fill,5,100,60);
      const bw=fill!=null?cell*fill/100:cols?Math.min(cell*.95,cell*.72*clamp(p.visualizer_thickness,.05,3,.37)*10.8/4):Math.min(thick,cell*.95);
      levels(count).forEach((m,i)=>{
        const cx=left+bw/2+(span-bw)*i/(count-1);
        let top,bottom;
        if(cols){top=Math.max(0,y-Math.max(thick,m*h*.08*reach));bottom=y;}
        else{const a=Math.min(y,h-y,Math.max(thick/2,m*h*.04*reach));top=y-a;bottom=y+a;}
        ctx.beginPath();ctx.roundRect(cx-bw/2,top,bw,bottom-top,Math.min(bw,bottom-top)/2*clamp(p.visualizer_roundness,0,100,70)/100);ctx.fill();
      });
    };
    const offset=clamp(p.visualizer_shadow,0,1.5,.37)*unit;
    ctx.save();
    if(offset){ctx.translate(offset,offset);paint(p.visualizer_shadow_color);ctx.translate(-offset,-offset);}
    paint(p.visualizer_color);ctx.restore();
  }
  function draw(){
    const dpr=Math.min(2,window.devicePixelRatio||1),cw=canvas.clientWidth;
    if(!cw||!song)return;
    if(canvas.width!==Math.round(cw*dpr)){canvas.width=Math.round(cw*dpr);canvas.height=Math.round(cw*16/9*dpr);}
    const w=canvas.width,h=canvas.height,unit=w/100,factor=w/1080;
    backdrop.style.filter=`blur(${clamp(p.blur,5,80,10)*cw/1080}px) brightness(${1-clamp(p.darkness,0,.85,.05)})`;
    ctx.clearRect(0,0,w,h);
    const shade=ctx.createLinearGradient(0,h*.52,0,h*.72);shade.addColorStop(0,'transparent');shade.addColorStop(1,'rgba(0,0,0,.333)');ctx.fillStyle=shade;ctx.fillRect(0,0,w,h);
    {const spec=p.layout.cover,scale=clamp(p.cover_scale,35,150,100)/100,cx=p.cover_x!=null?w*p.cover_x/100:w*spec[0],cy=p.cover_y!=null?h*p.cover_y/100:h*spec[1];
     const ratio=cover?(p.cover_ratio==='original'?cover.width/cover.height:p.cover_ratio.split(':').map(Number).reduce((a,b)=>a/b)):1;
     const bw=Math.min(w*spec[2]*scale,h*spec[3]*scale*ratio),bh=bw/ratio;
     ctx.save();ctx.shadowColor='#0009';ctx.shadowBlur=18*factor;ctx.shadowOffsetY=12*factor;
     if(cover){const sw=Math.min(cover.width,cover.height*ratio),sh=sw/ratio;ctx.drawImage(cover,(cover.width-sw)/2,(cover.height-sh)/2,sw,sh,cx-bw/2,cy-bh/2,bw,bh);}
     else{ctx.fillStyle='#2b3039';ctx.fillRect(cx-bw/2,cy-bh/2,bw,bh);}
     ctx.restore();}
    const head=(s,text,size,x,y)=>{const st=heading(p,s);if(st.band){const half=size*.875;ctx.fillStyle=rgba(st.band_color,st.band_opacity/100);ctx.fillRect(0,y-half,w,half*2);}drawText(ctx,[text],size,x,y,st,unit);};
    if(p.title_show!==false)head('title',p.title||song.name,clamp(p.title_size,1,15,4.69)*unit,w*clamp(p.title_x,0,100,50)/100,h*clamp(p.title_y,3,95,10)/100);
    if(p.subtitle&&p.subtitle_show!==false)head('subtitle',p.subtitle,clamp(p.subtitle_size,.5,15,2.96)*unit,w*clamp(p.subtitle_x,0,100,50)/100,h*clamp(p.subtitle_y,0,100,19)/100);
    drawLyrics(w,h,audio.currentTime||0);
    drawVisualizer(w,h);
  }
  function run(){cancelAnimationFrame(frame);const loop=()=>{draw();if(!audio.paused)frame=requestAnimationFrame(loop);};loop();}
  function setSong(s){
    song=s;p=s.style;cache=null;cover=null;
    backdrop.style.backgroundImage=s.cover?`url("${s.cover}")`:'none';
    if(s.cover){const img=new Image();img.onload=()=>{if(song===s){cover=img;draw();}};img.src=s.cover;}
    Promise.all([p.font,p.title_font,p.subtitle_font].filter(Boolean).map(f=>document.fonts.load(font(f,32,true,false)).catch(()=>{}))).then(()=>{if(song===s){cache=null;draw();}});
    draw();
  }
  new ResizeObserver(()=>{cache=null;draw();}).observe(canvas);
  return {setSong,draw,run,connect};
}
