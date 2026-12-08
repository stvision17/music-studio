import {media} from './views.js';
import {layoutOf,px} from './lyric-layout.js';
import {drawOverlays,overlayNotes} from './screen-overlay.js';
import {framingBox,fullImageBox} from './framing.js';

// Local, still-image composition. No audio decoding, render jobs or video requests.
const images=new Map();
let revision=0;
const clamp=(n,min,max,fallback=min)=>Number.isFinite(Number(n))?Math.max(min,Math.min(max,Number(n))):fallback;
export function previewLyrics(track){
  const blocks=(track.srt||'').replace(/\r/g,'').trim().split(/\n\s*\n/);
  const cues=blocks.map(block=>{const lines=block.split('\n'),at=lines.findIndex(l=>l.includes('-->'));return at<0?'':lines.slice(at+1).join('\n').trim();}).filter(Boolean);
  return cues.length?cues:(track.lyrics||'').split('\n').map(s=>s.trim()).filter(s=>s&&!/^\[.*\]$/.test(s));
}
function load(track,key){
  if(!key||!track[key])return Promise.resolve(null);
  const url=media(track,key);
  return loadUrl(url);
}
function loadUrl(url){
  if(!images.has(url)){
    const pending=new Promise(resolve=>{const img=new Image();img.onload=()=>resolve(img);img.onerror=()=>{images.delete(url);resolve(null);};img.src=url;});
    images.set(url,pending);
    if(images.size>8)images.delete(images.keys().next().value);
  }
  return images.get(url);
}
function crop(image,ratio=image.width/image.height){
  const sw=Math.min(image.width,image.height*ratio),sh=sw/ratio;
  return [(image.width-sw)/2,(image.height-sh)/2,sw,sh];
}
function fill(ctx,image,x,y,w,h){ctx.drawImage(image,...crop(image,w/h),x,y,w,h);}
function contain(ctx,image,box,ratio=image.width/image.height){
  const [cx,cy,mw,mh]=box,w=Math.min(mw,mh*ratio),h=w/ratio;
  ctx.drawImage(image,...crop(image,ratio),cx-w/2,cy-h/2,w,h);
  return [cx-w/2,cy-h/2,cx+w/2,cy+h/2];
}
function family(name){return name==='맑은 고딕'?'Malgun Gothic':name;}
// 이 기기에 없는 글꼴은 서버(작업실 PC)에 설치된 파일을 내려받아 쓴다. 설치돼 있으면 설치본을 쓴다
const remoteFonts=new Map();
function installedHere(name){const c=document.createElement('canvas').getContext('2d'),sample='가나다라 ABCabc 123';return ['monospace','serif'].some(base=>{c.font=`40px ${base}`;const plain=c.measureText(sample).width;c.font=`40px "${name}", ${base}`;return c.measureText(sample).width!==plain;});}
function ensureFont(name){const f=family(name);if(remoteFonts.has(f))return remoteFonts.get(f);let job=Promise.resolve();
  if(!installedHere(f)&&typeof FontFace==='function'){const face=new FontFace(f,`url("/api/video-fonts/file?name=${encodeURIComponent(name)}")`);job=face.load().then(loaded=>{document.fonts.add(loaded);}).catch(()=>{});}
  remoteFonts.set(f,job);return job;}
