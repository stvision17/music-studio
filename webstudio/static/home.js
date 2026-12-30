// 내맘플리 · 듣는 사람을 위한 페이지: 곡 목록과 폰 모양 리릭 플레이어(곡마다 저장된 리릭 영상 설정대로)
import {lyricScreen} from '/lyric-screen.js?v=ui-10';
const $=id=>document.getElementById(id),audio=$('audio'),screen=lyricScreen($('stage'),audio,$('screenBg'));
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const time=v=>`${Math.floor((v||0)/60)}:${String(Math.floor((v||0)%60)).padStart(2,'0')}`;
const store={get(k){try{return localStorage.getItem(k);}catch{return null;}},set(k,v){try{localStorage.setItem(k,v);}catch{}}};
const PLAY='M8 5v14l11-7z',PAUSE='M7 5h4v14H7zM13 5h4v14h-4z';
let songs=[],current=-1;
// 셔플: 곡 순서를 한 번 섞어 두고 그 순서로 이전·다음. 반복: off(목록 끝에서 멈춤) → all → one
const REPEAT='M7 7h10v3l4-4-4-4v3H5v6h2zm10 10H7v-3l-4 4 4 4v-3h12v-6h-2z',ONE='M13 15V9h-1l-2 1v1h1.5v4z';
const REPEAT_LABEL={off:'반복 안 함',all:'전체 반복',one:'한 곡 반복'};
let shuffle=store.get('nmp-shuffle')==='1',repeat=REPEAT_LABEL[store.get('nmp-repeat')]?store.get('nmp-repeat'):'all',order=[];

// 커버가 없는 곡은 제목 첫 글자와 곡마다 다른 색으로 대신한다
const hue=s=>[...String(s.name||'')].reduce((h,c)=>(h*31+c.charCodeAt(0))%360,7);
const fallback=s=>`<span class="art-fallback" style="--h:${hue(s)}"><span>${esc([...String(s.name||'♪').replace(/^[\d.\s]+/,'')][0]||'♪')}</span></span>`;
const artwork=s=>s.cover?`<img src="${esc(s.cover)}" alt="" loading="lazy" decoding="async" width="640" height="640" data-fallback="${esc(s.id)}">`:fallback(s);
document.addEventListener('error',e=>{const img=e.target;if(img.tagName==='IMG'&&img.dataset.fallback){const s=songs.find(x=>x.id===img.dataset.fallback);if(s)img.outerHTML=fallback(s);}},true);

// 올린 날: 올해면 '12월 14일', 지난해 곡은 연도까지
const day=v=>{const d=new Date(v);if(!Number.isFinite(+d))return '';const o={month:'long',day:'numeric'};if(d.getFullYear()!==new Date().getFullYear())o.year='numeric';return d.toLocaleDateString('ko-KR',o);};
const shown=()=>{const q=$('search').value.trim().toLowerCase();return songs.filter(s=>s.name.toLowerCase().includes(q));};
function list(){
  const items=shown();
  $('songCount').textContent=songs.length?`${items.length}곡`:'';
  $('songs').innerHTML=items.map(s=>`<article class="song-card ${songs[current]?.id===s.id?'playing':''}" data-song="${s.id}"><button class="album" data-play="${s.id}" aria-label="${esc(s.name)} 재생">${artwork(s)}<span class="eq" aria-hidden="true"><i></i><i></i><i></i></span></button><h3 title="${esc(s.name)}">${esc(s.name)}</h3><div class="song-meta"><span>${day(s.created)}</span><span>${time(s.duration)}</span></div></article>`).join('');
  $('catalogMessage').textContent=items.length?'':songs.length?'찾는 곡이 없습니다. 다른 이름으로 찾아보세요.':'아직 올라온 곡이 없습니다. 작업실에서 곡을 완성하면 여기에서 들을 수 있습니다.';
}
function selectSong(index){
  current=(index+songs.length)%songs.length;
  const s=songs[current];
  audio.src=s.audio;store.set('nmp-song',s.id);store.set('nmp-at',savedAt=0);
  $('backdrop').style.backgroundImage=s.cover?`url("${s.cover}")`:'none';
  screen.setSong(s);
  $('playerTitle').textContent=s.name;
  $('playerStatus').hidden=true;
  if(media)media.metadata=new MediaMetadata({title:s.name,artist:'내맘플리',artwork:s.cover?[{src:new URL(s.cover,location.href).href}]:[]});
  $('duration').textContent=time(s.duration);$('elapsed').textContent='0:00';$('seek').value=0;
  playerState();
}
function playerState(){
  const playing=!audio.paused;
  if(media)media.playbackState=playing?'playing':'paused';
  document.body.classList.toggle('playing',playing);
  $('toggleIcon').setAttribute('d',playing?PAUSE:PLAY);
  $('toggle').setAttribute('aria-label',playing?'일시정지':'재생');
  document.querySelectorAll('[data-song]').forEach(card=>card.classList.toggle('playing',songs[current]?.id===card.dataset.song));
  document.querySelectorAll('.shelf-item').forEach(b=>b.classList.toggle('playing',songs[current]?.id===b.dataset.play));
}
function playerError(message){$('playerStatus').textContent=message;$('playerStatus').hidden=false;}
// 사파리는 곡 정보를 받기 전의 위치 지정을 버리므로 받은 뒤에 옮긴다
function resumeAt(at){
  const src=audio.src;store.set('nmp-at',savedAt=at|0);$('elapsed').textContent=time(at);
  audio.addEventListener('loadedmetadata',()=>{if(audio.src===src)audio.currentTime=at;},{once:true});
}
let playRequest=0,savedAt=0;   // savedAt: 이어듣기용으로 마지막에 저장한 재생 위치(초)
async function play(index){
  if(!songs.length||index<0)return;
  const request=++playRequest;
  screen.connect();   // 시각화 연결은 재생 버튼을 누른 그 순간에만 된다
  if(index===current&&!audio.paused){audio.pause();return;}
  if(index!==current)selectSong(index);
  else if(audio.error){const at=audio.currentTime;audio.load();resumeAt(at);}   // 끊겼던 곡은 다시 받아야 살아난다
  try{await audio.play();}catch(error){if(request===playRequest&&error.name!=='AbortError')playerError('재생 버튼을 눌러 다시 시도하세요.');}
  if(request===playRequest)playerState();
}
// 잠금화면·이어폰 버튼: 곡 제목·커버와 재생 · 이전 · 다음 · 위치 이동
const media=window.MediaMetadata&&navigator.mediaSession;
if(media)for(const [name,run] of Object.entries({play:()=>{if(audio.paused)play(Math.max(0,current));},pause:()=>audio.pause(),
  previoustrack:()=>previous(),nexttrack:()=>next(),seekto:d=>{audio.currentTime=d.seekTime;}}))try{media.setActionHandler(name,run);}catch{}
