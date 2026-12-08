// 내맘플리 · 듣는 사람을 위한 페이지: 곡 목록과 고정 플레이어(이전·다음·대기열·가사·이어 듣기)
const $=id=>document.getElementById(id),audio=$('audio');
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const time=v=>`${Math.floor((v||0)/60)}:${String(Math.floor((v||0)%60)).padStart(2,'0')}`;
const store={get(k){try{return localStorage.getItem(k);}catch{return null;}},set(k,v){try{localStorage.setItem(k,v);}catch{}}};
const PLAY='M8 5v14l11-7z',PAUSE='M7 5h4v14H7zM13 5h4v14h-4z';
let songs=[],current=-1,filter='all';

// 커버가 없는 곡은 제목 첫 글자와 곡마다 다른 색으로 대신한다
const hue=s=>[...String(s.name||'')].reduce((h,c)=>(h*31+c.charCodeAt(0))%360,7);
const fallback=s=>`<span class="art-fallback" style="--h:${hue(s)}"><span>${esc([...String(s.name||'♪').replace(/^[\d.\s]+/,'')][0]||'♪')}</span></span>`;
const artwork=(s,lazy=true)=>s.cover?`<img src="${esc(s.cover)}" alt="" ${lazy?'loading="lazy"':''} data-fallback="${esc(s.id)}">`:fallback(s);
document.addEventListener('error',e=>{const img=e.target;if(img.tagName==='IMG'&&img.dataset.fallback){const s=songs.find(x=>x.id===img.dataset.fallback);if(s)img.outerHTML=fallback(s);}},true);

const shown=()=>{const q=$('search').value.trim().toLowerCase();return songs.filter(s=>(filter!=='finished'||s.finished)&&s.name.toLowerCase().includes(q));};
function list(){
  const items=shown();
  $('songCount').textContent=songs.length?`${items.length}곡${filter==='finished'?' (완성곡)':''}`:'';
  $('songs').innerHTML=items.map(s=>`<article class="song-card ${songs[current]?.id===s.id?'playing':''}" data-song="${s.id}"><button class="album" data-play="${s.id}" aria-label="${esc(s.name)} 재생">${artwork(s)}<span class="eq" aria-hidden="true"><i></i><i></i><i></i></span></button><h3 title="${esc(s.name)}">${esc(s.name)}</h3><div class="song-meta"><span>${s.finished?'완성곡':'작업 중인 곡'}</span><span>${time(s.duration)}</span></div></article>`).join('');
  $('catalogMessage').textContent=items.length?'':songs.length?'찾는 곡이 없습니다. 다른 이름으로 찾아보세요.':'아직 올라온 곡이 없습니다. 작업실에서 곡을 완성하면 여기에서 들을 수 있습니다.';
}
function queue(){
  $('panelQueue').innerHTML=songs.map((s,i)=>`<li class="${i===current?'current':''}"><button data-play="${s.id}"><span class="q-art">${artwork(s)}</span><strong>${esc(s.name)}</strong><small>${time(s.duration)}</small></button></li>`).join('');
}
function lyrics(){
  const s=songs[current];if(!s){$('panelLyrics').textContent='';return;}
  $('panelLyrics').innerHTML=`<h3>${esc(s.name)}</h3>${s.description?`<p class="about-song">${esc(s.description)}</p>`:''}${s.lyrics?esc(s.lyrics):'<span class="about-song">이 곡은 아직 가사가 올라오지 않았습니다.</span>'}`;
}
function selectSong(index){
  current=(index+songs.length)%songs.length;
  const s=songs[current];
  audio.src=s.audio;store.set('nmp-song',s.id);
  $('featuredCover').innerHTML=artwork(s,false);
  $('playerArt').innerHTML=artwork(s,false);
  $('backdrop').style.backgroundImage=s.cover?`url("${s.cover}")`:'none';
  $('nowTitle').textContent=s.name;$('nowMeta').textContent=`${s.finished?'완성곡':'작업 중인 곡'}, ${time(s.duration)}`;
  $('playerTitle').textContent=s.name;$('playerSub').textContent=current+1<songs.length?`다음 곡: ${songs[(current+1)%songs.length].name}`:'마지막 곡';
  $('playerStatus').hidden=true;
  $('duration').textContent=time(s.duration);$('elapsed').textContent='0:00';$('seek').value=0;
  queue();lyrics();playerState();
}
function playerState(){
  const playing=!audio.paused;
  document.body.classList.toggle('playing',playing);
  $('toggleIcon').setAttribute('d',playing?PAUSE:PLAY);
  $('toggle').setAttribute('aria-label',playing?'일시정지':'재생');
  $('nowState').textContent=playing?'재생 중':'지금 곡';
  $('featuredCover').setAttribute('aria-label',songs[current]?`${songs[current].name} ${playing?'일시정지':'재생'}`:'음악 재생');
  document.querySelectorAll('[data-song]').forEach(card=>card.classList.toggle('playing',songs[current]?.id===card.dataset.song));
  document.querySelectorAll('#panelQueue li').forEach((li,i)=>li.classList.toggle('current',i===current));
}
function playerError(message){$('playerStatus').textContent=message;$('playerStatus').hidden=false;}
let playRequest=0;
async function play(index){
  if(!songs.length||index<0)return;
  const request=++playRequest;
  if(index===current&&!audio.paused){audio.pause();return;}
  if(index!==current)selectSong(index);
  try{await audio.play();}catch(error){if(request===playRequest&&error.name!=='AbortError')playerError('재생 버튼을 눌러 다시 시도하세요.');}
  if(request===playRequest)playerState();
}
const next=()=>play(current<0?0:(current+1)%songs.length);
const previous=()=>{if(audio.currentTime>3)audio.currentTime=0;else play(current<0?0:(current-1+songs.length)%songs.length);};
function openPanel(open=$('panel').hidden){$('panel').hidden=!open;$('panelToggle').setAttribute('aria-expanded',String(open));}
function showTab(tab){document.querySelectorAll('[data-tab]').forEach(b=>{const on=b.dataset.tab===tab;b.classList.toggle('active',on);b.setAttribute('aria-selected',String(on));});$('panelLyrics').hidden=tab!=='lyrics';$('panelQueue').hidden=tab!=='queue';}