// Stored spectrum is whole-track power density, not a time waveform. Integrate
// overlapping frequency ranges into the same 24 bands as the video visualizer.
export function previewSpectrum(track,bars=48){
  const half=Math.max(1,Math.floor(bars/2)),spectrum=track.analysis?.spectrum||[],energy=new Array(half).fill(0);
  for(let i=0;i<spectrum.length;i++){
    const a=20*Math.pow(1100,i/spectrum.length),b=20*Math.pow(1100,(i+1)/spectrum.length);
    if(!Number.isFinite(spectrum[i]))continue;
    for(let band=0;band<half;band++){
      const lo=20*Math.pow(1000,band/half),hi=20*Math.pow(1000,(band+1)/half);
      energy[band]+=Math.pow(10,spectrum[i]/10)*Math.max(0,Math.min(b,hi)-Math.max(a,lo));
    }
  }
  const levels=energy.map(e=>clamp((10*Math.log10(Math.max(e,1e-12))+65)/56,0,1));
  return [...levels].reverse().concat(levels);
}
function wrap(ctx,text,size,width,font,bold,maxLines){
  ctx.font=`${bold?'700':'400'} ${size}px "${family(font)}",sans-serif`;
  const result=[];
  for(const paragraph of String(text).split('\n')){
    let line='';
    for(const char of Array.from(paragraph)){
      if(line&&ctx.measureText(line+char).width>width){result.push(line.trim());line=char.trimStart();}else line+=char;
    }
    if(line)result.push(line.trim());
  }
  return result.length?result:[''];
}
function fitted(ctx,text,size,width,font,bold,maxLines){
  let lines=wrap(ctx,text,size,width,font,bold,maxLines);
  for(let i=0;i<70&&lines.length>maxLines;i++){
    size*=.94;lines=wrap(ctx,text,size,width,font,bold,maxLines);
  }
  return {lines,size};
}
// 크기는 화면 짧은 변 대비 %: unit = 짧은 변/100 픽셀
let unit=7.2;
// 현재 구절 음영: 색을 비워 두면 글자색의 보색, 불투명도 기본 50%
export const complement=c=>'#'+(0xFFFFFF-parseInt(String(c||'#FFFFFF').slice(1,7),16)).toString(16).padStart(6,'0').toUpperCase();
export const highlightColor=p=>p.lyric_highlight_color||complement(p.font_color);
// 가사·제목·부제목 공통 글자 설정의 저장 칸 이름
const section=s=>({font:s+'_font',size:s+'_size',color:s+'_color',bold:s+'_bold',italic:s+'_italic',outline:s+'_outline',outline_color:s+'_outline_color',shadow:s+'_shadow',shadow_color:s+'_shadow_color',band:s+'_band',band_color:s+'_band_color',band_opacity:s+'_band_opacity',x:s+'_x',y:s+'_y'});
export const STYLE_KEYS={lyric:{font:'font',size:'font_size',color:'font_color',bold:'bold',italic:'italic',outline:'outline',outline_color:'outline_color',shadow:'shadow',shadow_color:'shadow_color',band:'lyric_highlight',band_color:'lyric_highlight_color',band_opacity:'lyric_highlight_opacity',x:'lyric_x',y:'lyric_y'},title:section('title'),subtitle:section('subtitle')};
// 지금 적용되는 글자 설정. 제목·부제목의 비워 둔 칸은 예전 설정(기존 Studio) 또는 기본값(흰 글자·굵게·2px)
export function textStyle(track,kind,p,s){
  const k=STYLE_KEYS[s],v=key=>p[k[key]],L=s==='lyric'?{}:track.legacy_video_settings?.[kind]?.[s]||{};
  const font=v('font')||(s==='title'?'hoonsGotic SemiBold':s==='subtitle'?'Segoe UI':'hoonsGotic'),color=v('color')??L.color??'#FFFFFF';
  return {font,size:v('size'),font_color:color,bold:v('bold')??L.bold??true,italic:!!v('italic'),outline:v('outline')??px(L.outline??2),outline_color:v('outline_color')??L.outline_color??'#101018',
    shadow:v('shadow')??px(L.shadow_size??2),shadow_color:v('shadow_color')??L.shadow_color??'#000000',band:!!v('band'),band_color:v('band_color')||complement(color),band_auto:!v('band_color'),
    band_opacity:Math.min(100,Math.max(0,Number(v('band_opacity')??50))),x:v('x'),y:v('y')};
}
const rgba=(c,a)=>`rgba(${parseInt(c.slice(1,3),16)},${parseInt(c.slice(3,5),16)},${parseInt(c.slice(5,7),16)},${a})`;
function highlightFill(p){const c=highlightColor(p),a=Math.min(100,Math.max(0,Number(p.lyric_highlight_opacity??50)))/100;return `rgba(${parseInt(c.slice(1,3),16)},${parseInt(c.slice(3,5),16)},${parseInt(c.slice(5,7),16)},${a})`;}
// 앱 화면 겹침 안내용: 그린 글자 줄 중 가장 넓은 폭
function textWidth(ctx,lines,size,p){ctx.save();ctx.font=`${p.italic?'italic ':''}${p.bold?'700':'400'} ${size}px "${family(p.font)}",sans-serif`;const width=Math.max(0,...lines.map(line=>ctx.measureText(line).width));ctx.restore();return width;}
function drawText(ctx,layout,x,y,p,factor,color=p.font_color){
  const {lines,size}=layout;
  ctx.save();ctx.font=`${p.italic?'italic ':''}${p.bold?'700':'400'} ${size}px "${family(p.font)}",sans-serif`;
  ctx.textAlign='center';ctx.textBaseline='middle';ctx.lineJoin='round';
  ctx.fillStyle=color;ctx.strokeStyle=p.outline_color;ctx.lineWidth=clamp(p.outline,0,1,.19)*unit*2;
  const shadow=clamp(p.shadow,0,1.5,.19)*unit;
  ctx.shadowColor=p.shadow_color;ctx.shadowOffsetX=shadow;ctx.shadowOffsetY=shadow;
  lines.forEach((line,i)=>{const cy=y+(i-(lines.length-1)/2)*size*1.25;if(ctx.lineWidth)ctx.strokeText(line,x,cy);ctx.fillText(line,x,cy);});
  ctx.restore();
}
export async function drawImagePreview(track,kind,p,lyricIndex=0,motion=null){
  const token=++revision,canvas=document.getElementById('imagePreview'),status=document.getElementById('imagePreviewStatus');
  if(!canvas||!status)return;
  const portrait=p.aspect==='9:16',w=portrait?720:1280,h=portrait?1280:720,factor=2/3;unit=Math.min(w,h)/100;
  canvas.dataset.state='loading';status.textContent='이미지를 불러오는 중…';
  const coverKey=track.album_cover?'album_cover':track.image?'image':null;
  const imageKey=track[kind+'_image']?kind+'_image':track.image?'image':null;
  const [cover,background]=await Promise.all([kind==='i2mv'&&motion?.url?loadUrl(motion.url):load(track,kind==='lyric'?coverKey:imageKey),load(track,kind==='lyric'&&p.background==='fixed'?'lyric_background':null)]);
  await Promise.all([p.font,p.title_font,p.subtitle_font].map(font=>ensureFont(font||'Segoe UI').then(()=>document.fonts.load(`32px "${family(font||'Segoe UI')}"`)).catch(()=>{})));
  if(token!==revision||!canvas.isConnected)return;
  canvas.width=w;canvas.height=h;canvas.style.aspectRatio=`${w} / ${h}`;
  const ctx=canvas.getContext('2d'),notes=[],boxes=[];
  // 그린 요소의 자리(화면 %): 앱 화면 버튼·설명과 겹치는지 안내할 때 쓴다
  const mark=(name,x0,y0,x1,y1)=>boxes.push({name,box:[100*x0/w,100*y0/h,100*x1/w,100*y1/h]});
  const spec=layoutOf(p.aspect,kind==='lyric'?p.lyric_layout:'default');
  ctx.fillStyle='#101413';ctx.fillRect(0,0,w,h);
  if(kind==='lyric'){
    const base=p.background==='fixed'?background:cover;
    if(base){
      ctx.save();
      if(p.background==='mirror')ctx.filter=`blur(${clamp(p.blur,5,80,35)*w/1080}px)`;
      // Overscan prevents a transparent blur fringe at the outer edges.
      if(p.background==='mirror')fill(ctx,base,-w*.04,-h*.04,w*1.08,h*1.08);
      else fill(ctx,base,0,0,w,h);
      ctx.restore();
      ctx.fillStyle=`rgba(0,0,0,${clamp(p.darkness,0,.85,.48)})`;ctx.fillRect(0,0,w,h);
    }else if(p.background==='fixed')notes.push('고정 배경 이미지를 등록해 주세요.');
    const shade=portrait?ctx.createLinearGradient(0,h*.52,0,h*.72):ctx.createLinearGradient(w*.40,0,w*.60,0);shade.addColorStop(0,'transparent');shade.addColorStop(1,'rgba(0,0,0,.333)');ctx.fillStyle=shade;ctx.fillRect(0,0,w,h);
    if(cover){
      const ratio=p.cover_ratio==='original'?cover.width/cover.height:p.cover_ratio.split(':').map(Number).reduce((a,b)=>a/b);
      const scale=clamp(p.cover_scale,35,150,100)/100,cx=p.cover_x!=null?w*clamp(p.cover_x,0,100,50)/100:w*spec.cover[0],cy=p.cover_y!=null?h*clamp(p.cover_y,0,100,50)/100:h*spec.cover[1];
      ctx.save();ctx.shadowColor='#0009';ctx.shadowBlur=18*factor;ctx.shadowOffsetY=12*factor;
      mark('커버',...contain(ctx,cover,[cx,cy,w*spec.cover[2]*scale,h*spec.cover[3]*scale],ratio));ctx.restore();
    }else notes.push('앨범 커버를 등록하면 바로 표시됩니다.');
  }else if(cover&&kind==='i2mv'&&motion){ctx.fillStyle='#000';ctx.fillRect(0,0,w,h);const a=motion.fullStart?fullImageBox(cover,w/h):framingBox(cover,w/h,motion.frame),b=framingBox(cover,w/h,motion.end||motion.frame),t=(motion.progress||0)/100;ctx.drawImage(cover,...a.map((v,i)=>v+(b[i]-v)*t),0,0,w,h);}
  else if(cover)contain(ctx,cover,[w/2,h/2,w,h]);
  else notes.push('배경 이미지를 등록하면 바로 표시됩니다.');
  const legacy=track.legacy_video_settings?.[kind]||{};
  const heading=(s,text,size,x,y)=>{const st=textStyle(track,kind,p,s),layout={lines:[text],size};
    if(st.band){const half=size*(.625+.25);ctx.fillStyle=rgba(st.band_color,st.band_opacity/100);ctx.fillRect(0,y-half,w,half*2);}
    drawText(ctx,layout,x,y,st,factor);const half=textWidth(ctx,layout.lines,size,st)/2;mark(s==='title'?'제목':'부제목',x-half,y-size*.625,x+half,y+size*.625);};
  if(p.title_show!==false)heading('title',p.title||track.name,clamp(p.title_size,1,15,4.69)*unit,w*(p.title_x??50)/100,h*clamp(p.title_y,3,95,10)/100);
  if(p.subtitle&&p.subtitle_show!==false)heading('subtitle',p.subtitle,clamp(p.subtitle_size,.5,15,2.96)*unit,w*(p.subtitle_x??50)/100,h*(p.subtitle_y??19)/100);
  const cues=previewLyrics(track),index=Math.round(clamp(lyricIndex,0,Math.max(0,cues.length-1)));
  if(p.captions&&cues.length){
    const region=kind==='lyric'?spec.captions:[10,0,90,100];
    const left=w*region[0]/100,right=w*region[2]/100,top=h*region[1]/100,bottom=h*region[3]/100;
    // 가사 영역(리릭) 또는 화면 전체 안에서 가로 위치를 옮기고, 넘치지 않게 폭을 줄인다(영상과 같은 계산)
    const low=kind==='lyric'?left:0,high=kind==='lyric'?right:w,pad=(clamp(p.outline,0,1,.19)+clamp(p.shadow,0,1.5,.19))*unit+factor;
    const free=p.lyric_x!=null&&p.lyric_x!==''&&!(kind==='lyric'&&p.lyric_auto_layout);
    const x=free?Math.min(high,Math.max(low,w*Number(p.lyric_x)/100)):(left+right)/2;
    const y=h*(kind==='lyric'&&p.lyric_auto_layout?spec.lyric_y:clamp(p.lyric_y,region[1]+3,region[3]-3,79))/100;
    let width=right-left-2*pad;if(free)width=Math.max(1,Math.min(width,2*Math.min(x-low,high-x)-2*pad));
    let size=clamp(p.font_size,1,15,4.44)*unit;const maxLines=Math.round(clamp(p.lines,1,3,2));
    const wrapped=Math.max(...cues.map(text=>fitted(ctx,text,size,width,p.font,p.bold,maxLines).lines.length));
    if(p.neighbors==='stack')size=Math.min(size,(bottom-top)/(5*(wrapped*1.25+.3)));
    const current=fitted(ctx,cues[index],size,width,p.font,p.bold,maxLines),gap=size*(p.neighbors==='stack'?wrapped*1.25+.3:wrapped*.8+.65);
    ctx.save();ctx.beginPath();ctx.rect(low,top,high-low,bottom-top);ctx.clip();
    // 줄 음영: 전체 가사(보이는 구절 전체 영역) + 표시 구절(현재 줄)
    if(p.lyric_highlight&&p.lyric_fx_all){const reach=(p.neighbors==='stack'?2:1)*gap+size*wrapped*.7+(clamp(p.outline,0,1,.19)*2+clamp(p.shadow,0,1.5,.19))*unit+2;const a=Math.max(kind==='lyric'?top:0,y-reach),b=Math.min(kind==='lyric'?bottom:h,y+reach);ctx.fillStyle=highlightFill(p);ctx.fillRect(low,a,high-low,b-a);}
    if(p.lyric_highlight&&p.lyric_fx_current!==false){const half=current.size*(current.lines.length*.625+.25);ctx.fillStyle=highlightFill(p);ctx.fillRect(low,y-half,high-low,half*2);}
    // 그림자 범위: 표시 구절만 끄면 현재 줄 그림자 없음, 전체를 끄면 앞뒤 구절은 기본 그림자(2px)
    const mainStyle=p.lyric_fx_current===false?{...p,shadow:0}:p,sideStyle=p.lyric_fx_all?p:{...p,shadow:px(2),shadow_color:'#000000'};
    const offsets=p.neighbors==='stack'?[-2,-1,1,2]:p.neighbors==='both'?[-1,1]:p.neighbors==='next'?[1]:[];
    for(const offset of offsets){if(index+offset<0||index+offset>=cues.length)continue;ctx.save();if(p.neighbors==='stack')ctx.globalAlpha=Math.abs(offset)===1?170/255:95/255;drawText(ctx,fitted(ctx,cues[index+offset],Math.max(8,size-4*factor),width,p.font,p.bold,maxLines),x,y+offset*gap,sideStyle,factor,kind==='lyric'?'#AAB3C2':legacy.neighbor_color||'#9CA3AF');ctx.restore();}
    drawText(ctx,current,x,y,mainStyle,factor);
    ctx.restore();
    {const half=textWidth(ctx,current.lines,current.size,p)/2,reach=current.lines.length*current.size*.625+(offsets.length?Math.max(...offsets.map(Math.abs))*gap:0);
     mark('가사',Math.max(low,x-half),Math.max(top,y-reach),Math.min(high,x+half),Math.min(bottom,y+reach));}
  }else if(p.captions)notes.push('가사를 등록하면 배치도 함께 확인할 수 있습니다.');
  if(p.visualizer!=='none'){
    const wave=track.analysis?.waveform||[],width=w*clamp(p.visualizer_width,5,100,70)/100,left=(w-width)/2,y=h*clamp(p.visualizer_y,5,97,92)/100;
    const thickness=Math.max(1,clamp(p.visualizer_thickness,.05,3,.37)*unit),reach=clamp(p.visualizer_height,20,300,100)/100;
    ctx.save();ctx.strokeStyle=p.visualizer_color;ctx.fillStyle=p.visualizer_color;ctx.lineWidth=thickness;
    const paint=()=>{
    if(p.visualizer==='wave'){ctx.beginPath();for(let i=0;i<120;i++){const a=wave[Math.floor(i/120*wave.length)]||0,cy=y+a*h*.025*reach*(i%2?1:-1);i?ctx.lineTo(left+i/119*width,cy):ctx.moveTo(left,cy);}ctx.stroke();}
    else {
      const count=Math.max(8,Math.min(64,Math.round(Number(p.visualizer_bars)||48)&~1)),levels=previewSpectrum(track,count),cell=width/count,columns=p.visualizer==='columns';
      const fill=p.visualizer_fill==null||p.visualizer_fill===''?null:clamp(p.visualizer_fill,5,100,60);
      const barWidth=fill!=null?cell*fill/100:columns?Math.min(cell*.95,cell*.72*clamp(p.visualizer_thickness,.05,3,.37)*10.8/4):Math.min(thickness,cell*.95);
      levels.forEach((a,i)=>{
        const amplitude=columns?Math.min(y,Math.max(thickness,a*h*.08*reach)):Math.min(y,h-y,Math.max(thickness/2,a*h*.04*reach));
        const barHeight=columns?amplitude:amplitude*2;
        const radius=Math.min(barWidth,barHeight)/2*clamp(p.visualizer_roundness,0,100,70)/100;
        ctx.beginPath();ctx.roundRect(left+(width-barWidth)*i/(count-1),y-amplitude,barWidth,barHeight,radius);ctx.fill();
      });
    }
    };
    const offset=clamp(p.visualizer_shadow,0,1.5,.37)*unit;
    if(offset){ctx.save();ctx.translate(offset,offset);ctx.fillStyle=p.visualizer_shadow_color;ctx.strokeStyle=p.visualizer_shadow_color;paint();ctx.restore();}
    paint();ctx.restore();
    const up=h*(p.visualizer==='columns'?.08:p.visualizer==='wave'?.025:.04)*reach;mark('시각화',left,y-up,left+width,p.visualizer==='columns'?y:y+up);
  }
  if(portrait){
    // 켜 둔 앱 화면(Instagram 릴스 · YouTube Shorts)을 겹쳐 그린다. 막지 않고 겹치는 요소만 안내한다
    notes.push(...overlayNotes(boxes));
    drawOverlays(ctx,w,h,{song:p.title||track.name});
  }
  status.textContent=notes.join(' ')||'이미지와 설정이 바로 반영됩니다.';
  canvas.dataset.state='ready';canvas.dataset.track=track.id;canvas.dataset.profile=kind;
  canvas.dataset.settings=JSON.stringify(p);canvas.dataset.lyric=String(index);
}