function mediaPosition(){if(media?.setPositionState&&audio.duration>0&&Number.isFinite(audio.duration))media.setPositionState({duration:audio.duration,playbackRate:audio.playbackRate,position:Math.min(audio.currentTime,audio.duration)});}
function makeOrder(){
  order=songs.map((_,i)=>i);
  if(shuffle){for(let i=order.length-1;i>0;i--){const j=Math.random()*(i+1)|0;[order[i],order[j]]=[order[j],order[i]];}const k=order.indexOf(current);if(k>0)[order[0],order[k]]=[order[k],order[0]];}
}
const step=d=>order[(order.indexOf(current)+d+order.length)%order.length];
const next=()=>play(current<0?0:step(1));
const previous=()=>{if(audio.currentTime>3)audio.currentTime=0;else play(current<0?0:step(-1));};
function modeState(){
  $('shuffle').setAttribute('aria-pressed',String(shuffle));
  $('repeat').setAttribute('aria-label',REPEAT_LABEL[repeat]);$('repeat').classList.toggle('on',repeat!=='off');
  $('repeatIcon').setAttribute('d',repeat==='one'?REPEAT+ONE:REPEAT);
}
$('shuffle').onclick=()=>{shuffle=!shuffle;store.set('nmp-shuffle',shuffle?'1':'0');makeOrder();modeState();};
$('repeat').onclick=()=>{repeat={off:'all',all:'one',one:'off'}[repeat];store.set('nmp-repeat',repeat);modeState();};
modeState();

document.addEventListener('click',e=>{
  const b=e.target.closest('[data-play]');if(b){play(songs.findIndex(s=>s.id===b.dataset.play));closeSheet();}
});
// 스마트폰: 플레이어 화면은 그대로 두고, '목록'을 누르면 곡 목록·소개·연결을 전체 화면으로 덮어 연다
function sheet(open){
  if(document.body.classList.contains('sheet-open')===open)return;
  document.body.classList.toggle('sheet-open',open);$('openSheet').setAttribute('aria-expanded',String(open));
  if(open){$('page').scrollTop=0;$('closeSheet').focus();}else $('openSheet').focus();
}
// 방문 기록을 하나 쌓아, 휴대폰의 뒤로가기가 사이트를 나가지 않고 목록만 닫게 한다
const closeSheet=()=>{if(document.body.classList.contains('sheet-open'))history.back();};
$('openSheet').onclick=()=>{history.pushState({sheet:true},'');sheet(true);};$('closeSheet').onclick=closeSheet;
addEventListener('popstate',()=>sheet(!!history.state?.sheet));
document.addEventListener('keydown',e=>{if(e.key==='Escape')closeSheet();});
$('search').addEventListener('input',list);
// 왼쪽 페이지: 휠 한 번에 한 화면. 곡 목록 안에서는 목록을 먼저 끝까지 내린다
{const page=$('page'),grid=$('songs'),pages=[...page.querySelectorAll('main > section')];let lock=0;
 page.addEventListener('wheel',e=>{
   if(e.ctrlKey||Math.abs(e.deltaY)<Math.abs(e.deltaX))return;
   const down=e.deltaY>0;
   if(e.target.closest('#songs')&&(down?grid.scrollTop+grid.clientHeight<grid.scrollHeight-1:grid.scrollTop>0))return;
   e.preventDefault();
   if(Date.now()<lock||Math.abs(e.deltaY)<4)return;
   lock=Date.now()+800;
   const at=page.scrollTop+page.querySelector('.site-head').offsetHeight+2,now=pages.reduce((n,p,i)=>p.offsetTop<=at?i:n,0);
   go(pages[Math.max(0,Math.min(pages.length-1,now+(down?1:-1)))]);
 },{passive:false});
 // 페이지 안 이동(메뉴 링크)도 왼쪽 칸만 움직인다(문서 전체가 밀려 올라가지 않게)
 const go=section=>page.scrollTo({top:section.offsetTop-page.querySelector('.site-head').offsetHeight,behavior:'smooth'});
 page.addEventListener('click',e=>{const a=e.target.closest('a[href^="#"]'),to=a&&document.getElementById(a.getAttribute('href').slice(1));if(to){e.preventDefault();go(to);}});}