document.addEventListener('click',e=>{
  const b=e.target.closest('[data-play]');if(b)play(songs.findIndex(s=>s.id===b.dataset.play));
  const f=e.target.closest('[data-filter]');if(f){filter=f.dataset.filter;document.querySelectorAll('[data-filter]').forEach(x=>{x.classList.toggle('active',x===f);x.setAttribute('aria-pressed',String(x===f));});list();}
  const t=e.target.closest('[data-tab]');if(t)showTab(t.dataset.tab);
});
$('search').addEventListener('input',list);
$('heroPlay').onclick=()=>play(0);
$('featuredCover').onclick=$('toggle').onclick=()=>play(Math.max(0,current));
$('next').onclick=next;$('previous').onclick=previous;
$('panelToggle').onclick=$('playerArt').onclick=()=>openPanel();$('panelClose').onclick=()=>openPanel(false);
$('seek').oninput=()=>{if(Number.isFinite(audio.duration))audio.currentTime=Number($('seek').value)/1000*audio.duration;};
$('volume').oninput=()=>{audio.volume=Number($('volume').value);store.set('nmp-volume',$('volume').value);};
{const v=Number(store.get('nmp-volume'));audio.volume=Number.isFinite(v)&&store.get('nmp-volume')!==null?v:.8;$('volume').value=audio.volume;}
audio.ontimeupdate=()=>{$('elapsed').textContent=time(audio.currentTime);if(Number.isFinite(audio.duration)){$('duration').textContent=time(audio.duration);$('seek').value=audio.currentTime/audio.duration*1000;}};
audio.onplay=audio.onpause=playerState;
audio.onended=()=>{if(songs.length>1)next();else playerState();};
audio.onerror=()=>{if(audio.src){playerError('음원을 불러오지 못했습니다. 잠시 뒤 다시 재생해 주세요.');playerState();}};
// 키보드: 스페이스 재생·정지, ←/→ 5초, Shift+←/→ 이전·다음 곡, Esc 패널 닫기
document.addEventListener('keydown',e=>{
  if(e.target.closest('input,textarea,select,[contenteditable]'))return;
  if(e.code==='Space'&&!e.target.closest('button,a')){e.preventDefault();play(Math.max(0,current));}
  else if(e.key==='ArrowRight'&&e.shiftKey)next();
  else if(e.key==='ArrowLeft'&&e.shiftKey)previous();
  else if(e.key==='ArrowRight'&&Number.isFinite(audio.duration))audio.currentTime=Math.min(audio.duration,audio.currentTime+5);
  else if(e.key==='ArrowLeft')audio.currentTime=Math.max(0,audio.currentTime-5);
  else if(e.key==='Escape')openPanel(false);
});
$('year').textContent=new Date().getFullYear();
try{
  const response=await fetch('/api/catalog');if(!response.ok)throw Error();
  songs=(await response.json()).songs;list();
  const finished=songs.filter(s=>s.finished).length;
  $('finishedLine').textContent=finished?`지금까지 ${finished}곡을 완성해 올렸습니다.`:'';
  if(songs.length){const last=songs.findIndex(s=>s.id===store.get('nmp-song'));selectSong(last>=0?last:0);}
  else{playerError('아직 올라온 곡이 없습니다.');['heroPlay','featuredCover','toggle','previous','next'].forEach(id=>$(id).disabled=true);$('nowTitle').textContent='곧 첫 곡이 올라옵니다';}
}catch{$('catalogMessage').textContent='곡 목록을 불러오지 못했습니다. 페이지를 새로 고쳐 주세요.';$('songCount').textContent='';playerError('곡 목록을 불러오지 못했습니다.');}
