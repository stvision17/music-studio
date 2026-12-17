import {media, mediaFile, time, thumb} from './views.js?v=129';
const audio = document.querySelector('#audio');
let track=null, mode='source', gainNode=null, context=null, onMode=()=>{}, warning=()=>{};
const $=id=>document.getElementById(id);
const MODE_NAMES={source:'원본',cleaned:'Deshimmer 정리본',preview:'튜닝본',master:'완성본',residual:'제거된 노이즈 성분'};
export const getMode=()=>mode;
// 들어보기 카드의 재생 버튼도 지금 상태(재생/일시 정지)를 보여 준다
export function syncListenPlay(){document.querySelectorAll('[data-listen-play]').forEach(b=>{b.textContent=audio.paused?'▶':'Ⅱ';b.setAttribute('aria-label',audio.paused?'재생':'일시 정지');});}
export async function playAudio(){await setup();await audio.play();}
export function initPlayer(callback, notify) {
  onMode=callback; warning=notify;
  $('playButton').onclick=async()=>{try{if(audio.paused)await playAudio();else audio.pause();}catch{warning('음원을 재생하지 못했습니다. 파일과 서버 연결을 확인해 주세요.');}};
  $('seek').oninput=e=>{if(Number.isFinite(audio.duration))audio.currentTime=audio.duration*Number(e.target.value)/1000;};
  $('volume').oninput=applyGain;
  $('match').onchange=applyGain;
  audio.onplay=()=>{$('playButton').textContent='Ⅱ';$('playButton').setAttribute('aria-label','일시 정지');syncListenPlay();};
  audio.onpause=()=>{$('playButton').textContent='▶';$('playButton').setAttribute('aria-label','재생');syncListenPlay();};
  audio.ontimeupdate=()=>{ $('currentTime').textContent=time(audio.currentTime);$('seek').value=audio.duration?audio.currentTime/audio.duration*1000:0;drawWave();};
  audio.onloadedmetadata=()=>{$('duration').textContent=time(audio.duration);};
  audio.onerror=()=>warning('재생 파일을 열지 못했습니다. 서버 연결을 확인해 주세요.');
}
async function setup(){
  if(!context){context=new AudioContext();gainNode=context.createGain();context.createMediaElementSource(audio).connect(gainNode).connect(context.destination);applyGain();}
  if(context.state==='suspended')await context.resume();
}
function applyGain(){
  let gain=1;
  if(track && $('match').checked && mode!=='residual'){
    const levels={source:track.analysis?.lufs,preview:track.preview_metrics?.lufs,cleaned:track.cleanup_report?.after?.lufs,master:track.master_report?.after?.lufs};
    const values=Object.values(levels).filter(v=>Number.isFinite(v));
    if(values.length && Number.isFinite(levels[mode])) gain=10**((Math.min(...values)-levels[mode])/20);
  }
  const value=gain*Number($('volume').value);
  if(gainNode)gainNode.gain.value=value;else audio.volume=Math.min(1,value);
}
export async function chooseTrack(next, nextMode='source', preserve=false){
  const same=track?.id===next?.id;
  const position=preserve&&same?audio.currentTime:0, playing=preserve&&same&&!audio.paused;
  track=next;
  if(!next){audio.pause();audio.removeAttribute('src');$('playButton').disabled=true;return;}
  mode=MODE_NAMES[nextMode]&&mediaFile(next,nextMode)?nextMode:'source';   // bitwize 후보는 팝업 플레이어가 재생한다
  const url=media(next,mode);
  if(audio.getAttribute('src')!==url){
    audio.pause();audio.src=url;
    audio.addEventListener('loadedmetadata',async()=>{
      audio.currentTime=Math.min(position,audio.duration||0);if(playing){try{await setup();await audio.play();}catch{}}
    },{once:true});
  }
  $('playerTitle').textContent=next.name;
  {const art=document.querySelector('.player .mini-art'),src=thumb(next);if(art)art.innerHTML=src?`<img src="${src}" alt="">`:'♫';}
  $('playerMode').textContent=MODE_NAMES[mode]+' · '+(next.analysis?time(next.analysis.duration):'분석 중');
  $('playButton').disabled=false;applyGain();onMode(mode);drawWave();
}
export function refreshPlayer(next){if(track?.id===next?.id){track=next;applyGain();$('playerMode').textContent=MODE_NAMES[mode]+' · '+(next.analysis?time(next.analysis.duration):'분석 중');if(audio.getAttribute('src')!==media(next,mode))chooseTrack(next,mode,true);}}
export function drawWave(){
  const canvas=$('waveform');if(!canvas||!track?.analysis)return;
  const {ctx,w,h}=prepare(canvas);
  const wave=track.analysis.waveform, fraction=audio.duration?audio.currentTime/audio.duration:0;
  const n=Math.floor(w/3);
  for(let i=0;i<n;i++){
    const value=wave[Math.min(wave.length-1,Math.floor(i/n*wave.length))]||0;
    const height=Math.max(2,Math.sqrt(value)*h*.8);
    ctx.fillStyle=i/n<fraction?'#f0b36c':'#505661';ctx.fillRect(i*3,(h-height)/2,1.5,height);
  }
  canvas.onclick=e=>{if(audio.duration)audio.currentTime=Math.max(0,Math.min(1,(e.clientX-canvas.getBoundingClientRect().left)/w))*audio.duration;};
}
function prepare(canvas){const r=canvas.getBoundingClientRect(),dpr=devicePixelRatio||1;canvas.width=r.width*dpr;canvas.height=r.height*dpr;const ctx=canvas.getContext('2d');ctx.scale(dpr,dpr);return{ctx,w:r.width,h:r.height};}
let graphContext=null;
export function drawSpectrum(track,settings){
  const canvas=$('spectrum');if(!canvas||!track?.analysis)return;
  const {ctx,w,h}=prepare(canvas),left=28,right=w-12,top=12,bottom=h-15;
  const x=f=>left+Math.log(f/20)/Math.log(1100)*(right-left);
  const y=db=>top+(12-db)/36*(bottom-top);
  ctx.font='9px Segoe UI';ctx.fillStyle='#72877a';ctx.lineWidth=1;
  for(const db of [12,6,0,-6,-12,-18,-24]){ctx.strokeStyle=db===0?'#454a54':'#2c2f36';ctx.beginPath();ctx.moveTo(left,y(db));ctx.lineTo(right,y(db));ctx.stroke();ctx.fillText((db>0?'+':'')+db,0,y(db)+3);}
  for(const f of [20,50,100,250,500,1000,2000,5000,10000,20000]){ctx.strokeStyle='#2b2e35';ctx.beginPath();ctx.moveTo(x(f),top);ctx.lineTo(x(f),bottom);ctx.stroke();}
  // 튜닝할 소리가 정리본이면 정리본 분포를 그린다(분석 전이면 원본)
  const useCleaned=settings&&settings.source!=='original'&&(settings.source==='cleaned'||track.cleaned)&&track.cleaned_analysis?.file===track.cleaned;
  const values=(useCleaned?track.cleaned_analysis:track.analysis).spectrum,max=Math.max(...values);
  ctx.beginPath();ctx.moveTo(left,bottom);
  values.forEach((v,i)=>ctx.lineTo(left+i/(values.length-1)*(right-left),bottom-Math.max(0,(v-max+50)/50)*(bottom-top)*.75));
  ctx.lineTo(right,bottom);ctx.closePath();const grad=ctx.createLinearGradient(0,top,0,bottom);grad.addColorStop(0,'#a0a6b24d');grad.addColorStop(1,'#717a8b08');ctx.fillStyle=grad;ctx.fill();ctx.strokeStyle='#717a8b80';ctx.stroke();
  // Exact RBJ biquad magnitude response, matching FFmpeg's two-pole filters.
  const dbResponse=(type,hz,q,gain,f)=>{
    const a=10**(gain/40),omega=2*Math.PI*hz/48000,alpha=Math.sin(omega)/(2*q),c=Math.cos(omega);let b0,b1,b2,a0,a1,a2;
    if(type==='peak'){b0=1+alpha*a;b1=-2*c;b2=1-alpha*a;a0=1+alpha/a;a1=-2*c;a2=1-alpha/a;}
    else {const hp=type==='highpass';b0=(1+(hp?1:-1)*c)/2;b1=(hp?-1:1)*(1+(hp?1:-1)*c);b2=b0;a0=1+alpha;a1=-2*c;a2=1-alpha;}
    const theta=2*Math.PI*f/48000,co=Math.cos(theta),si=Math.sin(theta),co2=Math.cos(2*theta),si2=Math.sin(2*theta);
    return 10*Math.log10(Math.max(1e-16,((b0+b1*co+b2*co2)**2+(b1*si+b2*si2)**2)/((a0+a1*co+a2*co2)**2+(a1*si+a2*si2)**2)));
  };
  const eq=[['bass',100,.7],['mud',320,.8],['mid',1000,.7],['presence',2600,.7],['harsh',4800,1],['air',10000,.7]];
  ctx.save();ctx.beginPath();ctx.rect(left,top,right-left,bottom-top);ctx.clip();ctx.beginPath();
  for(let i=0;i<=300;i++){
    const f=20*1100**(i/300);let db=0;
    if(settings.highpass)db+=dbResponse('highpass',settings.highpass,Math.SQRT1_2,0,f);
    if(settings.lowpass<22000)db+=dbResponse('lowpass',settings.lowpass,Math.SQRT1_2,0,f);
    eq.forEach(([key,hz,q])=>{if(settings[key])db+=dbResponse('peak',hz,q,settings[key],f);});
    if(settings.notch_db)db+=dbResponse('peak',settings.notch_hz,settings.notch_q,settings.notch_db,f);
    if(!i)ctx.moveTo(x(f),y(db));else ctx.lineTo(x(f),y(db));
  }
  ctx.strokeStyle='#f0b36c';ctx.lineWidth=2;ctx.shadowColor='#f0b36c50';ctx.shadowBlur=8;ctx.stroke();ctx.restore();
  eq.forEach(([key,hz])=>{ctx.beginPath();ctx.arc(x(hz),y(settings[key]),3,0,Math.PI*2);ctx.fillStyle='#f0b36c';ctx.fill();});
}