$('heroPlay').onclick=()=>play(0);
$('toggle').onclick=()=>play(Math.max(0,current));
$('next').onclick=next;$('previous').onclick=previous;
$('seek').oninput=()=>{if(Number.isFinite(audio.duration))audio.currentTime=Number($('seek').value)/1000*audio.duration;};
audio.ontimeupdate=()=>{$('lineNow').textContent=songs[current]?.cues?.find(c=>c[0]<=audio.currentTime&&audio.currentTime<c[1])?.[2]||'';if(Math.abs(audio.currentTime-savedAt)>5)store.set('nmp-at',savedAt=audio.currentTime|0);$('elapsed').textContent=time(audio.currentTime);if(Number.isFinite(audio.duration)){$('duration').textContent=time(audio.duration);$('seek').value=audio.currentTime/audio.duration*1000;}};
audio.onseeked=()=>{screen.draw();mediaPosition();};
audio.onloadedmetadata=mediaPosition;
audio.onplay=()=>{playerState();screen.run();};
audio.onplaying=()=>{$('playerStatus').hidden=true;mediaPosition();};
audio.onpause=playerState;
audio.onended=()=>{
  if(repeat==='one'||(repeat==='all'&&songs.length===1)){audio.currentTime=0;audio.play().catch(()=>{});}
  else if(repeat==='all'||order.indexOf(current)<order.length-1)next();
  else playerState();
};
audio.onerror=()=>{if(audio.src){playerError('음원을 불러오지 못했습니다. 잠시 뒤 다시 재생해 주세요.');playerState();}};
// 키보드: 스페이스 재생·정지, ←/→ 5초, Shift+←/→ 이전·다음 곡
document.addEventListener('keydown',e=>{
  if(e.target.closest('input,textarea,select,[contenteditable]'))return;
  if(e.code==='Space'&&!e.target.closest('button,a')){e.preventDefault();play(Math.max(0,current));}
  else if(e.key==='ArrowRight'&&e.shiftKey)next();
  else if(e.key==='ArrowLeft'&&e.shiftKey)previous();
  else if(e.key==='ArrowRight'&&Number.isFinite(audio.duration))audio.currentTime=Math.min(audio.duration,audio.currentTime+5);
  else if(e.key==='ArrowLeft')audio.currentTime=Math.max(0,audio.currentTime-5);
});
$('year').textContent=new Date().getFullYear();
try{
  const response=await fetch('/api/catalog');if(!response.ok)throw Error();
  songs=(await response.json()).songs;list();makeOrder();
  // 첫 화면: 가장 최근에 올린 다섯 곡의 커버. 누르면 바로 재생
  const recent=[...songs].sort((a,b)=>String(b.created).localeCompare(String(a.created))).slice(0,5);
  if(recent.length){$('shelf').innerHTML=recent.map(s=>`<button class="shelf-item" data-play="${s.id}" aria-label="${esc(s.name)} 재생"><span class="shelf-art">${artwork(s)}</span><span class="shelf-name">${esc(s.name)}</span><small>${day(s.created)}</small></button>`).join('');document.querySelector('.shelf').hidden=false;}
  const finished=songs.filter(s=>s.finished).length;
  $('finishedLine').textContent=finished?`지금까지 ${finished}곡을 완성해 올렸습니다.`:'';
  if(songs.length){const last=songs.findIndex(s=>s.id===store.get('nmp-song')),at=Number(store.get('nmp-at'))||0;selectSong(last>=0?last:0);if(last>=0&&at&&at<songs[last].duration-10)resumeAt(at);makeOrder();}
  else{playerError('아직 올라온 곡이 없습니다.');['heroPlay','toggle','previous','next','shuffle','repeat'].forEach(id=>$(id).disabled=true);$('playerTitle').textContent='곧 첫 곡이 올라옵니다';}
}catch{$('catalogMessage').textContent='곡 목록을 불러오지 못했습니다. 페이지를 새로 고쳐 주세요.';$('songCount').textContent='';playerError('곡 목록을 불러오지 못했습니다.');}
