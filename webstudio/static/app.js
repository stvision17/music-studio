import * as V from './views.js?v=153';
import * as PM from './playlist-math.js?v=153';
import * as P from './production.js?v=153';
import {mountTiming} from './timing.js?v=153';
import {drawImagePreview,complement} from './image-preview.js?v=153';
import * as I from './i2mv.js?v=153';
import {writes,counted} from './writes.js?v=153';
import * as M from './aimv.js?v=153';
import {editCover} from './framing.js?v=153';
import {bitwizeDialog,chosenGenre,targetState,passagesOf} from './bitwize.js?v=153';
import * as BWP from './bitwize_player.js?v=153';
import {createSunoImport} from './suno-import.js?v=153';
import {createTuner} from './tuner.js?v=153';
import {initPlayer,chooseTrack,refreshPlayer,getMode,drawSpectrum,drawWave,syncListenPlay} from './player.js?v=153';
const $=id=>document.getElementById(id);
let state={tracks:{},jobs:{},references:[],capabilities:{}}, selected=localStorage.getItem('suno-track'),view='home',step='';
let videoKind='lyric',videoDrafts={},videoSaves={},previewLines={},uploadByPlatform={},backToFiles=null;
const videoSettings=()=>videoDrafts[selected+':'+videoKind]||P.getProfile(current(),videoKind);
let drafts={},saveTimers={},assetKind='',assetTrack='',polling=null,renderedKey='',toastTimer,timingEditor;
const alignmentStarting=new Set();
const current=()=>state.tracks[selected];
// ---------- 주소에 화면·곡·단계·탭을 적는다: 새로고침해도 그대로, 뒤로가기는 앞 화면으로 ----------
const tabGroup=()=>view==='studio'?step:view;
function routeNow(){
  const q=new URLSearchParams({view});
  if(selected&&['studio','files','tuner'].includes(view))q.set('track',selected);
  if(view==='studio'){q.set('step',step);if(step==='video')q.set('kind',videoKind);}
  if(subPage[tabGroup()])q.set('tab',subPage[tabGroup()]);
  return '?'+q;
}
function readRoute(){
  const q=new URLSearchParams(location.search),track=q.get('track');
  if(track)selected=track;
  view=['home','studio','files','tuner','library','history'].includes(q.get('view'))?q.get('view'):track?'studio':'home';
  step=V.STEPS.includes(q.get('step'))?q.get('step'):'';   // 비어 있으면 그 곡의 마지막 단계
  if(['lyric','lyric_wide','i2mv','aimv'].includes(q.get('kind')))videoKind=q.get('kind');
  if(/^[a-z]+$/.test(q.get('tab')||''))subPage[tabGroup()]=q.get('tab');
}
// 화면·곡·단계가 바뀌면 방문 기록을 하나 쌓고, 탭만 바뀌면 주소만 고친다
let shownPage='';
function syncRoute(){
  const next=routeNow(),page=[view,['studio','files','tuner'].includes(view)?selected:'',view==='studio'?step:''].join('|');
  if(next!==location.search)history[shownPage&&page!==shownPage?'pushState':'replaceState'](null,'',next);
  shownPage=page;
}
window.addEventListener('popstate',async()=>{
  const before=selected;
  try{if($('dialog').open)$('dialog').close();if(current()&&view==='studio')await leaveStep();}
  catch(e){notify(e.message);history.pushState(null,'',routeNow());return;}   // 저장하지 못했으면 떠나지 않는다
  readRoute();if(!current()||current().archived)selected=before;
  if(view==='studio'&&!step&&current())step=V.lastStep(current());
  shownPage='';if(selected!==before)await chooseTrack(current());render();
});
const byNewest=(a,b)=>b.created.localeCompare(a.created);
const activeTracks=()=>Object.values(state.tracks).filter(t=>!t.archived).sort(byNewest);
const archivedTracks=()=>Object.values(state.tracks).filter(t=>t.archived).sort((a,b)=>b.archived.localeCompare(a.archived));
let storage=null,storageLoading=false;
const uploadDrafts={};
// AI 이미지: ComfyUI/모델/Claude 상태와 곡·영상 종류별 입력값
let aiStatus={loaded:false},aiStatusLoading=false;const aiForms={};
const aiForm=()=>aiForms[selected+':'+videoKind]||(aiForms[selected+':'+videoKind]=P.aiDefaults(videoKind));
async function svgToJpeg(url,width,height){
  const image=new Image();image.src=url;await image.decode();
  const canvas=document.createElement('canvas');canvas.width=width;canvas.height=height;
  const ctx=canvas.getContext('2d');ctx.fillStyle='#000';ctx.fillRect(0,0,width,height);ctx.drawImage(image,0,0,width,height);
  return await new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(new Error('이미지 변환에 실패했습니다.')),'image/jpeg',.93));
}
async function loadAiStatus(){if(aiStatusLoading)return;aiStatusLoading=true;try{aiStatus={...await api('/ai-image/status'),loaded:true};if(view==='studio'&&step==='video'){render();refreshAiDialog();}}catch{aiStatus={loaded:true};}finally{aiStatusLoading=false;}}
async function copyText(text){
  try{await navigator.clipboard.writeText(text);}
  catch{const area=document.createElement('textarea');area.value=text;document.body.append(area);area.select();document.execCommand('copy');area.remove();}
}
// ---------- 작업 순서 강제 ----------
async function advanceStage(target,skipLyrics=false){
  const id=selected,t=await api(`/tracks/${id}/stage`,{method:'POST',body:JSON.stringify({stage:target,skip_lyrics:skipLyrics})});
  state.tracks[id]={...state.tracks[id],...t};
}
async function leaveStep(){await saveSettings();if(step==='video')await saveVideo();if(step==='lyrics')await saveText();}
async function goStep(target,advance=false){
  const t=current();if(!t)return;
  const to=V.STEPS.indexOf(target),stage=V.flowStage(t);
  if(to>stage){
    if(!advance||to!==stage+1)throw new Error(`‘${V.STEP_NAMES[stage]}’ 단계를 먼저 완료해 주세요.`);
    await leaveStep();await advanceStage(to);
  }else{
    await leaveStep();
    // 화면에서는 완성본만 있으면 영상 설정이 열려 있다. 서버의 단계 번호도 묻지 않고 맞춘다
    if(target==='video'&&V.beforeVideo(current()))await advanceStage(to,!(current().srt||'').trim());
    if(advance&&target==='video'&&(current().lyrics||'').trim()&&!(current().srt||'').trim())notify('가사 타이밍이 없어 영상에 가사가 나오지 않습니다. ‘원본 가사 · 자동 배치’에서 맞출 수 있습니다.');
  }
  if(target==='tune'&&step!=='tune')await chooseTrack(current(),'source',true);
  step=target;render();
}
async function loadStorage(){if(storageLoading)return;storageLoading=true;try{storage=await api('/storage');if(view==='library')render();}catch(e){notify(e.message);}finally{storageLoading=false;}}
const settings=()=>drafts[selected]||current()?.settings||V.defaults;
// 알림은 popover라 열린 팝업보다 위에 나온다. 나중에 연 팝업에도 덮이지 않게 매번 새로 띄운다
function notify(message){const box=$('toast');box.textContent=message;box.togglePopover?.(false);box.togglePopover?.(true);box.classList.add('visible');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').classList.remove('visible'),5500);}
const api=(path,options={})=>counted(options,()=>request(path,options));
let seenTag='',appliedTag='';   // 화면에 적용한 작업 공간의 지문. 서버의 것과 같으면 304(본문 없음)만 온다
async function request(path,options){
  const headers={'X-Studio-Request':'1',...(options.body && !(options.body instanceof FormData)?{'Content-Type':'application/json'}:{}),...options.headers};
  if(path==='/workspace'&&appliedTag)headers['If-None-Match']=appliedTag;
  const response=await fetch('/api'+path,{...options,headers});
  if(path==='/workspace'){if(response.status===304)return null;seenTag=response.headers.get('etag')||'';}
  if(response.status===401&&!path.startsWith('/auth/')){location.href='/login?next=/studio';throw new Error('로그인이 필요합니다.');}
  if(!response.ok){let error;try{error=await response.json();}catch{}throw new Error(typeof error?.detail==='string'?error.detail:response.status===422?'입력 값을 확인해 주세요.':'요청을 처리하지 못했습니다. 서버 연결을 확인해 주세요.');}
  return response.json();
}
// 내용이 같으면 다시 그리지 않는다: 누르는 사이에 버튼이 새것으로 바뀌면 클릭이 사라진다
const drawn=new WeakMap();
function setHtml(el,html){if(drawn.get(el)===html)return;drawn.set(el,html);el.innerHTML=html;}
function renderSidebar(){
  const tracks=activeTracks(),find=$('trackFind').value.trim().toLowerCase(),listed=find?tracks.filter(t=>t.name.toLowerCase().includes(find)):tracks;
  $('libraryCount').textContent=tracks.length;
  // 곡 표시는 바뀔 때만 다시 그린다(작업 진행 갱신마다 커버가 깜빡이고 버튼 포커스가 풀리지 않게)
  {const c=$('trackCrumb'),t=current(),html=(view==='studio'||view==='tuner')&&t?V.trackCrumb(t):'';if(c&&c.dataset.html!==html){c.innerHTML=html;c.dataset.html=html;}}
  setHtml($('trackList'),listed.map(t=>`<button class="track-item ${selected===t.id?'selected':''}" data-track="${t.id}" title="${V.esc(t.name)}"><span class="track-disc">${V.thumb(t)?`<img src="${V.thumb(t)}" alt="" loading="lazy" decoding="async">`:'♫'}</span><span><strong>${V.esc(t.name)}</strong>${t.analysis?V.meter(t):`<small>${t.status==='error'?'분석 실패':'음원 분석 중'}</small>`}</span></button>`).join('')||(find?'<div class="sidebar-empty">찾는 곡이 없습니다.</div>':'')||'<div class="sidebar-empty">아직 등록한 음악이 없어요.<br>첫 음원을 추가해 보세요.</div>');
  document.querySelectorAll('.nav-item').forEach(b=>b.classList.toggle('active',b.dataset.view===view));
  $('pageLabel').textContent=({home:'대시보드',studio:'스튜디오',files:'파일 제작',tuner:'사운드 튜너',library:'음원 보관함',history:'작업 이력'})[view];
  const picker=$('mobileTrack');if(picker&&document.activeElement!==picker)picker.innerHTML='<option value="">음원 선택</option>'+tracks.map(t=>`<option value="${t.id}" ${t.id===selected?'selected':''}>${V.esc(t.name)}</option>`).join('');
}
function key(){const t=current();return JSON.stringify([view,step,selected,t?.stage,t?.ai_images?.length,t?.ai_reference,t?.ai_reference_class,t?.analysis?.duration,t?.master,t?.preview,t?.image,t?.video,t?.mp3,t?.srt,t?.lyrics,t?.name,t?.status,t?.reference_file,t?.cleaned,t?.album_cover,t?.shorts_image,t?.playlist_image,t?.lyric_background,t?.video_preview_shorts,t?.video_preview_playlist,t?.video_preview_lyric,t?.video_preview_lyric_wide,t?.video_preview_lyric_short,t?.video_shorts,t?.video_playlist,t?.video_lyric,t?.video_lyric_wide,t?.video_lyric_short,t?.video_i2mv,t?.i2mv,t?.i2mv_plan,t?.aimv,state.comfy?.loaded,state.comfy?.running,t?.i2mv_draft,t?.i2mv_draft_current,t?.i2mv_draft_created,t?.ai_designs,view==='studio'&&step==='video'&&t?[activeKinds(t.id),state.comfy?.state,state.comfy?.error,drawing(),state.characters]:null,t?.video_status,t?.visible,view==='home'?[Object.values(state.tracks).map(x=>[x.id,x.name,x.stage,x.master,x.mp3,x.thumbnail,x.thumbnail_current,x.video_status,x.video_shorts,x.video_playlist,x.video_lyric,x.video_i2mv,x.archived,x.settings_signature,x.master_signature,x.album_cover,x.image]),Object.values(state.jobs).map(j=>[j.id,j.status,j.progress,j.message])]:null,view==='library'?[Object.values(state.tracks).map(x=>[x.id,x.name,x.status,x.master,x.archived]),storage]:null,view==='history'?[Object.values(state.tracks).map(x=>x.outputs),Object.values(state.jobs).map(j=>[j.id,j.status])]:null,view==='files'?[t?.thumbnail_current,t?.upload_text,Object.values(state.tracks).map(x=>[x.id,x.name,x.stage,x.archived,x.mp3,x.thumbnail,x.thumbnail_current,x.video_status,x.video_shorts,x.video_playlist,x.video_lyric,x.video_i2mv,(x.outputs||[]).length])]:null]);}
// 작업 상태가 바뀌어 화면을 다시 그려도 입력 중이던 칸의 포커스와 커서를 지킨다.
function holdFocus(container){const a=document.activeElement;if(!container||!a||!container.contains(a)||!/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName))return()=>{};const attr=[...a.attributes].find(x=>x.name==='id'||x.name.startsWith('data-'));if(!attr)return()=>{};const sel=attr.name==='id'?`#${CSS.escape(attr.value)}`:attr.value?`[${attr.name}="${CSS.escape(attr.value)}"]`:`[${attr.name}]`,start=a.selectionStart,end=a.selectionEnd,top=a.scrollTop;return()=>{const el=container.querySelector(sel);if(!el||el===document.activeElement)return;el.focus({preventScroll:true});try{if(start!=null)el.setSelectionRange(start,end);}catch{}el.scrollTop=top;};}
// 개별 API가 돌려준 곡에는 작업 공간이 계산해 붙이는 값이 없다. 다음 갱신까지 이전 값을 이어 써서 '다시 만들기 권장'·설정 변경 안내가 깜빡이지 않게 한다.
function adopt(t){const old=state.tracks[t.id]||{};state.tracks[t.id]={...t,...Object.fromEntries(['settings_signature','video_status','thumbnail_current','i2mv_draft_current'].filter(k=>!(k in t)&&k in old).map(k=>[k,old[k]]))};return state.tracks[t.id];}
// 플레이리스트 입력(이름·반복·페이드·선택 곡)은 다른 작업이 끝나 화면을 다시 그려도 그대로 둔다.
let playlistForm={name:'내맘플리',loops:'1',fade:'1',by:{},get picked(){return this.by[P.combineKind.value]||[];},set picked(ids){this.by[P.combineKind.value]=ids;}};   // 고른 곡은 형식(가로·세로)별로 기억한다
// 여러 곡 합치기: 고른 순서가 곧 재생 순서(playlistForm.picked). 오른쪽 목록만 다시 그려 왼쪽 스크롤·입력은 그대로 둔다
const pickable=id=>{const t=state.tracks[id];return t&&!t.archived&&t.master&&V.isDone(t)&&P.hasProfile(t,P.combineKind.value);};
function restorePlaylist(){const f=playlistForm;f.picked=f.picked.filter(pickable);if($('playlistName'))$('playlistName').value=f.name;if($('playlistLoops'))$('playlistLoops').value=f.loops;if($('playlistFade'))$('playlistFade').value=f.fade;document.querySelectorAll('[data-playlist-track]:not(:disabled)').forEach(c=>c.checked=f.picked.includes(c.dataset.playlistTrack));setPicked(f.picked);}
function rememberPlaylist(){Object.assign(playlistForm,{name:$('playlistName')?.value??playlistForm.name,loops:$('playlistLoops')?.value??playlistForm.loops,fade:$('playlistFade')?.value??playlistForm.fade});}
function setPicked(ids){playlistForm.picked=ids.filter(pickable);document.querySelectorAll('[data-playlist-track]').forEach(c=>c.checked=playlistForm.picked.includes(c.dataset.playlistTrack));const all=$('playlistAll');if(all){const n=document.querySelectorAll('[data-playlist-track]:not(:disabled)').length;all.checked=n>0&&playlistForm.picked.length===n;all.indeterminate=playlistForm.picked.length>0&&!all.checked;}drawPicked();}
// 음원 보관함 · 자동 완성: 왼쪽에서 고른 곡을 오른쪽에 모아 개수·총 길이를 보여 준다
const batchSel=new Set(),batchBoxes=()=>[...document.querySelectorAll('[data-select-track]:not(:disabled)')],unfinished=c=>!state.tracks[c.dataset.selectTrack]?.master;
function drawBatch(){
  const box=$('batchPicked');if(!box)return;
  // '전체 선택'은 완성본이 없는 곡만 고른다. 완성한 곡은 하나씩 골라야 다시 만든다
  const fresh=batchBoxes().filter(unfinished);$('selectAll').checked=fresh.length>0&&fresh.every(c=>c.checked);$('selectAll').disabled=!batchBoxes().length;
  const ids=[...document.querySelectorAll('[data-select-track]:checked')].map(c=>c.dataset.selectTrack).filter(id=>state.tracks[id]);batchSel.clear();ids.forEach(id=>batchSel.add(id));
  const total=ids.reduce((a,id)=>a+(state.tracks[id].analysis?.duration||0),0);
  box.innerHTML=`<div class="picked-head"><strong>자동 완성할 곡 ${ids.length}</strong>${ids.length?`<span class="hint">총 ${PM.longTime(total)}</span>`:''}</div>`+(ids.length?`<ol>${ids.map((id,i)=>`<li><b>${i+1}</b><span class="picked-name">${V.esc(state.tracks[id].name)}<small>${V.time(state.tracks[id].analysis?.duration)}${state.tracks[id].master?' · 이미 완성(다시 마스터링)':''}</small></span><span class="picked-move"><button data-batch-remove="${id}" aria-label="${V.esc(state.tracks[id].name)} 빼기">×</button></span></li>`).join('')}</ol>`:'<p class="picked-empty">선택 없음</p>');
  const b=document.querySelector('[data-action="batch"]');if(b)b.disabled=!ids.length;
}
function drawPicked(){
  const box=$('playlistPicked');if(!box)return;rememberPlaylist();
  const ids=playlistForm.picked,dur=ids.map(id=>state.tracks[id].analysis?.duration||0),starts=PM.playlistStarts(dur,playlistForm.fade);
  box.innerHTML=`<div class="picked-head"><strong>선택한 곡 ${ids.length}</strong>${ids.length?'<button class="text-link quiet-link" data-pick-clear>모두 빼기</button>':''}</div>`+(ids.length?`<ol>${ids.map((id,i)=>`<li><b>${i+1}</b><span class="picked-name">${V.esc(state.tracks[id].name)}<small>${PM.longTime(starts[i])}부터 · ${V.time(dur[i])}</small></span><span class="picked-move"><button data-pick-move="${i}" data-direction="-1" ${i?'':'disabled'} aria-label="${V.esc(state.tracks[id].name)} 위로">↑</button><button data-pick-move="${i}" data-direction="1" ${i<ids.length-1?'':'disabled'} aria-label="${V.esc(state.tracks[id].name)} 아래로">↓</button><button data-pick-remove="${id}" aria-label="${V.esc(state.tracks[id].name)} 빼기">×</button></span></li>`).join('')}</ol>`:'<p class="picked-empty">선택 없음</p>');
  playlistCheck();
}
// 밖에서 마스터링한 파일 넣기: 완성본이 없는 곡은 서버가 받을 수 있을 때만 버튼을 보인다
const ownMaster=t=>!!(t.master||state.capabilities?.external_master);
function render(){
  if(view==='tuner'&&!state.capabilities?.tuner)view='studio';   // 서버가 아직 새 기능을 모르면 스튜디오로
  const restoreFocus=holdFocus($('main')),tuning=view==='tuner'&&!!current()?.analysis;holdScroll();
  document.body.classList.toggle('no-tuner',!state.capabilities?.tuner);document.body.classList.toggle('tuning',tuning);if(!tuning)tuner.leave();
  timingEditor?.destroy();timingEditor=null;
  renderSidebar();const t=current(),tracks=activeTracks();
  if(tuning){$('audio').pause();tuner.show($('main'),t);}
  else if(view==='home')$('main').innerHTML=V.dashboardView(tracks,Object.values(state.jobs));
  else if(view==='library'){$('main').innerHTML=V.libraryView(tracks,archivedTracks(),storage,localStorage.getItem('list-mode')||'detail');batchBoxes().forEach(c=>c.checked=batchSel.has(c.dataset.selectTrack));drawBatch();if(!storage)loadStorage();}
  else if(view==='history')$('main').innerHTML=V.historyView(Object.values(state.tracks).sort(byNewest),Object.values(state.jobs));
  else if(view==='files'){$('main').innerHTML=P.filesView(tracks,t,t?uploadDrafts[selected]:null);restorePlaylist();playlistCheck();}
  else if(!t)$('main').innerHTML=V.empty();
  else if(!t.analysis)$('main').innerHTML=V.shell(t,step)+`<section class="empty-state"><div class="empty-icon">${t.status==='error'?'!':'≋'}</div><h2>${t.status==='error'?'음원 분석을 완료하지 못했습니다':t.premastered?'가사 화면을 준비하고 있어요':'음악을 자세히 듣고 있어요'}</h2><p>${t.status==='error'?'아래 작업 메시지를 확인하고 다시 시도해 주세요.':t.premastered?'끝나면 저절로 열립니다.':'파형, 음량, 주파수 밸런스를 분석합니다. 잠시만 기다려 주세요.'}</p>${t.status==='error'?'<button class="btn" data-action="analyze">분석 다시 시도</button>':''}</section>`;
  else{
    // 열리지 않은 단계에 머물러 있으면 열린 마지막 단계로 돌려보낸다.
    if(!V.STEPS.includes(step)||V.STEPS.indexOf(step)>V.flowStage(t)||(step==='video'&&V.beforeVideo(t)))step=V.lastStep(t);
    // 마스터링은 튜닝 칸의 탭: 단계 'master'로 오면 튜닝 화면의 마스터링 탭을 연다
    if(step==='master'){step='tune';subPage.tune='master';}
    const body=step==='tune'?V.tuneView(t,settings(),getMode(),P.cleanupView(t,settings()),V.flowStage(t)>=1?V.masterParts(t,settings(),getMode(),state.references,ownMaster(t)):null,ownMaster(t)):step==='lyrics'?P.lyricsView(t,state.capabilities):videoKind==='aimv'?M.view(t,{activeKinds:activeKinds(t.id),comfy:state.comfy}):(P.syncSlots(state),P.undoLoad.on=!!videoBefore[selected+':'+videoKind],P.videoView(t,videoKind,videoSettings(),previewLines[selected+':'+videoKind]||0,{status:aiStatus,form:aiForm()}));
    // 파일 제작에서 '필요한 설정으로 이동'해 왔으면 돌아가는 길을 항상 보이게
    const back=backToFiles===t.id?'<button class="back-chip" data-view="files" data-pane-open="files:track" data-back-files>← 파일 제작으로</button>':'';
    const staleNote=step==='master'?'튜닝 설정이 바뀌었습니다. 아래에서 다시 마스터링하면 완성본에 반영됩니다.':'튜닝 설정이 바뀌었습니다. 마스터링에서 다시 만들면 반영됩니다.';
    $('main').innerHTML=V.shell(t,step,back+(V.stale(t)?`<button class="stale-chip" ${step==='master'?'':'data-step="master"'} title="${staleNote}">↻ 튜닝 바뀜</button>`:''))+body;
  }
  if($('timingEditor'))timingEditor=mountTiming(t,{persist:saveTiming,notify,saveClip});
  if(view==='studio'&&step==='video'&&!aiStatus.loaded)loadAiStatus();
  refreshAiDialog();
  // 화면의 첫 이동 줄(단계·탭·동작)은 위쪽 막대 한 줄에 올린다. 같으면 다시 그리지 않는다(포커스 유지)
  {const bar=document.querySelector('#main > .page-bar:not(.sub)'),slot=$('topNav'),html=bar?.outerHTML||'';bar?.remove();if(slot.dataset.html!==html){slot.innerHTML=html;slot.dataset.html=html;}}
  applyPanes();document.querySelector('#topNav .step.active, #topNav [data-sub].active')?.scrollIntoView({block:'nearest',inline:'nearest'});renderedKey=key();drawCharts();drawVideoPreview();renderJobs();syncListenPlay();if(t&&view==='studio'&&step==='video'&&videoKind==='i2mv')I.mount(t,videoSettings(),{notify,onChange:drawVideoPreview,...i2mvHooks(t),onSelect:index=>{if(current()?.id===t.id&&videoKind==='i2mv'){previewLines[t.id+':i2mv']=index;const select=$('previewLyric');if(select)select.value=index;}}}).then(()=>{drawVideoPreview();restoreScroll();});
  if(t&&view==='studio'&&step==='video'&&videoKind==='aimv'){M.after(t);restoreScroll();}
  scrollCtx=[view,step,videoKind,selected].join('|');restoreScroll();restoreFocus();syncRoute();
}
// i2MV AI 컷 계획: 작업 시작·곡 갱신·자동 생성 중지를 편집기에 넘긴다.
const drawing=()=>Object.values(state.jobs).some(j=>['running','queued'].includes(j.status)&&['ai_image','i2mv_cut','i2mv_auto'].includes(j.kind));
// 쇼츠·플레이리스트·리릭 AI 이미지: 장면 설명·프롬프트 저장(입력 중인 글은 designDrafts에 두었다가 칸을 벗어나면 저장)
const designTarget=()=>P.aiTargetOf(videoKind,aiForm().target);
async function saveDesign(target,field){const id=selected,k=`${id}:${target}:${field==='scene_ko'?'scene':'spec'}`;if(!(k in designDrafts))return;const value=designDrafts[k];adopt(await api(`/tracks/${id}/ai-design/${target}`,{method:'PATCH',body:JSON.stringify({[field]:value})}));if(designDrafts[k]===value)delete designDrafts[k];refreshAiDialog();}
async function flushDesign(target){await saveDesign(target,'scene_ko');await saveDesign(target,'spec');}

M.setHooks({api,adopt:x=>adopt(x),render:()=>render(),notify:m=>notify(m),current:()=>current(),jobs:()=>state.jobs,onJob:j=>{state.jobs[j.id]=j;renderJobs();render();}});
const activeKinds=id=>Object.values(state.jobs).filter(j=>j.track_id===id&&['running','queued'].includes(j.status)).map(j=>j.kind);
function i2mvHooks(t){return {activeKinds:activeKinds(t.id),styles:aiStatus.styles,ai:aiStatus,comfy:state.comfy,drawing:drawing(),saveAll:saveVideo,characters:state.characters||{},reload:()=>refresh(),
  onJob:j=>{state.jobs[j.id]=j;renderJobs();render();},
  onTrack:x=>{const next={...state.tracks[x.id],...x};for(const k of ['i2mv_plan','i2mv_draft','i2mv_draft_signature','i2mv_draft_created'])if(!(k in x))delete next[k];state.tracks[x.id]=next;render();},
  stopAuto:async()=>{const j=Object.values(state.jobs).find(j=>j.track_id===t.id&&j.kind==='i2mv_auto'&&['running','queued'].includes(j.status));if(!j)return false;await api(`/jobs/${j.id}/cancel`,{method:'POST'});return true;}};}
function drawVideoPreview(){
  if(view!=='studio'||step!=='video'||!current()||videoKind==='aimv')return;
  drawImagePreview(current(),videoKind,videoSettings(),previewLines[selected+':'+videoKind]||0,videoKind==='i2mv'?I.preview(current(),previewLines[selected+':'+videoKind]||0):null).catch(()=>{if($('imagePreviewStatus'))$('imagePreviewStatus').textContent='이미지를 표시하지 못했습니다. 등록한 파일을 확인해 주세요.';});
}
// 앱 화면 겹쳐 보기를 켜고 끄면 미리보기를 다시 그린다(체크박스는 screen-overlay.js가 처리)
window.addEventListener('screen-overlay',()=>drawVideoPreview());
function drawCharts(){if(current()){drawSpectrum(current(),settings());drawWave();}}
const STEP_JOB={tuner:'사운드 튜너',master:'마스터링',preview:'튜닝본 만들기',cleanup:'노이즈 정리',analyze:'음원 분석',bitwize:'bitwize 완성',bitwize_analyze:'bitwize 분석'};
function renderJobs(){
  const all=Object.values(state.jobs),active=j=>['running','queued'].includes(j.status);
  // 실패 기록은 선택한 곡의 것만, 같은 종류의 작업이 이후 성공하면 숨긴다. '닫기'로 지울 수 있다.
  const superseded=j=>all.some(x=>x.track_id===j.track_id&&x.kind===j.kind&&x.status==='done'&&x.created>j.created);
  const failures=all.filter(j=>j.track_id===selected&&['failed','interrupted'].includes(j.status)&&!superseded(j)).slice(-3);
  const short=m=>{const text=String(m||'');if(!text.includes('Traceback'))return text;const line=text.trim().split('\n').reverse().find(l=>/(Error|Exception)\s*:/.test(l));return line?line.replace(/^.*?(Error|Exception)\s*:\s*/,''):'처리 중 오류가 발생했습니다.';};
  const dock=document.querySelector('[data-step-job]'),mine=j=>dock&&j.track_id===selected&&['preview','master','tuner','cleanup','analyze','bitwize','bitwize_analyze'].includes(j.kind);
  // 진행 중인 작업은 위 막대에 한 줄로, 아래 목록은 실패 기록만(튜닝·마스터링 화면의 이 곡 작업은 오른쪽 패널에)
  const running=all.filter(j=>active(j)&&!mine(j)),top=running.find(j=>j.status==='running')||running[0];
  const jobs=[...running.filter(j=>j!==top),...failures.filter(j=>!mine(j))].slice(-6);
  setHtml($('topJob'),top?`<b>${V.esc(V.JOB_NAMES[top.kind]||top.kind)} ${top.status==='queued'?'대기 중':`${Math.round(top.progress*100)}%`}</b><small>${V.esc(state.tracks[top.track_id]?.name||'')}${top.message?` · ${V.esc(short(top.message))}`:''}</small>${running.length>1?`<small>외 ${running.length-1}개</small>`:''}<button class="text-link" data-cancel="${top.id}">취소</button>`:'');
  setHtml($('jobsPanel'),jobs.map(j=>`<div class="job ${j.status==='failed'?'failed':''}">${j.status==='running'?'<span class="busy-dot"></span>':''}<div class="info"><strong>${V.esc(j.name)}</strong><small>${V.esc(short(j.message))}</small>${active(j)?`<progress max="1" value="${j.progress}"></progress>`:''}</div><span class="job-percent">${active(j)?Math.round(j.progress*100)+'%':''}</span>${active(j)?`<button class="text-link" data-cancel="${j.id}">취소</button>`:`<button class="text-link quiet-link" data-dismiss-job="${j.id}" aria-label="이 오류 기록 닫기">닫기</button>`}</div>`).join(''));
  if(dock){const j=[...all.filter(x=>mine(x)&&active(x))].at(-1)||failures.filter(mine).at(-1);
    dock.className='step-job'+(j?` ${active(j)?'on':'failed'}`:'');
    dock.innerHTML=j?(active(j)?`<b>${STEP_JOB[j.kind]||'처리'} ${j.status==='queued'?'대기 중':`중 · ${Math.round(j.progress*100)}%`}</b><small>${V.esc(short(j.message))}</small><button class="text-link" data-cancel="${j.id}">취소</button>`:`<b>${STEP_JOB[j.kind]||'처리'} 실패</b><small>${V.esc(short(j.message))}</small><button class="text-link quiet-link" data-dismiss-job="${j.id}">닫기</button>`):'';}
  const busy=Object.values(state.jobs).some(j=>j.track_id===selected&&['running','queued'].includes(j.status));
  for(const sel of [...['preview','master','tuner-render','tuner-follow','mp3','analyze','align','video','cleanup','playlist-start','ai-generate','design-prompt','design-revise'].map(n=>`[data-action="${n}"]`),'[data-make]'])document.querySelectorAll(sel).forEach(b=>{if(busy){b.dataset.busyDisabled='1';b.disabled=true;}else if(b.dataset.busyDisabled){delete b.dataset.busyDisabled;b.disabled=!!b.dataset.problem;}});
  if(timingEditor&&timingEditor.id===selected) {
    const aligning=alignmentStarting.has(selected)||Object.values(state.jobs).some(j=>j.track_id===selected&&j.kind==='align'&&['running','queued'].includes(j.status));
    timingEditor.sync(current(),aligning);
    const back=document.querySelector('[data-action="srt-restore"]');if(back)back.hidden=!current().srt_previous;
  }
  refreshBitwizeDialog();
}
// 조회는 한 번에 하나. 조회 중에 부르면 그 조회가 끝나기를 기다린다
async function refresh(initial=false){
  if(polling&&!initial)return polling;
  while(polling)await polling;
  polling=poll(initial).finally(()=>{polling=null;});
  return polling;
}
async function poll(initial){
  try{
    let next,before;if(initial)appliedTag='';
    // 조회하는 사이에 저장이 있었으면 방금 한 일이 옛 상태로 덮이지 않게 다시 받는다
    for(let i=0;i<4;i++){before=writes.n;next=await api('/workspace');if(writes.n===before)break;}
    if(writes.n!==before&&!initial)return;
    if(!next){$('serverStatus').innerHTML='<i class="dot"></i> 서버 연결됨';return;}
    appliedTag=seenTag;
    const finished=Object.values(next.jobs).filter(j=>j.status==='done'&&state.jobs[j.id]&&state.jobs[j.id].status!=='done');
    const failed=Object.values(next.jobs).filter(j=>j.status==='failed'&&state.jobs[j.id]&&state.jobs[j.id].status!=='failed');
    const waiting=current()&&!current().master?selected:'';   // 완성 음원으로 올려 분석을 기다리던 곡
    state=next;P.syncSlots(state);
    if(!state.tracks[selected]||state.tracks[selected].archived)selected=activeTracks()[0]?.id;
    // 완성본이 방금 들어온 곡: 분석만 저장된 순간에 조회돼 튜닝으로 내려가 있었더라도 가사·자막으로
    const adopted=waiting===selected&&current()?.premastered&&current().master;
    if(adopted&&step==='tune')step='lyrics';
    if(initial&&current()){if(!step)step=V.lastStep(current());await chooseTrack(current(),step==='tune'&&view==='studio'?'source':'master');}
    $('serverStatus').innerHTML='<i class="dot"></i> 서버 연결됨';
    if(view==='studio'&&step==='lyrics'&&timingEditor?.id===selected&&current()){
      renderSidebar();renderJobs();
    }else if(initial||renderedKey!==key()){
      // Keep text being edited during unrelated job updates.
      const lyrics=$('lyrics')?.value,srt=$('srt')?.value,oldId=selected;
      const alignmentDone=finished.some(j=>j.track_id===selected&&j.kind==='align');
      render();
      if(oldId===selected&&!alignmentDone){if($('lyrics')&&lyrics!==undefined)$('lyrics').value=lyrics;if($('srt')&&srt!==undefined)$('srt').value=srt;}
    }else{renderSidebar();renderJobs();}
    if(adopted)await chooseTrack(current(),'master',true);
    if(current())refreshPlayer(current());
    for(const j of finished){
      if(j.track_id===selected&&!timingEditor){
        if(j.kind==='master'){step='master';await chooseTrack(current(),'master',true);render();notify('마스터링 완료 · 완성본을 들어 보고 ‘다음 · 가사·자막’으로 진행하세요.');continue;}
        if(j.kind==='tuner'){await chooseTrack(current(),'master',true);render();{const left=current().master_report?.issues||[];notify('사운드 튜너로 완성본을 만들었습니다.'+(left.length?` 남은 진단: ${left.join(', ')}`:''));}continue;}
        if(j.kind==='preview'){await chooseTrack(current(),'preview',true);render();}
        if(j.kind==='cleanup'){await chooseTrack(current(),'cleaned',true);render();}
      }
      if(j.kind==='ai_image')aiStatus.loaded=false;  // ComfyUI 실행 상태 다시 확인
      const label={tuner:'사운드 튜너 완성본',analyze:'음원 분석',master:'마스터링',ai_image:'AI 이미지 후보',ai_prompt:'AI 프롬프트 쓰기',i2mv_plan:'i2MV 장면 전환 추천',i2mv_cut:'i2MV 컷 그리기',i2mv_auto:'i2MV 자동 생성',i2mv_draft:'i2MV 돌려보기 인코딩',aimv_prompt:'AI 영상 프롬프트',aimv_gen:'AI 영상 생성',aimv_sr:'AI 영상 SR · 4K',aimv_prepare:'AI 영상 생성 준비',bitwize:'bitwize 완성',bitwize_analyze:'bitwize 분석'}[j.kind]||'작업';
      notify(`${j.name} · ${label} 완료${j.kind==='i2mv_draft'?' — i2MV 진행 막대의 ‘돌려보기’로 재생하세요.':''}`);
    }
    if(failed.length)notify(failed.at(-1).message);
  }catch(error){$('serverStatus').textContent='서버 연결 확인 필요';if(initial){$('main').innerHTML='<section class="empty-state"><h2>서버에 연결할 수 없습니다</h2><p>ServerTray에서 hoon&#39;s music studio이 실행 중인지 확인해 주세요.</p><button class="btn" data-action="refresh">다시 연결</button></section>';notify(error.message);}}
}
async function saveSettings(id=selected){
  clearTimeout(saveTimers[id]);if(!drafts[id])return;
  const values={...drafts[id]};
  const updated=await api(`/tracks/${id}`,{method:'PATCH',body:JSON.stringify({settings:values})});
  state.tracks[id]={...state.tracks[id],...updated};
  if(JSON.stringify(drafts[id])===JSON.stringify(values))delete drafts[id];
}
function setSetting(key,value){const id=selected;drafts[id]={...settings(),[key]:value};clearTimeout(saveTimers[id]);saveTimers[id]=setTimeout(()=>saveSettings(id).catch(e=>notify(e.message)),600);}
async function job(kind,extra={},id=selected){
  await saveSettings(id);
  const result=await api(`/tracks/${id}/jobs`,{method:'POST',body:JSON.stringify({kind,...extra})});state.jobs[result.id]=result;renderJobs();notify('작업을 시작했습니다. 다른 화면에서도 진행됩니다.');
}
const tuner=createTuner({ask,openDialog,startJob:job,openTrack:id=>selectTrack(id),library:()=>({references:state.references,tracks:activeTracks().filter(t=>t.master),tools:!!state.capabilities?.tuner_tools})});
async function selectTrack(id,fromDashboard=false){
  if(state.tracks[id]?.archived)throw new Error('보관된 곡입니다. 음원 보관함에서 복원한 뒤 열어 주세요.');
  if(id===selected&&view==='studio')return;
  if(view==='tuner'){selected=id;localStorage.setItem('suno-track',id);step=V.lastStep(current());await chooseTrack(current());render();return;}
  if(current()&&view==='studio'){if(step==='video')await saveVideo();if(step==='lyrics')await saveText();}
  // 다 만든 곡은 대시보드에서 누르면 바로 그 곡의 파일 화면, 파일 제작 화면 안에서 고르면 그 곡 파일로
  const done=V.isDone(state.tracks[id]),stay=view==='files'&&done,toFiles=fromDashboard&&done;
  selected=id;localStorage.setItem('suno-track',id);
  if(stay||toFiles){view='files';subPage.files='track';}else{view='studio';step=V.lastStep(current());}
  await chooseTrack(current());render();
}
// 막 등록한 곡: 완성 음원은 튜닝할 일이 없으므로 가사·자막에서 분석을 기다린다
// 등록 응답은 분석 전 기록일 수 있으므로 다음 조회는 304 없이 전부 다시 받는다
function openNew(mastered){appliedTag='';localStorage.setItem('suno-track',selected);view='studio';step=mastered?'lyrics':'tune';}
async function uploadFiles(files,mastered=false){
  if(timingEditor)await saveText();
  let added=0,errors=[];
  for(const file of files){try{notify(`${file.name} · 업로드 중`);const form=new FormData();form.append('file',file);if(mastered)form.append('mastered','1');const t=await api('/tracks',{method:'POST',body:form});state.tracks[t.id]=t;selected=t.id;added++;}catch(e){errors.push(file.name+': '+e.message);}}
  if(added){openNew(mastered);await chooseTrack(current());render();}
  notify(errors.length?errors.join(' / '):`${added}개 음원을 등록했습니다.`);await refresh();
}
function openDialog(html){BWP.stop();aiDialogOpen=false;bitwizeTrackId=null;bitwizeHtml='';$('dialog').classList.remove('wide');$('dialogContent').innerHTML=html;aiDialogHtml='';if(!$('dialog').open)$('dialog').showModal();}
// 확인 창: 답을 누를 때까지 기다린다(그냥 닫으면 취소)
function ask(title,lines,yes){return new Promise(done=>{
  openDialog(`<h2>${V.esc(title)}</h2>${lines.map(x=>`<p class="hint spaced">${V.esc(x)}</p>`).join('')}<div class="dialog-actions"><button class="btn ghost" data-action="close-dialog">취소</button><button class="btn primary" data-ask-yes>${V.esc(yes)}</button></div>`);
  let ok=false;$('dialogContent').querySelector('[data-ask-yes]').onclick=()=>{ok=true;$('dialog').close();};
  $('dialog').addEventListener('close',()=>done(ok),{once:true});
});}
// AI 이미지 만들기는 팝업에서: 오른쪽 미리보기는 고정된 채 그대로 보인다.
let aiDialogOpen=false;
const designDrafts={};
const aiCardHtml=()=>P.aiCard(current(),videoKind,{status:aiStatus,comfy:state.comfy,drawing:drawing(),form:aiForm(),slots:I.model(current()?.id)?.data.slots||[],drafts:designDrafts,characters:state.characters||{},writing:activeKinds(selected).includes('ai_prompt')});
function openAiDialog(){openDialog(aiCardHtml());$('dialog').classList.add('wide');aiDialogOpen=true;if(!aiStatus.loaded)loadAiStatus();}
let aiDialogHtml='';
function refreshAiDialog(){if(!aiDialogOpen||!$('dialog').open||!current()||view!=='studio'||step!=='video')return;const box=$('dialogContent'),top=box.parentElement.scrollTop,html=aiCardHtml();if(aiDialogHtml===html)return;const restore=holdFocus(box);box.innerHTML=html;aiDialogHtml=html;box.parentElement.scrollTop=top;restore();}
$('dialog').addEventListener('close',()=>{BWP.stop();aiDialogOpen=false;bitwizeTrackId=null;bitwizeHtml='';$('dialog').classList.remove('wide');});
// ---------- bitwize로 한 번에 완성: 팝업은 연 곡(bitwizeTrackId)만 그리고, 그 곡에만 요청을 보낸다 ----------
let bitwizeTrackId=null,bitwizeHtml='',bitwizeGenres=null,bitwizeTargets=null,bitwizeMissing=null,bitwizeGenresLoading=false,bitwizePickTimer=null,bitwizePickSeq=0;
const bitwizeForms={};   // 곡별 입력 중인 문구·고른 장르·목표 음량·추천 결과(다시 그려도, 닫았다 열어도 유지)
const BITWIZE_KINDS=['bitwize','bitwize_analyze'];
function bitwizeJob(id){
  const mine=Object.values(state.jobs).filter(j=>j.track_id===id&&BITWIZE_KINDS.includes(j.kind)).sort((a,b)=>(a.created||'').localeCompare(b.created||''));
  const live=mine.filter(j=>['running','queued'].includes(j.status)).at(-1);if(live)return live;
  const last=mine.at(-1);return last&&['failed','interrupted'].includes(last.status)?last:null;
}
const bitwizeRunning=id=>['running','queued'].includes(bitwizeJob(id)?.status);
// 팝업 플레이어 잠금: bitwize 작업이나 마스터링(master) 작업이 대기·진행 중이면 후보 파일을 열지 않는다
const bitwizePlayerLocked=id=>bitwizeRunning(id)||Object.values(state.jobs).some(j=>j.track_id===id&&j.kind==='master'&&['running','queued'].includes(j.status));
function bitwizeHtmlFor(id){
  const t=state.tracks[id];if(!t)return '';const f=bitwizeForms[id]||{};
  const busy=Object.values(state.jobs).some(j=>j.track_id===id&&!BITWIZE_KINDS.includes(j.kind)&&['running','queued'].includes(j.status));
  return bitwizeDialog(t,{genres:bitwizeGenres,missing:bitwizeMissing,picked:f.picked||null,job:bitwizeJob(id),busy,style:f.style,genre:f.genre,error:f.error,targets:bitwizeTargets,target:f.target,band:bitwizeBand(id),playerLocked:bitwizePlayerLocked(id)});
}
// 대역 막대에 보여 줄 것: 같은 후보에서 고른 구간 번호, 아니면 곡 전체
function bitwizeBand(id){const f=bitwizeForms[id]||{},c=state.tracks[id]?.bitwize_candidate;return c&&f.bandKey===(c.job_id||c.file)?f.band??'whole':'whole';}
// 팝업 플레이어를 블록에 붙인다. 블록이 바뀌었으면(후보가 바뀜) 이전 소리를 멈추고 다시 붙인다. 작업 중이면 잠근다.
function syncBitwizePlayer(){
  const el=$('dialogContent').querySelector('.bitwize-dialog>[data-bw="player"]'),t=state.tracks[bitwizeTrackId];
  if(!el||!el.dataset.playerKey||!t){if(BWP.attachedTo())BWP.attach(null);return;}
  if(BWP.attachedTo()!==el)BWP.attach(el,{duration:t.analysis?.duration,waveform:t.analysis?.waveform||[],passages:passagesOf(t.bitwize_candidate?.listen).map(p=>Number(p.start)),onPlay:()=>$('audio').pause(),locked:bitwizePlayerLocked(bitwizeTrackId),volume:()=>$('volume')?.value});
  BWP.lock(bitwizePlayerLocked(bitwizeTrackId));
}
function refreshBitwizeDialog(){
  if(!bitwizeTrackId||!$('dialog').open)return;
  if(!state.tracks[bitwizeTrackId]||state.tracks[bitwizeTrackId].archived){$('dialog').close();return;}
  const html=bitwizeHtmlFor(bitwizeTrackId);if(html===bitwizeHtml){syncBitwizePlayer();return;}
  const box=$('dialogContent'),root=box.querySelector('.bitwize-dialog'),restore=holdFocus(box);
  const next=document.createElement('template');next.innerHTML=html;const fresh=next.content.querySelector('.bitwize-dialog');
  if(!root||!fresh||root.dataset.bitwizeTrack!==fresh.dataset.bitwizeTrack){BWP.stop();box.innerHTML=html;}
  // 바뀐 칸만 바꾼다. 문구 칸은 처음 그린 그대로 둔다(입력 중인 글·커서·한글 조합 유지). 목표 음량 칸은 입력 중이면 두고, 칸을 떠날 때 다시 그린다.
  else for(const el of [...fresh.children]){const old=root.querySelector(`:scope>[data-bw="${el.dataset.bw}"]`);if(!old){root.append(el);continue;}if(el.dataset.bw==='target'&&old.contains(document.activeElement))continue;if(el.dataset.bw==='player'){if(old.dataset.playerKey!==el.dataset.playerKey){BWP.stop();old.replaceWith(el);}continue;}if(el.dataset.bw!=='style'&&old.outerHTML!==el.outerHTML)old.replaceWith(el);}
  bitwizeHtml=html;restore();syncBitwizePlayer();
}
async function loadBitwizeGenres(){
  if(bitwizeGenres||bitwizeGenresLoading)return;bitwizeGenresLoading=true;
  try{const r=await api('/bitwize/genres');bitwizeGenres=r.genres||[];bitwizeTargets=r.targets||{};bitwizeMissing=r.missing||null;}
  catch(e){bitwizeMissing=`장르 목록을 불러오지 못했습니다. 팝업을 다시 열어 주세요. (${e.message})`;}   // 목록은 비워 둔 채 실행을 막고, 다음에 열 때 다시 받는다
  finally{bitwizeGenresLoading=false;refreshBitwizeDialog();}
}
// 문구에서 장르 추천. 늦게 온 이전 응답과 다른 곡의 응답은 버린다. useIt=false면 이미 고른 장르(후보 장르)를 지킨다.
async function pickBitwizeGenre(id,useIt=true){
  const seq=++bitwizePickSeq,f=bitwizeForms[id]||(bitwizeForms[id]={});
  try{const r=await api('/bitwize/pick-genre',{method:'POST',body:JSON.stringify({style:f.style??''})});
    if(seq!==bitwizePickSeq||bitwizeTrackId!==id)return;
    f.picked=r;if(useIt||!f.genre)f.genre=r.genre;refreshBitwizeDialog();}
  catch(e){if(seq!==bitwizePickSeq||bitwizeTrackId!==id)return;f.error=e.message;refreshBitwizeDialog();}
}
// 문구 입력이 멈추고 0.4초 뒤에 추천을 받는다
function schedulePick(id){clearTimeout(bitwizePickTimer);bitwizePickTimer=setTimeout(()=>pickBitwizeGenre(id),400);}
function openBitwize(id){
  const t=state.tracks[id];if(!t)return;
  const c=t.bitwize_candidate,f=bitwizeForms[id]||(bitwizeForms[id]={});
  if(f.style===undefined)f.style=t.style_prompt??c?.style_prompt??t.bitwize_settings?.style_prompt??'';
  if(!f.genre)f.genre=c?.genre||t.bitwize_settings?.genre||null;   // 후보 장르, 없으면 완성본에 쓴 장르, 둘 다 없으면 문구 추천을 쓴다
  f.error=null;
  const html=bitwizeHtmlFor(id);openDialog(html);bitwizeTrackId=id;bitwizeHtml=html;syncBitwizePlayer();
  loadBitwizeGenres();if(!f.picked)pickBitwizeGenre(id,false);
}
// bitwize 요청 오류는 팝업 안에 보여 준다(토스트는 팝업 배경 아래에 깔린다). 확인 창이 팝업을 대신했으면 팝업을 다시 연다.
const bitwizeTry=fn=>async b=>{const id=b.dataset.id,f=bitwizeForms[id]||(bitwizeForms[id]={});f.error=null;
  try{await fn(b);}catch(e){if(!state.tracks[id])return notify(e.message);if(bitwizeTrackId!==id){openBitwize(id);}f.error=e.message;refreshBitwizeDialog();}};
// bitwize 작업 요청: 장르(없으면 서버가 문구에서 고른다)·문구·목표 음량(빈 칸이거나 장르 기본과 같으면 생략 = 서버가 장르 기본을 쓴다)
function bitwizeBody(id){const t=state.tracks[id],f=bitwizeForms[id]||{};
  const ts=t?targetState(t,chosenGenre(t,{genre:f.genre,picked:f.picked}),{targets:bitwizeTargets,target:f.target}):null;
  return {genre:f.genre||undefined,style_prompt:f.style??'',target:ts&&!ts.isDefault?ts.send:undefined};}
// 팝업 소리도 스튜디오 음량 슬라이더를 따른다
$('volume')?.addEventListener('input',()=>BWP.applyVolume());
document.addEventListener('focusout',e=>{if(bitwizeTrackId&&e.target.hasAttribute?.('data-bitwize-target')){bitwizeHtml='';setTimeout(refreshBitwizeDialog);}});
// 하이라이트 구간(가사·자막에서 태그): 세로형 설정 그대로, 구간만 저장
async function saveClip(id,values){const t=state.tracks[id],value={...t?.video_profiles?.lyric_short,...values};await api(`/tracks/${id}/video-profiles/lyric_short`,{method:'PUT',body:JSON.stringify(value)});if(t)t.video_profiles={...t.video_profiles,lyric_short:value};}
async function saveTiming(id,values){
  const updated=await api(`/tracks/${id}`,{method:'PATCH',body:JSON.stringify(values)});
  if(state.tracks[id]) {
    for(const field of ['srt','lyrics','i2mv','video'])state.tracks[id][field]=updated[field];
  }
}
async function saveText(){
  if(timingEditor){await timingEditor.flush();return;}
  if(!$('lyrics'))return;
  const values={lyrics:$('lyrics').value,srt:$('srt')?.value||''};
  await saveTiming(selected,values);notify('가사와 자막을 저장했습니다.');
}
async function saveVideo(){if(videoKind==='aimv'||videoKind==='lyric_short')return;const id=selected,kind=videoKind,k=id+':'+kind;if(!document.hidden){delete videoBefore[k];document.querySelector('[data-action="video-undo-load"]')?.remove();}const value={...videoSettings()};if(kind==='i2mv')await I.save(id);const task=(videoSaves[k]||Promise.resolve()).catch(()=>{}).then(async()=>{await api(`/tracks/${id}/video-profiles/${kind}`,{method:'PUT',body:JSON.stringify(value)});state.tracks[id].video_profiles={...state.tracks[id].video_profiles,[kind]:value};if(JSON.stringify(videoDrafts[k])===JSON.stringify(value))delete videoDrafts[k];});videoSaves[k]=task;await task;}
const KEEP=['title','subtitle','clip_start','clip_duration','clip_fade_in','clip_fade_out'];
const videoBefore={};   // '설정 불러오기' 직전의 값(원래대로)
function fillVideo(value,message){const k=selected+':'+videoKind;videoBefore[k]=videoSettings();videoDrafts[k]=value;$('dialog').close();render();notify(`${message} 화면을 떠나면 이 곡에 저장됩니다. 되돌리려면 ‘원래대로’를 누르세요.`);}
function loadVideo(values,label){const p=videoSettings();fillVideo(P.adaptProfile({...p,...values,...Object.fromEntries(KEEP.map(k=>[k,p[k]]))},videoKind),`${label}을 채웠습니다.`);}
async function renderVideo(kind){
  // 필요한 정보가 없으면 실패할 작업을 만들지 않고, 그 정보를 넣는 화면(영상 설정의 해당 탭 / 가사·자막)으로 보낸다.
  const missing=P.videoMissing(current(),kind);
  if(missing){
    if(view==='studio'&&step==='video')await saveVideo();
    const from=view==='files'?selected:null;view='studio';videoKind=kind==='lyric_short'?'lyric':kind;step=missing.step;backToFiles=from;subPage.video='screen';render();scrollTopAll();
    const last=missing.text.replace(/[^가-힣A-Za-z0-9]+$/,'').at(-1)||'',code=last.charCodeAt(0)-0xAC00;
    const subject=code>=0&&code<11172?(code%28?'이':'가'):'이(가)';  // 받침 여부로 조사 선택
    notify(`${P.kindNames[kind]} 제작에는 ${missing.text}${subject} 필요합니다. ${missing.step==='lyrics'?'가사·자막':'영상 설정 · '+P.kindNames[kind]}에서 등록해 주세요.`);
    return;
  }
  const id=selected;if(view==='studio'&&step==='video')await saveVideo();const j=await api(`/tracks/${id}/render`,{method:'POST',body:JSON.stringify({profile:kind,preview:false})});state.jobs[j.id]=j;renderJobs();notify('영상 제작을 시작했습니다.');}
// 파일 제작: 아직 없거나 바뀐 파일은 바로 만들고, 이미 최신이면 '다시 만들 필요 없음'을 알린 뒤 확인을 받는다.
const josa=(word,[a,b])=>{const c=(word.at(-1)||'').charCodeAt(0)-0xAC00;return c>=0&&c<11172?(c%28?a:b):`${a}(${b})`;};
async function makeFile(kind,force=false){
  const t=current();if(!t)return;
  const st=P.fileStatus(t,kind),name=P.fileNames[kind],again=st==='current'||st==='imported';
  // i2MV: AI 컷 계획에서 승인하지 않은 컷이 있으면 그대로 만들지 한 번 확인한다(검토 대기 그림도 영상에 들어감).
  const review=kind==='i2mv'?P.planReview(t):null,unchecked=review&&review.pending>0;
  if(!force&&(again||unchecked)){
    const reasons=[];
    if(unchecked)reasons.push(`AI 컷 ${review.total}개 중 ${review.pending}개를 아직 승인하지 않았습니다${review.review?` (검토 대기 ${review.review}개`:' ('}${review.planned?`${review.review?', ':''}그림 없음 ${review.planned}개`:''}${review.generating?`${review.review||review.planned?', ':''}그리는 중 ${review.generating}개`:''}). 검토 대기 그림도 그대로 영상에 들어가고, 그림이 없는 구간은 앞 장면이 이어집니다.`);
    if(again)reasons.push(st==='imported'?`PC 버전에서 가져온 ${name}${josa(name,['이','가'])} 이미 있습니다. 웹의 현재 설정으로 새로 만들면 결과가 달라질 수 있습니다.`:`이미 만든 ${name}${josa(name,['이','가'])} 지금 음원·설정과 같습니다. 바뀐 것이 없어 다시 만들 필요는 없습니다.`);
    const title=again?`${V.esc(name)}${josa(name,['을','를'])} 다시 만들까요?`:`검토가 끝나지 않았습니다. ${V.esc(name)}${josa(name,['을','를'])} 만들까요?`;
    openDialog(`<h2>${title}</h2>${reasons.map(r=>`<p class="hint spaced">${V.esc(r)}</p>`).join('')}${again?'<p class="hint spaced">다시 만들어도 이전 파일은 작업 이력에 남습니다.</p>':''}<div class="dialog-actions">${unchecked?`<button class="btn ghost" data-review-i2mv="1">컷 검토하러 가기</button>`:''}<button class="btn primary" data-action="close-dialog">만들지 않기</button><button class="btn ghost" data-make="${kind}" data-force="1">그래도 만들기</button></div>`);
    return;
  }
  if($('dialog').open)$('dialog').close();
  if(kind==='mp3')return job('mp3');
  if(kind==='thumbnail')return actions.thumbnail();
  return renderVideo(kind);
}
// 플레이리스트 합치기: 고른 곡의 해상도가 다르면 경고하고 제작 버튼을 막는다(서버도 같은 조건으로 거부).
function playlistCheck(){
  const ids=playlistForm.picked,note=$('playlistCheck'),button=document.querySelector('[data-action="playlist-start"]');
  const sizes=[...new Set(ids.map(id=>P.playlistSize(state.tracks[id])))],dur=ids.map(id=>state.tracks[id].analysis?.duration||0),loops=Math.max(1,Number(playlistForm.loops)||1);
  const total=PM.playlistTotal(dur,loops,playlistForm.fade),music=dur.reduce((a,b)=>a+b,0);
  const lacking=ids.map(id=>[state.tracks[id].name,P.videoMissing(state.tracks[id],P.combineKind.value)]).filter(([,m])=>m).map(([name,m])=>`${name}: ${m.text} 필요`);
  const problem=!ids.length?'곡을 하나 이상 고르세요.':lacking.length?lacking.join(' / '):sizes.length>1?`해상도가 서로 다른 곡은 합칠 수 없습니다 (${sizes.join(' / ')}). 영상 설정 · 플레이리스트에서 해상도를 맞춰 주세요.`:music*loops>12*3600?'한 파일은 최대 12시간까지입니다. 곡 수나 반복 횟수를 줄여 주세요.':'';
  if(note){note.innerHTML=ids.length?`<strong class="picked-total">총 약 ${PM.longTime(total)}</strong> · 곡 ${PM.longTime(music)}${loops>1?` × ${loops}번`:''}${total-music*loops>0?` + 전환 ${PM.longTime(total-music*loops)}`:''} · ${sizes.join(' / ')}${problem?`<br><span class="warning-text">${V.esc(problem)}</span>`:''}`:V.esc(problem);}
  if(button){button.dataset.problem=problem?'1':'';button.disabled=!!problem||!!button.dataset.busyDisabled;}
  return problem;
}
// 음원 등록: 파일 또는 Suno 링크
const sunoImport=createSunoImport({api,openDialog,notify,esc:V.esc,upload:uploadFiles,saveFirst:async()=>{if(timingEditor)await saveText();},tracks:()=>Object.values(state.tracks),
  onLinked:async t=>{state.tracks[t.id]=Object.assign(state.tracks[t.id]||{},t);render();await refresh();},
  onTrack:async(t,mastered)=>{state.tracks[t.id]=t;selected=t.id;openNew(mastered);await chooseTrack(current());render();await refresh();}});
const actions={
  // 영상 설정까지 마치면 곡의 작업 순서는 끝난다. 파일은 '파일 제작' 화면에서 만든다.
  'finish-flow':async()=>{
    await saveSettings();await saveVideo();
    const done=V.isDone(current());if(!done)await advanceStage(V.DONE);
    view='files';subPage.files='track';backToFiles=null;render();scrollTopAll();
    notify(done?'설정을 저장했습니다. 필요한 파일을 만드세요.':`작업을 완료했습니다.${current().visible===false?'':' 홈페이지에 공개되었습니다.'} 이제 필요한 파일을 만드세요.`);
  },
  upload:()=>sunoImport.open(),
  'tuner-render':()=>tuner.render(),
  'tuner-follow':()=>tuner.follow(),
  'suno-link':()=>sunoImport.open({target:selected}),
  refresh:()=>refresh(true),
  'close-dialog':()=>$('dialog').close(),
  recommend:async()=>{const id=selected;await saveSettings(id);notify('고른 소리를 기준곡과 비교하고 있습니다.');adopt(await api(`/tracks/${id}/recommend`,{method:'POST',body:JSON.stringify({settings:settings()})}));if(id!==selected)return;drafts[selected]={...settings(),...current().suggested,style:settings().style,target:settings().target,reference:settings().reference,cleanup:settings().cleanup,source:settings().source};await saveSettings();render();notify('분석 기반 추천을 적용했습니다. 튜닝본을 만들어 비교해 보세요.');},
  'tune-reasons':()=>openDialog(V.tuneReasons(current())),
  reset:async()=>{drafts[selected]={...V.defaults};await saveSettings();render();notify('튜닝과 마스터링 설정을 초기화했습니다.');},
  preview:()=>job('preview'),
  master:async()=>{const id=selected,made={bitwize:'bitwize로 만든',external:'밖에서 마스터링해 올린',tuner:'사운드 튜너로 만든'}[current().master_engine];
    if(made&&!await ask('완성본을 바꿀까요?',[`지금 완성본은 ${made} 것입니다. 다시 완성하면 이 화면의 설정으로 새로 만든 소리로 바뀝니다.`],'다시 완성'))return;
    await job('master',{},id);},
  mp3:()=>job('mp3'),analyze:()=>job('analyze'),
  cleanup:()=>job('cleanup'),
  'video-defaults':()=>{fillVideo({...videoSettings(),font:'hoonsGotic',title_font:'hoonsGotic SemiBold',subtitle_font:'Segoe UI',blur:10,darkness:.05,lines:1},'추천 글꼴과 배경으로 맞췄습니다.');},
  'lyric-preset':()=>{const p=videoSettings();fillVideo({...p,...P.lyricPreset(p.aspect,p.aspect==='9:16'?p.lyric_layout:'default')},'추천 배치로 맞췄습니다.');},
  'video-default-set':async b=>{const kind=videoKind,platform=b.dataset.platform,sub=P.isLyric(kind)&&videoSettings().subtitle?.trim(),slot=`${P.slotName(platform)} ${P.kindNames[kind]}${sub?' · 부제목 있음':''}`;if(!confirm(`지금 설정을 '${slot}' 기본값으로 저장할까요?${P.slotValue(kind,platform,videoSettings().subtitle)?'\n저장해 둔 이전 값은 바뀝니다.':''}`))return;const r=await api(`/video-defaults/${kind}?platform=${platform}`,{method:'PUT',body:JSON.stringify({...videoSettings()})});if(platform==='common')state.video_defaults={...state.video_defaults,[r.kind]:r.defaults};else state.video_presets={...state.video_presets,[platform]:{...state.video_presets?.[platform],[r.kind]:r.defaults}};P.syncSlots(state);actions['video-load']();notify(`'${slot}' 기본값을 저장했습니다.`);},
  // 설정 불러오기: 다른 곡의 설정이나 기본값을 이 곡 초안에 채운다(곡마다 다른 제목·부제 글자와 쇼츠 구간은 그대로)
  'video-load':()=>{P.syncSlots(state);openDialog(P.loadDialog(current(),videoKind,Object.values(state.tracks),videoSettings()));$('dialog').classList.add('wide');},
  'video-load-from':b=>{const from=state.tracks[b.dataset.from];loadVideo(P.getProfile(from,videoKind),`'${from.name}' 설정`);},
  'video-load-slot':b=>{const s=b.dataset.platform,d=((s==='common'?state.video_defaults:state.video_presets?.[s])||{})[b.dataset.slot];if(!d)throw new Error('비어 있는 기본값입니다.');loadVideo(P.toPct(d),`${P.slotName(s)} 기본값`);},
  'save-video':async b=>{const label=b?.textContent;if(b){b.disabled=true;b.textContent='저장 중…';}try{await saveVideo();}finally{if(b?.isConnected){b.disabled=false;b.textContent=label;}}notify('이 음원의 '+P.kindNames[videoKind]+' 설정을 저장했습니다.');},
  'replace-master':()=>{
    const id=selected,had=!!current().master,input=Object.assign(document.createElement('input'),{type:'file',accept:'audio/*,.wav,.flac,.aiff,.aif'});
    input.onchange=async()=>{const file=input.files[0];if(!file)return;try{
      if(had&&!await ask('완성본을 바꿀까요?',[`‘${state.tracks[id].name}’의 완성본을 고른 파일(${file.name})로 바꿉니다. 자막과 영상 설정은 그대로 씁니다.`,'길이가 다르면 자막 시간을 다시 확인해야 합니다. MP3와 영상은 다시 만들어야 새 소리가 들어갑니다. 지금 완성본은 작업 이력에 남습니다.'],'바꾸기'))return;
      if(timingEditor&&id===selected)await saveText();notify(`${file.name} · 올리는 중`);const form=new FormData();form.append('file',file);const t=await api(`/tracks/${id}/master-file`,{method:'POST',body:form});adopt(t).settings_signature=t.master_signature;
      if(id===selected){if(!had&&view==='studio')step='lyrics';await chooseTrack(current(),t.master?'master':'source');}render();notify(t.master?(had?'완성본을 바꿨습니다. MP3와 영상을 다시 만드세요.':'올린 파일을 완성본으로 넣었습니다.'):'올린 파일로 바꿔 넣었습니다. 길이가 앞 파일과 달라 자막 시간을 확인해 주세요.');await refresh();
    }catch(e){notify(e.message);}};
    input.click();
  },
  'import-completed':async()=>{const j=await api('/library/import-completed',{method:'POST'});state.jobs[j.id]=j;renderJobs();notify('기존 보관함의 완성곡을 가져옵니다. 이미 등록한 곡은 중복 생성하지 않습니다.');},
  'playlist-start':async()=>{rememberPlaylist();const problem=playlistCheck();if(problem)throw new Error(problem);const ids=playlistForm.picked,total=PM.playlistTotal(ids.map(id=>state.tracks[id].analysis?.duration||0),Number(playlistForm.loops)||1,playlistForm.fade);if(!confirm(`${ids.length}곡을 이 순서로 합쳐 약 ${PM.longTime(total)} 길이의 플레이리스트 영상을 만들까요?`))return;const j=await api('/playlists/render',{method:'POST',body:JSON.stringify({tracks:ids,kind:P.combineKind.value,loops:Number($('playlistLoops').value),fade_seconds:Number($('playlistFade').value),name:$('playlistName').value})});state.jobs[j.id]=j;$('dialog').close();renderJobs();notify('플레이리스트 제작을 시작했습니다. 완료 파일은 첫 번째 곡의 제작 이력에 저장됩니다.');},
  'save-text':async()=>{await saveText();if(timingEditor)notify('가사와 자막을 저장했습니다.');},
  align:async()=>{
    const id=selected,language=$('language')?.value||'auto';
    if(alignmentStarting.has(id))return;
    await saveText();
    if(alignmentStarting.has(id)||id!==selected)return;
    const t=state.tracks[id];
    if((t.srt||'').trim()&&!await ask('자막 타이밍을 새로 맞출까요?',['지금 자막의 시간이 모두 새로 정해집니다. 끝난 뒤 ‘이전 자막으로’를 누르면 되돌릴 수 있습니다.',...(t.i2mv||t.i2mv_plan?['이 곡의 씬 구성은 지금 자막에 맞춰져 있어, 바꾸면 장면 배치가 어긋납니다.']:[])],'새로 맞추기'))return;
    alignmentStarting.add(id);renderJobs();
    try{await job('align',{lyrics:state.tracks[id].lyrics,language},id);}
    finally{alignmentStarting.delete(id);renderJobs();}
  },
  'srt-restore':async()=>{const id=selected;await saveText();adopt(await api(`/tracks/${id}/srt-restore`,{method:'POST'}));render();notify('이전 자막으로 되돌렸습니다. 한 번 더 누르면 방금 전 자막으로 돌아갑니다.');},
  video:async()=>{const extra={canvas:$('canvas').value,visualizer:$('visualizer').value,short:$('short').checked};await saveText();await job('video',extra);},
  'image-upload':()=>asset('image'), 'reference-upload':()=>asset('reference_file'),
  rename:()=>openDialog(`<h2>음원 이름 바꾸기</h2><p class="hint">원본 파일 이름은 바뀌지 않습니다.</p><input class="spaced" type="text" id="renameInput" value="${V.esc(current().name)}" maxlength="150"><button class="btn primary spaced" data-action="save-name">저장</button>`),
  'save-name':async()=>{if(timingEditor)await saveText();const t=await api(`/tracks/${selected}`,{method:'PATCH',body:JSON.stringify({name:$('renameInput').value.trim()})});Object.assign(current(),t);$('dialog').close();render();chooseTrack(current(),getMode(),true);},
  legacy:async()=>{const items=await api('/legacy');openDialog(`<h2>기존 Studio 보관함</h2>${items.some(t=>!t.imported)?'<div class="legacy-head"><label class="row"><input type="checkbox" id="legacyAll"> 전체 선택</label><span id="legacyCount" class="hint" aria-live="polite">0개 선택</span></div>':''}<div class="legacy-items">${items.map(t=>`<label class="legacy-item"><input type="checkbox" data-legacy="${V.esc(t.key)}" ${t.imported?'disabled':''}><span>${V.esc(t.name)}<small><br>${V.esc(t.project)} ${t.imported?'· 이미 불러옴':''}</small></span></label>`).join('')||'<p class="hint">불러올 기존 음원이 없습니다.</p>'}</div><button class="btn primary" data-action="import-legacy" disabled>선택 음원 가져오기</button>`);},
  'import-legacy':async()=>{const keys=[...document.querySelectorAll('[data-legacy]:checked')].map(i=>i.dataset.legacy);if(!keys.length)throw new Error('가져올 음원을 선택해 주세요.');notify('기존 음원을 복사하고 있습니다.');await api('/legacy/import',{method:'POST',body:JSON.stringify({keys})});$('dialog').close();await refresh(true);},
  batch:async()=>{const ids=[...document.querySelectorAll('[data-select-track]:checked')].map(i=>i.dataset.selectTrack);if(!ids.length)throw new Error('자동 완성할 음원을 선택해 주세요.');
    const made=ids.filter(id=>state.tracks[id].master).length;
    if(made&&!await ask(`완성한 ${made}곡의 완성본을 바꿀까요?`,[`고른 ${ids.length}곡 중 ${made}곡은 이미 완성본이 있습니다. 계속하면 자동 추천 설정으로 새로 마스터링한 소리로 바뀝니다.`,'bitwize나 밖에서 만든 완성본도 바뀌며, 화면에서 되돌리는 버튼은 없습니다.'],'모두 다시 만들기'))return;
    let n=0;
    // 작업을 건 곡은 바로 선택에서 뺀다: 중간에 멈춰도(대기 30개 제한 등) 남은 곡만 이어서 할 수 있다
    try{for(const id of ids){await job('master',{settings:{...V.defaults,...state.tracks[id].suggested}},id);n++;batchSel.delete(id);const c=document.querySelector(`[data-select-track="${id}"]`);if(c)c.checked=false;}}
    catch(e){throw new Error(`${n}곡을 대기열에 넣었고 ${ids.length-n}곡이 남았습니다. ${e.message}`);}
    finally{drawBatch();}
    notify(`${n}곡을 자동 완성 대기열에 추가했습니다.`);},
  'ai-open':()=>openAiDialog(),
  'bitwize-open':b=>openBitwize(b.dataset.id||selected),
  'bitwize-pick':b=>schedulePick(b.dataset.id||bitwizeTrackId),
  // 후보를 새로 만들면 이전 후보 폴더를 지우므로, 시작하기 전에 플레이어가 이전 후보 파일을 놓게 한다(취소와 같다).
  'bitwize-analyze':bitwizeTry(async b=>{const id=b.dataset.id;BWP.stop();await job('bitwize_analyze',bitwizeBody(id),id);refreshBitwizeDialog();}),
  'bitwize-run':bitwizeTry(async b=>{const id=b.dataset.id;BWP.stop();await job('bitwize',bitwizeBody(id),id);refreshBitwizeDialog();}),
  // 기존 플레이어의 모드 전환으로 듣는다(두 파일은 같은 LUFS로 맞춰져 있다)
  // 팝업 플레이어: 재생/일시 정지·원본(같은 음량)/결과 전환·구간 비교(원본 3초 → 결과 3초)·이어서 듣기·대역 막대에 보여 줄 것
  'bwp-toggle':()=>BWP.toggle(),
  'bwp-use':b=>BWP.use(b.dataset.bwKind),
  'bwp-passage':b=>{const id=bitwizeTrackId,c=state.tracks[id]?.bitwize_candidate,i=Number(b.dataset.bwIndex),p=passagesOf(c?.listen)[i];if(!p)return;
    const f=bitwizeForms[id]||(bitwizeForms[id]={});f.band=i;f.bandKey=c.job_id||c.file;refreshBitwizeDialog();BWP.playPassage(Number(p.start),i);},
  'bwp-passages':()=>{const c=state.tracks[bitwizeTrackId]?.bitwize_candidate,ps=passagesOf(c?.listen);if(ps.length)BWP.playPassages(ps.map(p=>Number(p.start)),ps.map((_,i)=>i));},
  'bwp-band':b=>{const id=bitwizeTrackId,c=state.tracks[id]?.bitwize_candidate;if(!c)return;const f=bitwizeForms[id]||(bitwizeForms[id]={});f.band=b.dataset.bwIndex==='whole'?'whole':Number(b.dataset.bwIndex);f.bandKey=c.job_id||c.file;refreshBitwizeDialog();},
  'bitwize-accept':async b=>{const id=b.dataset.id,t=state.tracks[id];BWP.stop();if(!t)return;
    if(!t.master)return actions['bitwize-accept-confirm'](b);
    openDialog(`<h2>완성본을 바꿀까요?</h2><p class="hint spaced">지금 완성본을 bitwize 결과로 바꿉니다. 이 완성본으로 만든 MP3·영상은 '다시 만들기 권장'이 됩니다.</p><div class="dialog-actions"><button class="btn ghost" data-action="bitwize-open" data-id="${V.esc(id)}">그만두기</button><button class="btn primary" data-action="bitwize-accept-confirm" data-id="${V.esc(id)}">바꾸기</button></div>`);},
  'bitwize-accept-confirm':bitwizeTry(async b=>{BWP.stop();
    const id=b.dataset.id,r=await api(`/tracks/${id}/bitwize/accept`,{method:'POST'});
    // bitwize 완성본의 지문은 master_signature와 같다. 갱신 전까지 ↻ 안내가 깜빡이지 않게 미리 맞춘다.
    adopt(r.track).settings_signature=r.track.master_signature;delete bitwizeForms[id];
    if($('dialog').open)$('dialog').close();
    await refresh();
    if(id===selected&&current()){await chooseTrack(current(),'master',true);await goStep('lyrics',true);}
    notify('bitwize 결과를 완성본으로 저장했습니다.');}),
  'bitwize-discard':bitwizeTry(async b=>{
    const id=b.dataset.id,t=state.tracks[id];
    if(bitwizeRunning(id)){if($('dialog').open)$('dialog').close();notify('bitwize 작업은 계속 진행됩니다. 멈추려면 진행 막대의 취소를 누르세요.');return;}
    if(!t?.bitwize_candidate){if($('dialog').open)$('dialog').close();return;}
    BWP.stop();
    adopt((await api(`/tracks/${id}/bitwize/discard`,{method:'POST'})).track);if(bitwizeForms[id])delete bitwizeForms[id].picked;
    if($('dialog').open)$('dialog').close();
    await refresh();notify('bitwize 결과를 버렸습니다.');}),
  'ai-generate':async b=>{const engine=P.activeEngine(state.comfy),f={...aiForm()};if(!engine)throw new Error('ComfyUI를 연결하거나 끊는 중입니다. 잠시 뒤 다시 눌러 주세요.');
    if(videoKind!=='i2mv'){const target=designTarget();await flushDesign(target);const j=await api(`/tracks/${selected}/ai-images`,{method:'POST',body:JSON.stringify({...f,target,engine,kind:videoKind,count:Number(f.count),design:true,description:'',notes:'',spec:''})});state.jobs[j.id]=j;renderJobs();refreshAiDialog();notify(engine==='codex'?'[Codex] 그리기를 시작했습니다. 한 장에 1~3분 걸리며 다른 화면에서도 진행됩니다.':'[ComfyUI] 그리기를 시작했습니다. 프롬프트가 없으면 Claude가 먼저 씁니다. 한 장에 10초 안팎.');return;}
    if(f.target==='i2mv_scene'&&!String(f.description||'').trim())throw new Error('원하는 이미지를 한글로 적어 주세요.');
    const j=await api(`/tracks/${selected}/ai-images`,{method:'POST',body:JSON.stringify({...f,engine,kind:videoKind,count:Number(f.count)})});state.jobs[j.id]=j;renderJobs();notify(engine==='codex'?'[Codex] 그리기를 시작했습니다. 한 장에 1~3분 걸리며 다른 화면에서도 진행됩니다.':'[ComfyUI] Claude가 지시문을 쓴 뒤 Qwen Image로 그립니다. 한 장에 10초 안팎(처음 실행이면 더 걸림).');},
  'ai-apply':async b=>{
    const id=selected,c=(current().ai_images||[]).find(x=>x.id===b.dataset.id);if(!c)return;
    if(c.target==='i2mv_scene'){
      const slot=Number(aiForm().slot)||0,r=await api(`/tracks/${id}/ai-images/${c.id}/apply`,{method:'POST'});
      I.assign(id,slot,r.asset,r.url);if($('dialog').open)$('dialog').close();
      previewLines[id+':i2mv']=I.lyricIndex(id,slot);render();
      notify(`${slot+1}번 가사 구간에 넣었습니다. 점점 커지기가 적용되며, 최종 확대 영역을 조정한 뒤 '설정 저장'을 눌러 주세요.`);return;
    }
    if(c.file.endsWith('.svg')){
      // SVG 후보는 브라우저에서 영상 해상도 JPG로 그려 기존 이미지 등록과 같은 경로로 올린다.
      notify('그림을 JPG로 변환하고 있습니다…');
      const blob=await svgToJpeg(`/api/tracks/${id}/ai-images/${c.id}`,c.size[0],c.size[1]);
      const form=new FormData();form.append('file',blob,'claude-art.jpg');form.append('kind',c.target);
      await api(`/tracks/${id}/asset`,{method:'POST',body:form});if($('dialog').open)$('dialog').close();await refresh();
      notify('이미지를 적용했습니다. 비율·위치를 조정할 수 있습니다.');if(await editCover(id,c.target))await refresh();return;
    }
    const r=await api(`/tracks/${id}/ai-images/${c.id}/apply`,{method:'POST'});adopt(r.track);if($('dialog').open)$('dialog').close();render();notify('이미지를 적용했습니다. 미리보기에서 확인하고 비율·위치를 조정할 수 있습니다.');if(await editCover(id,r.target))await refresh();
  },
  'ai-refine':b=>{
    const c=(current().ai_images||[]).find(x=>x.id===b.dataset.id);if(!c)return;
    // 다시 그리는 엔진은 후보를 만든 엔진이 아니라 지금 쓸 수 있는 엔진(ComfyUI 연결 여부)이다.
    const engine=P.activeEngine(state.comfy);if(!engine)throw new Error('ComfyUI를 연결하거나 끊는 중입니다. 잠시 뒤 다시 눌러 주세요.');
    const who=P.engineNames[engine],made=P.engineNames[c.engine]||'Codex';
    openDialog(`<h2>명세 보고 다시 그리기 · ${who}</h2><div class="engine-bar ${engine} spaced"><span class="engine-dot"></span><div><b>${who}로 그립니다</b><small>이 그림은 ${made}가 그렸습니다.${engine!==c.engine?` 지금은 ${engine==='comfy'?'ComfyUI와 연결되어 있어':'ComfyUI와 연결되어 있지 않아'} ${who}로 다시 그립니다.`:''}</small></div></div><p class="hint spaced">${engine==='comfy'?'고친 내용은 영어 문장으로 바꿔 ComfyUI(Qwen Image)에 넣습니다.':'고친 명세를 그대로 Codex에 넣습니다.'} 한 번에 한 가지만 고치면(예: Lighting/mood, Color palette) 차이를 비교하기 쉽습니다. 1장을 새로 그립니다.</p><textarea id="aiSpec" class="mono spaced" rows="16" maxlength="6000">${V.esc(c.prompt)}</textarea><div class="dialog-actions"><button class="btn ghost" data-action="close-dialog">취소</button><button class="btn primary" data-action="ai-refine-run" data-id="${c.id}">${who}로 이 명세 1장 그리기</button></div>`);
  },
  'ai-refine-run':async b=>{
    const c=(current().ai_images||[]).find(x=>x.id===b.dataset.id),spec=$('aiSpec').value.trim();if(!c||!spec)return;
    const j=await api(`/tracks/${selected}/ai-images`,{method:'POST',body:JSON.stringify({engine:P.activeEngine(state.comfy)||'codex',target:c.target,kind:videoKind,style:c.style,count:1,spec,use_reference:aiForm().use_reference})});
    state.jobs[j.id]=j;$('dialog').close();renderJobs();notify(`[${P.engineNames[P.activeEngine(state.comfy)||'codex']}] 고친 명세로 다시 그리기 시작했습니다.`);
  },
  'design-prompt':async b=>{const target=b.dataset.designTarget,f=aiForm();await flushDesign(target);const j=await api(`/tracks/${selected}/ai-design/${target}/prompt`,{method:'POST',body:JSON.stringify({kind:videoKind,style:f.style,focus:f.focus,use_reference:f.use_reference})});state.jobs[j.id]=j;renderJobs();refreshAiDialog();notify('Claude가 프롬프트를 쓰고 있습니다. 30초~1분쯤 걸립니다.');},
  'design-revise':async b=>{const engine=P.activeEngine(state.comfy),c=(current().ai_images||[]).find(x=>x.id===b.dataset.id),fb=String(designDrafts['fb:'+b.dataset.id]||'').trim();if(!engine)throw new Error('ComfyUI를 연결하거나 끊는 중입니다. 잠시 뒤 다시 눌러 주세요.');if(!c)return;if(!fb)throw new Error('수정 요청을 적어 주세요. 예: 더 어둡게, 사람을 왼쪽에');const f=aiForm();
    const j=await api(`/tracks/${selected}/ai-images`,{method:'POST',body:JSON.stringify({engine,target:c.target,kind:videoKind,style:f.style,focus:f.focus,count:1,use_reference:f.use_reference,design:true,feedback:fb,from_candidate:c.id})});delete designDrafts['fb:'+c.id];state.jobs[j.id]=j;renderJobs();refreshAiDialog();notify(`[${P.engineNames[engine]}] 수정 요청을 반영해 1장 다시 그립니다.`);},
  'design-refs':b=>openDesignRefs(b.dataset.designTarget),
  'design-base-clear':async b=>{adopt(await api(`/tracks/${selected}/ai-design/${b.dataset.designTarget}/base`,{method:'DELETE'}));refreshAiDialog();refreshDesignRefs();notify('베이스를 뺐습니다.');},
  'design-char-drop':async b=>{const target=b.dataset.designTarget,now=P.designOf(current(),target).characters;adopt(await api(`/tracks/${selected}/ai-design/${target}`,{method:'PATCH',body:JSON.stringify({characters:now.filter(x=>x!==b.dataset.char)})}));refreshAiDialog();refreshDesignRefs();notify('참고 이미지를 뺐습니다.');},
  'ai-delete':async b=>{const id=selected;adopt(await api(`/tracks/${id}/ai-images/${b.dataset.id}`,{method:'DELETE'}));render();},
  'ai-reference-clear':async()=>{const id=selected;adopt(await api(`/tracks/${id}/ai-reference`,{method:'DELETE'}));render();},
  'band-auto':b=>{videoDrafts[selected+':'+videoKind]=P.adaptProfile({...videoSettings(),[b.dataset.key]:''},videoKind);render();},
  // 릴스: 9:16 Full HD + 버튼·설명 자리를 비우는 배치(제목·부제목·가사·시각화 위치를 함께 옮긴다). 저장 전 초안만 바꾼다
  'video-undo-load':()=>{const k=selected+':'+videoKind;videoDrafts[k]=videoBefore[k];delete videoBefore[k];render();notify('불러오기 전 설정으로 되돌렸습니다.');},
  'preset-reels':()=>{const p=videoSettings(),saved=P.slotValue(videoKind,'instagram',p.subtitle);
    if(saved)fillVideo(P.adaptProfile({...p,...P.toPct(saved),aspect:'9:16'},videoKind),'저장해 둔 Instagram 기본값으로 맞췄습니다.');
    else fillVideo(P.adaptProfile({...p,aspect:'9:16',resolution:'fhd',lyric_layout:'reels',lyric_auto_layout:true,...P.placement('9:16','reels')},videoKind),'Instagram 릴스용 9:16 Full HD 배치로 맞췄습니다.');},
  thumbnail:async()=>{const id=selected;notify('썸네일을 만들고 있습니다…');const t=await api(`/tracks/${id}/thumbnail`,{method:'POST',body:JSON.stringify({title:current().name,subtitle:'내맘플리'})});adopt(t).thumbnail_current=true;render();notify('썸네일을 만들었습니다. 작업 이력에도 저장됩니다.');},
  'upload-reset':()=>{const p=(uploadDrafts[selected]||current().upload_text||{}).platform||'youtube';uploadDrafts[selected]=P.uploadTemplate(current(),p);render();},
  'upload-save':async()=>{const id=selected,draft=uploadDrafts[id]||current().upload_text||P.uploadTemplate(current(),'youtube');const t=await api(`/tracks/${id}`,{method:'PATCH',body:JSON.stringify({upload_text:draft})});adopt(t);delete uploadDrafts[id];render();notify('업로드 문구를 저장했습니다.');},
  archive:async b=>{
    const id=b.dataset.id,t=await api(`/tracks/${id}/archive`,{method:'POST',body:JSON.stringify({archived:true})});
    adopt(t);
    if(selected===id){selected=activeTracks()[0]?.id;if(current())await chooseTrack(current());}
    render();notify(`‘${t.name}’을(를) 보관했습니다. 아래 ‘보관된 곡’에서 언제든 복원할 수 있습니다.`);
  },
  restore:async b=>{const id=b.dataset.id,t=await api(`/tracks/${id}/archive`,{method:'POST',body:JSON.stringify({archived:false})});adopt(t);render();notify(`‘${t.name}’을(를) 복원했습니다.`);},
  purge:b=>{
    const t=state.tracks[b.dataset.id],size=V.bytes(storage?.tracks?.[t.id]?.bytes);
    const playlists=(t.outputs||[]).filter(o=>o.report?.combined_playlist).length;
    openDialog(`<h2>영구 삭제할까요?</h2><p class="hint spaced"><strong>${V.esc(t.name)}</strong>의 원본 복사본, 튜닝본, 완성본, 영상, 작업 이력이 이 PC에서 지워집니다 (${size}). <strong>되돌릴 수 없습니다.</strong></p>${playlists?`<div class="notice warning">이 곡에 저장된 여러 곡 플레이리스트 영상 ${playlists}개도 함께 지워집니다.</div>`:''}<p class="hint spaced">${t.legacy_key||t.legacy_completed_key?'기존 Studio 보관함(E:\\codex\\Suno\\Library)의 원본은 그대로 남아 있어 다시 가져올 수 있습니다.':'이 곡은 직접 업로드한 음원이라 원본 파일도 함께 지워집니다.'}</p><div class="dialog-actions"><button class="btn ghost" data-action="close-dialog">취소</button><button class="btn danger-fill" data-action="confirm-purge" data-id="${t.id}">영구 삭제</button></div>`);
  },
  'confirm-purge':async b=>{
    const id=b.dataset.id,name=state.tracks[id]?.name,r=await api(`/tracks/${id}`,{method:'DELETE'});
    delete state.tracks[id];storage=null;$('dialog').close();render();
    notify(`‘${name}’을(를) 영구 삭제했습니다 · ${V.bytes(r.freed_bytes)} 확보${r.complete?'':' (사용 중인 일부 파일은 다음 정리 때 지웁니다)'}`);
  },
  'delete-output':b=>{
    const t=state.tracks[b.dataset.id],o=(t?.outputs||[]).find(x=>x.id===b.dataset.output);if(!o)return;
    openDialog(`<h2>이전 결과물을 지울까요?</h2><p class="hint spaced"><strong>${V.esc(t.name)}</strong> · ${V.esc(o.kind.toUpperCase())} · ${new Date(o.created).toLocaleString('ko-KR')}</p><p class="hint">파일과 작업 이력 항목이 지워지며 되돌릴 수 없습니다. 현재 완성본에는 영향이 없습니다.</p><div class="dialog-actions"><button class="btn ghost" data-action="close-dialog">취소</button><button class="btn danger-fill" data-action="confirm-delete-output" data-id="${t.id}" data-output="${o.id}">삭제</button></div>`);
  },
  'confirm-delete-output':async b=>{
    const id=b.dataset.id,oid=b.dataset.output,r=await api(`/tracks/${id}/outputs/${oid}`,{method:'DELETE'});
    state.tracks[id].outputs=state.tracks[id].outputs.filter(o=>o.id!==oid);storage=null;$('dialog').close();render();notify(`이전 결과물을 지웠습니다 · ${V.bytes(r.freed_bytes)} 확보`);
  },
  'storage-cleanup':async()=>{const t=(await api('/storage/plan')).totals||{},names=['쓰지 않는 작업 폴더','작업 중간 파일','튜닝본·제거 성분·예전 완성본 WAV','예전 영상·미리보기·이미지 후보'],total=[1,2,3,4].reduce((s,k)=>s+(t[k]||0),0);
    openDialog(`<h2>저장 공간을 정리할까요?</h2><ul class="help-list">${names.map((n,i)=>`<li>${n} · ${V.bytes(t[i+1]||0)}</li>`).join('')}</ul><p class="hint spaced">모두 ${V.bytes(total)}를 지웁니다. 원본·완성본·MP3·확정한 이미지와 영상은 남습니다. 지운 파일은 되살릴 수 없습니다.</p><div class="dialog-actions"><button class="btn ghost" data-action="close-dialog">취소</button><button class="btn primary" data-action="confirm-cleanup" ${total?'':'disabled'}>정리</button></div>`);},
  'confirm-cleanup':async()=>{const r=await api('/storage/apply',{method:'POST',body:JSON.stringify({phases:[1,2,3,4],track_ids:null})});storage=null;$('dialog').close();await refresh();render();notify(`파일 ${r.removed_files}개를 정리했습니다 · ${V.bytes(r.freed_bytes)} 확보${r.failed.length?` (사용 중인 ${r.failed.length}개는 건너뜀)`:''}${r.skipped_busy.length?` · 작업 중인 곡 ${r.skipped_busy.length}개는 건너뜀`:''}`);},
  help:()=>openDialog(`<h2>음악 완성, 이렇게 시작하세요</h2><ol class="help-list"><li>음원을 추가하거나 기존 보관함에서 가져오세요.</li><li><b>자동 튜닝 적용</b> 후 <b>튜닝본 만들기</b>로 전후를 들어보세요.</li><li>마스터링에서 스타일과 목표 음량을 고르고 <b>음악 완성</b>을 누르세요.</li><li>WAV 또는 MP3로 저장하고, 원한다면 가사와 커버 영상을 더하세요.</li></ol><p class="hint">슬라이더 값은 자동 저장됩니다. 가사와 SRT는 ‘가사 · 자막 저장’, 영상은 ‘설정 저장’으로 저장하세요. Deshimmer는 사운드 튜닝의 첫 단계에서 선택할 수 있습니다. 쇼츠·플레이리스트·리릭 비디오 설정은 곡별로 따로 보관합니다. 파일 처리는 이 PC에서 실행되며 외부 서비스로 업로드하지 않습니다.</p><div class="divider"></div><h3>튜닝 기능을 설계할 때 참고한 자료</h3><ul class="help-list"><li><a href="https://www.izotope.com/en/learn/how-to-eq-your-master" target="_blank" rel="noopener">iZotope · 마스터 EQ의 원칙</a></li><li><a href="https://ffmpeg.org/ffmpeg-filters.html" target="_blank" rel="noopener">FFmpeg · 컷 필터, EQ, 압축, 리미터</a></li></ul><p class="hint">추천은 측정 기반의 보수적인 출발점입니다. 곡마다 최선의 설정은 다를 수 있습니다. 완성본 피크는 4배 오버샘플링 추정값입니다.</p>`)
};
// 화면은 고정, 기능 칸만 스크롤: 다시 그려도(작업 진행 갱신 등) 칸마다 스크롤 위치를 그대로 둔다
const scrollMemo={};
const scrollers=()=>[...document.querySelectorAll('#main, #main [data-pane], #main > .studio-grid > *, #main .dash-table-wrap, #main .timing-card')];
let scrollCtx='';   // 지금 화면에 그려져 있는 화면·단계·곡(다시 그리기 전에 바뀐 값이 아니라)
const scrollKey=el=>[scrollCtx,el.id||el.dataset.pane||el.className||'c'+[...el.parentElement.children].indexOf(el)].join('|');
function holdScroll(){for(const el of scrollers())if(el.getClientRects().length)scrollMemo[scrollKey(el)]=el.scrollTop;}
function restoreScroll(){for(const el of scrollers()){const v=scrollMemo[scrollKey(el)];if(v&&el.scrollTop!==v)el.scrollTop=v;}}
// 화면 맨 위로: 문서가 아니라 지금 보이는 기능 칸들을
function scrollTopAll(){window.scrollTo({top:0});for(const el of scrollers())el.scrollTop=0;}
// 기능 탭: 그룹마다 고른 칸 하나만 보인다(처음엔 첫 칸). 다시 그려도 고른 칸을 기억한다
const subPage={tune:'balance'};
function applyPanes(){
  document.querySelectorAll('[data-sub-group]').forEach(g=>{
    const group=g.dataset.subGroup,keys=[...g.querySelectorAll('[data-sub]:not(:disabled)')].map(b=>b.dataset.sub.slice(group.length+1));
    const on=keys.includes(subPage[group])?subPage[group]:keys[0];
    g.querySelectorAll('[data-sub]').forEach(b=>{const yes=b.dataset.sub===group+':'+on;b.classList.toggle('active',yes);b.setAttribute('aria-selected',String(yes));});
    document.querySelectorAll(`[data-pane^="${group}:"]`).forEach(p=>p.hidden=p.dataset.pane!==group+':'+on);
    document.querySelectorAll(`[data-pane-hide^="${group}:"]`).forEach(p=>p.hidden=p.dataset.paneHide.split(' ').includes(group+':'+on));
  });
}
// 탭 = 한 화면 전환: 탭 자리는 그대로, 아래 화면이 통째로 바뀐다(앞 탭이면 위에서, 뒤 탭이면 아래에서 들어옴)
function openPane(b){
  const i=b.dataset.sub.indexOf(':'),group=b.dataset.sub.slice(0,i),key=b.dataset.sub.slice(i+1);
  const tabs=[...b.closest('[data-sub-group]').querySelectorAll('[data-sub]')],from=tabs.findIndex(x=>x.classList.contains('active')),to=tabs.indexOf(b);
  subPage[group]=key;applyPanes();drawCharts();drawVideoPreview();syncRoute();
  const pane=document.querySelector(`[data-pane="${group}:${key}"]`);if(!pane||from===to)return;
  const scroller=pane.closest('.studio-grid > *')||pane;scroller.scrollTop=0;
  if(matchMedia('(prefers-reduced-motion: reduce)').matches)return;
  pane.classList.remove('pane-up','pane-down');void pane.offsetWidth;pane.classList.add(to>from?'pane-down':'pane-up');
  pane.addEventListener('animationend',()=>pane.classList.remove('pane-up','pane-down'),{once:true});
}
document.addEventListener('keydown',e=>{
  const b=e.target.closest?.('[data-sub-group] [data-sub]');if(!b||!['ArrowLeft','ArrowRight'].includes(e.key))return;
  const tabs=[...b.closest('[data-sub-group]').querySelectorAll('[data-sub]:not(:disabled)')],n=tabs[(tabs.indexOf(b)+(e.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length];
  e.preventDefault();n.focus();openPane(n);
});
function asset(kind){assetKind=kind;assetTrack=selected;$('assetUpload').accept=kind!=='reference_file'?'image/png,image/jpeg,image/webp':'audio/*';$('assetUpload').click();}
// 여러 곡 합치기 왼쪽 표: 줄 아무 곳이나 눌러 고르기
document.addEventListener('click',e=>{const row=e.target.closest('[data-pick-row]');if(!row||e.target.closest('input,button,a'))return;const c=row.querySelector('[data-playlist-track]');c.checked=!c.checked;c.dispatchEvent(new Event('change',{bubbles:true}));});
document.addEventListener('click',async e=>{
  const b=e.target.closest('button,a');if(!b||b.disabled)return;
  try{
    if(b.dataset.sub){openPane(b);return;}
    if(b.dataset.say){notify(b.dataset.say);return;}
    if(b.dataset.listMode){localStorage.setItem('list-mode',b.dataset.listMode);render();return;}
    if(b.hasAttribute('data-show-more')){b.closest('section').querySelectorAll('[data-more]').forEach(r=>r.hidden=false);b.remove();return;}
    if(b.dataset.view){if(current()&&view==='studio'){if(step==='video')await saveVideo();if(step==='lyrics')await saveText();}view=b.dataset.view;backToFiles=null;if(b.dataset.paneOpen){const i=b.dataset.paneOpen.indexOf(':');subPage[b.dataset.paneOpen.slice(0,i)]=b.dataset.paneOpen.slice(i+1);}else if(view==='files')subPage.files=V.isDone(current())?'track':'list';if(view==='library')storage=null;render();}
    else if(b.dataset.fileTrack){selected=b.dataset.fileTrack;localStorage.setItem('suno-track',selected);await chooseTrack(current());subPage.files='track';render();scrollTopAll();}
    else if(b.dataset.visibleTrack){const t=state.tracks[b.dataset.visibleTrack],on=t.visible===false;adopt(await api(`/tracks/${t.id}`,{method:'PATCH',body:JSON.stringify({visible:on})}));render();notify(on?`‘${t.name}’을 홈페이지에 공개했습니다.`:`‘${t.name}’을 홈페이지에서 숨겼습니다.`);}
    else if(b.dataset.watch){$('audio').pause();I.playVideo(b.dataset.watch);}
    else if(b.dataset.make)await makeFile(b.dataset.make,!!b.dataset.force);
    else if(b.dataset.cellMake){if(selected!==b.dataset.cellTrack){selected=b.dataset.cellTrack;localStorage.setItem('suno-track',selected);await chooseTrack(current());render();}await makeFile(b.dataset.cellMake);}
    else if(b.dataset.reviewI2mv){$('dialog').close();view='studio';step='video';videoKind='i2mv';subPage.video='screen';render();scrollTopAll();notify('AI 컷을 검토한 뒤 파일 제작에서 다시 만들어 주세요.');}
    else if(b.dataset.track){if(view==='files'&&b.closest('main')){view='studio';step=V.lastStep(state.tracks[b.dataset.track]);selected=null;}await selectTrack(b.dataset.track,view==='home'&&!!b.closest('.dash-table'));}
    else if(b.dataset.step&&view==='tuner'){await chooseTrack(current(),'master',true);view='studio';step=b.dataset.step;render();}   // 완성본이 있을 때만 나오는 단추라 단계는 이미 열려 있다
    else if(b.dataset.step){if(view!=='studio'){view='studio';render();}await goStep(b.dataset.step,!!b.dataset.advance);}
    else if(b.dataset.aiGroup){const f=aiForm();f.style=P.firstStyle(aiStatus,b.dataset.aiGroup)||f.style;refreshAiDialog();}
    else if(b.dataset.aiStyle){aiForm().style=b.dataset.aiStyle;refreshAiDialog();}
    else if(b.dataset.aiFocus){aiForm().focus=b.dataset.aiFocus;refreshAiDialog();}
    else if(b.dataset.refClass){const id=selected,t=await api(`/tracks/${id}/ai-reference/class`,{method:'PATCH',body:JSON.stringify({group:b.dataset.refClass})});state.tracks[id]={...state.tracks[id],...t};render();refreshAiDialog();notify(b.dataset.refClass==='auto'?'분류를 자동(Claude가 참고 이미지를 읽은 결과)으로 둡니다.':'참고 이미지 분류를 정했습니다. 다음에 그리는 그림부터 반영됩니다.');}
    else if(b.dataset.sampleRef){const id=selected,t=await api(`/tracks/${id}/ai-reference/sample`,{method:'POST',body:JSON.stringify({style:b.dataset.sampleRef})});state.tracks[id]={...state.tracks[id],...t};aiForm().use_reference=true;render();notify(`‘${P.styleLabel(aiStatus,b.dataset.sampleRef)}’ 예시를 참고 이미지로 불러왔습니다. 이제 이 화풍·색감을 따라 그립니다.`);}
    else if(b.dataset.comfy){const go=b.dataset.comfy;if(go==='stop'&&!confirm('ComfyUI 연결을 끊을까요? 끊으면 Codex로 그립니다. 서버 PC의 ComfyUI는 그대로 켜져 있습니다.'))return;const before=state.comfy;state.comfy={...(before||{}),state:go==='start'?'starting':'stopping',error:''};render();try{state.comfy=await api(`/comfy/${go}`,{method:'POST'});}catch(e){state.comfy=before;render();throw e;}render();notify(go==='start'?'ComfyUI 서버에 연결하고 있습니다. 연결되면 ComfyUI로 그리고, 그동안 Codex는 꺼집니다.':'ComfyUI 연결을 끊고 있습니다. 끝나면 Codex로 그립니다.');}
    else if(b.dataset.videoKind){await saveVideo();videoKind=b.dataset.videoKind;render();}
    else if(b.dataset.crop){const id=selected,kind=b.dataset.crop;if(step==='video')await saveVideo();if(await editCover(id,kind))await refresh();}
    else if(b.dataset.asset){if(step==='video')await saveVideo();asset(b.dataset.asset);}
    else if(b.dataset.renderKind)await renderVideo(b.dataset.renderKind);
    else if(b.dataset.cleanup){setSetting('cleanup',b.dataset.cleanup);await saveSettings();render();}
    else if(b.dataset.tuneSource){setSetting('source',b.dataset.tuneSource);await saveSettings();render();}
    else if(b.dataset.pickMove!==undefined){const i=Number(b.dataset.pickMove),j=i+Number(b.dataset.direction),ids=[...playlistForm.picked];[ids[i],ids[j]]=[ids[j],ids[i]];setPicked(ids);}
    else if(b.dataset.pickRemove){setPicked(playlistForm.picked.filter(id=>id!==b.dataset.pickRemove));}
    else if(b.hasAttribute('data-pick-clear')){setPicked([]);}
    else if(b.dataset.batchRemove){const c=document.querySelector(`[data-select-track="${b.dataset.batchRemove}"]`);if(c)c.checked=false;drawBatch();}
    else if(b.dataset.style){setSetting('style',b.dataset.style);await saveSettings();render();}
    else if(b.dataset.refPick){setSetting('style','reference');setSetting('reference',b.dataset.refPick);await saveSettings();render();}
    else if(b.dataset.target){setSetting('target',Number(b.dataset.target));await saveSettings();render();}
    else if(b.hasAttribute('data-listen-play'))$('playButton').click();
    else if(b.hasAttribute('data-listen-stop')){const a=$('audio');a.pause();a.currentTime=0;}
    else if(b.dataset.listen){await chooseTrack(current(),b.dataset.listen,true);document.querySelectorAll('[data-listen]').forEach(n=>n.classList.toggle('active',n.dataset.listen===getMode()));}
    else if(b.dataset.download){if(['srt','lrc'].includes(b.dataset.download))await saveText();const a=document.createElement('a');a.href=V.media(current(),b.dataset.download,true);a.download='';a.click();}
    // 플랫폼을 바꿔도 쓰던 글은 플랫폼별로 남겨 둔다(돌아오면 그대로)
    else if(b.dataset.uploadPlatform){const t=current(),now=uploadDrafts[selected]||t.upload_text||P.uploadTemplate(t,'youtube'),kept=(uploadByPlatform[selected]||={});kept[now.platform||'youtube']=now;const to=b.dataset.uploadPlatform;uploadDrafts[selected]=kept[to]||(t.upload_text?.platform===to?t.upload_text:P.uploadTemplate(t,to));render();}
    else if(b.dataset.copy){const field=document.querySelector(`[data-upload="${b.dataset.copy}"]`);await copyText(field?.value||'');notify('복사했습니다.');}
    else if(b.dataset.dismissJob){await api(`/jobs/${b.dataset.dismissJob}`,{method:'DELETE'});delete state.jobs[b.dataset.dismissJob];renderJobs();}
    else if(b.dataset.cancel){await api(`/jobs/${b.dataset.cancel}/cancel`,{method:'POST'});notify('취소를 요청했습니다.');}
    else if(b.dataset.action&&actions[b.dataset.action]){await actions[b.dataset.action](b);if(b.hasAttribute('data-close-dialog')&&$('dialog').open)$('dialog').close();}
  }catch(error){notify(error.message);}
});
// 기존 Studio 가져오기 창: 전체 선택과 고른 개수
document.addEventListener('change',e=>{if(e.target.id!=='legacyAll'&&!e.target.dataset.legacy)return;const boxes=[...document.querySelectorAll('[data-legacy]:not(:disabled)')];if(e.target.id==='legacyAll')boxes.forEach(c=>c.checked=e.target.checked);const n=boxes.filter(c=>c.checked).length;if($('legacyAll')){$('legacyAll').checked=n>0&&n===boxes.length;$('legacyAll').indeterminate=n>0&&n<boxes.length;}if($('legacyCount'))$('legacyCount').textContent=`${n}개 선택`;const b=document.querySelector('[data-action="import-legacy"]');if(b){b.disabled=!n;b.textContent=n?`선택 음원 ${n}곡 가져오기`:'선택 음원 가져오기';}});
// 비었거나 범위를 벗어난 숫자는 설정에 넣지 않는다(넣으면 저장이 막혀 화면을 떠날 수 없다). 비워도 되는 칸은 제외
const badNumber=el=>el.type==='number'&&(el.validity.badInput||el.validity.rangeUnderflow||el.validity.rangeOverflow||(el.value===''&&el.dataset.video!=='visualizer_fill'&&!el.hasAttribute('data-nullable')));
$('trackFind').addEventListener('input',renderSidebar);
document.addEventListener('input',e=>{if(['playlistName','playlistLoops','playlistFade'].includes(e.target.id))drawPicked();
  if(bitwizeTrackId&&e.target.hasAttribute?.('data-bitwize-style')){(bitwizeForms[bitwizeTrackId]||(bitwizeForms[bitwizeTrackId]={})).style=e.target.value;actions['bitwize-pick']({dataset:{id:bitwizeTrackId}});return;}
  // 장르를 바꾸면 입력한 목표 음량을 버리고 새 장르의 기본값을 쓴다
  if(bitwizeTrackId&&e.target.hasAttribute?.('data-bitwize-genre')){clearTimeout(bitwizePickTimer);bitwizePickSeq++;const f=bitwizeForms[bitwizeTrackId]||(bitwizeForms[bitwizeTrackId]={});f.genre=e.target.value;delete f.target;refreshBitwizeDialog();return;}
  // 목표 음량은 값만 적어 둔다(입력 중에 다시 그리면 커서가 사라진다). 쓰다 만 값(예: '-1.')은 건너뛴다. 칸을 떠날 때 다시 그린다.
  if(bitwizeTrackId&&e.target.hasAttribute?.('data-bitwize-target')){if(!e.target.validity?.badInput)(bitwizeForms[bitwizeTrackId]||(bitwizeForms[bitwizeTrackId]={})).target=e.target.value;return;}
  const dk=e.target.dataset.design;if(dk){designDrafts[`${selected}:${e.target.dataset.designTarget}:${dk==='scene_ko'?'scene':'spec'}`]=e.target.value;return;}
  if(e.target.dataset.revise){designDrafts['fb:'+e.target.dataset.revise]=e.target.value;return;}
  const ak=e.target.dataset.ai;
  if(ak){const f=aiForm();f[ak]=e.target.type==='checkbox'?e.target.checked:['count','slot'].includes(ak)?Number(e.target.value):e.target.value;if(ak==='target')render();if(ak==='use_reference')refreshAiDialog();return;}
  const up=e.target.dataset.upload;
  if(up){const base=uploadDrafts[selected]||current().upload_text||P.uploadTemplate(current(),'youtube');uploadDrafts[selected]={...base,[up]:e.target.value};const count=e.target.closest('label')?.querySelector('[data-count-for]'),limit=P.uploadLimit(up,base.platform);if(count){count.textContent=`${e.target.value.length.toLocaleString()} / ${limit.toLocaleString()}자`;count.classList.toggle('over',e.target.value.length>limit);}return;}
  if(e.target.id==='previewLyric'){previewLines[selected+':'+videoKind]=Number(e.target.value);drawVideoPreview();return;}
  if(e.target.matches?.('[data-font-select]')&&e.target.value==='__more__'){const prev=e.target.dataset.current;P.fontsExpanded.value=true;e.target.innerHTML=P.fontOptionsHtml(prev,true);e.target.value=prev;try{e.target.showPicker?.();}catch{}return;}
  if(e.target.matches?.('[data-font-select]'))e.target.dataset.current=e.target.value;
  const vk=e.target.dataset.video;if(vk){if(badNumber(e.target))return;const value=e.target.hasAttribute('data-bool')?e.target.value==='true':(vk==='visualizer_fill'||e.target.hasAttribute('data-nullable'))&&e.target.value===''?null:e.target.type==='checkbox'?e.target.checked:['number','range'].includes(e.target.type)||vk==='lines'?Number(e.target.value):e.target.value;const next={...videoSettings(),[vk]:value};if(P.isLyric(videoKind)){if(vk==='lyric_y'||vk==='lyric_x'){next.lyric_auto_layout=false;const auto=document.querySelector('[data-video="lyric_auto_layout"]');if(auto)auto.checked=false;}if(vk==='aspect')Object.assign(next,{cover_x:null,cover_y:null});if(vk==='aspect'&&next.lyric_auto_layout){const preset=P.lyricPreset(value);Object.assign(next,{lyric_y:preset.lyric_y,neighbors:preset.neighbors,lyric_highlight:preset.lyric_highlight});}if(vk==='aspect'&&value!=='9:16'&&next.lyric_layout==='reels'){next.lyric_layout='default';Object.assign(next,P.placement(value));}if(vk==='lyric_layout')Object.assign(next,P.placement(next.aspect,value));}videoDrafts[selected+':'+videoKind]=P.adaptProfile(next,videoKind);if(['captions','lyric_layout','background','aspect','resolution','cover_ratio','lyric_auto_layout','lyric_highlight','title_band','subtitle_band'].includes(vk))render();else{const l=e.target.closest('label');if(l&&/(_highlight|_band)_opacity$/.test(vk))l.firstChild.textContent=`음영 불투명도 · ${value}%`;if(l&&/(_highlight|_band)_color$/.test(vk))l.firstChild.textContent='음영 색';if(/^(font|title|subtitle)_color$/.test(vk)){const band=e.target.closest('.style-fields')?.parentElement?.querySelector('.band-fields input[type=color]');if(band&&band.closest('label').firstChild.textContent.includes('보색 자동'))band.value=complement(value);}drawVideoPreview();}return;}
  const key=e.target.dataset.setting;if(!key)return;
  const value=e.target.tagName==='SELECT'?e.target.value:Number(e.target.value);setSetting(key,value);
  const out=$('out-'+key);if(out)out.textContent=Number(value).toLocaleString('en-US',{maximumFractionDigits:1})+e.target.dataset.unit;
  drawSpectrum(current(),settings());
});
document.addEventListener('change',e=>{if(e.target.dataset.design){saveDesign(e.target.dataset.designTarget,e.target.dataset.design).catch(error=>notify(error.message));return;}if(e.target.id==='playlistKind'){P.combineKind.value=e.target.value;rememberPlaylist();render();}if(e.target.dataset.video&&badNumber(e.target)){const {min,max}=e.target,old=videoSettings()[e.target.dataset.video];e.target.value=old==null?'':+Number(old).toFixed(2);notify(`${min}~${max} 사이의 숫자를 넣어 주세요. 이전 값으로 되돌렸습니다.`);}else if(e.target.dataset.video==='lyric_y'&&P.isLyric(videoKind))e.target.value=videoSettings().lyric_y;if(e.target.id==='selectAll'){const on=e.target.checked;batchBoxes().forEach(c=>c.checked=on&&(c.checked||unfinished(c)));if(on&&!batchBoxes().some(unfinished))notify('모두 완성한 곡입니다. 다시 만들 곡은 하나씩 골라 주세요.');}if(e.target.id==='selectAll'||e.target.dataset.selectTrack)drawBatch();if(e.target.id==='playlistAll')document.querySelectorAll('[data-playlist-track]:not(:disabled)').forEach(c=>c.checked=e.target.checked);if(e.target.id==='playlistAll')setPicked(e.target.checked?[...playlistForm.picked,...[...document.querySelectorAll('[data-playlist-track]:not(:disabled)')].map(c=>c.dataset.playlistTrack).filter(id=>!playlistForm.picked.includes(id))]:[]);if(e.target.dataset.playlistTrack){const id=e.target.dataset.playlistTrack;setPicked(e.target.checked?[...playlistForm.picked.filter(x=>x!==id),id]:playlistForm.picked.filter(x=>x!==id));}if(['playlistName','playlistLoops','playlistFade'].includes(e.target.id))drawPicked();if(e.target.id==='mobileTrack'&&e.target.value)selectTrack(e.target.value).catch(err=>notify(err.message));});
$('assetUpload').onchange=async e=>{const file=e.target.files[0];if(!file)return;await uploadAsset(assetTrack,assetKind,file);e.target.value='';};
async function uploadAsset(uploadTrack,uploadKind,file){try{const form=new FormData();form.append('file',file);form.append('kind',uploadKind);await api(`/tracks/${uploadTrack}/asset`,{method:'POST',body:form});if(uploadKind==='reference_file'){const values={...(drafts[uploadTrack]||state.tracks[uploadTrack].settings),reference:'custom',style:'reference'};drafts[uploadTrack]=values;await saveSettings(uploadTrack);}await refresh();if(!['reference_file','ai_reference'].includes(uploadKind)&&await editCover(uploadTrack,uploadKind))await refresh();notify('파일을 등록했습니다.');}catch(error){notify(error.message);}}
// 영상 설정의 이미지 칸: 파일을 끌어 놓거나, 칸 위에 마우스를 올리고(또는 칸의 버튼을 누른 뒤) Ctrl+V로 붙여 넣는다
let hoverAsset=null;
function assetTarget(el){if(view!=='studio'||step!=='video'||!current())return null;const box=el?.closest?.('.video-asset,.ai-reference,[data-asset]');if(!box)return null;const btn=box.matches('[data-asset]')?box:box.querySelector('[data-asset]'),kind=btn?.dataset.asset;return kind&&kind!=='reference_file'?{box:box.closest('.video-asset,.ai-reference')||box,kind}:null;}
const imageFile=files=>[...files].find(f=>/^image\/(png|jpeg|webp)$/.test(f.type));
async function dropAsset(target,file){if(!file)throw new Error('PNG · JPG · WEBP 이미지만 넣을 수 있습니다.');await saveVideo();await uploadAsset(selected,target.kind,file);}
const clearAssetDrop=()=>document.querySelectorAll('.asset-drop').forEach(x=>x.classList.remove('asset-drop'));
document.addEventListener('mouseover',e=>{hoverAsset=assetTarget(e.target);});
document.addEventListener('paste',async e=>{if(e.target.closest?.('input,textarea,[contenteditable]'))return;const target=hoverAsset||assetTarget(document.activeElement);if(!target)return;const file=imageFile([...(e.clipboardData?.items||[])].filter(i=>i.kind==='file').map(i=>i.getAsFile()).filter(Boolean));if(!file)return;e.preventDefault();try{await dropAsset(target,file);}catch(error){notify(error.message);}});
// 참고 이미지 창 안에서 놓은 파일은 그 창이 처리한다(음원 추가로 넘기지 않음).
const inRefDialog=e=>!!e.target?.closest?.('dialog.mv-refs-dialog');
document.addEventListener('dragover',e=>{if(e.dataTransfer.types.includes('Files')){e.preventDefault();const target=assetTarget(e.target);clearAssetDrop();if(target){target.box.classList.add('asset-drop');return;}if(!inRefDialog(e))$('dropzone')?.classList.add('dragover');}});
document.addEventListener('dragleave',()=>{$('dropzone')?.classList.remove('dragover');clearAssetDrop();});
document.addEventListener('drop',async e=>{if(inRefDialog(e))return;const target=assetTarget(e.target);if(target&&e.dataTransfer.files.length){e.preventDefault();clearAssetDrop();$('dropzone')?.classList.remove('dragover');try{await dropAsset(target,imageFile(e.dataTransfer.files));}catch(error){notify(error.message);}return;}if(e.dataTransfer.files.length){e.preventDefault();$('dropzone')?.classList.remove('dragover');const files=[...e.dataTransfer.files].filter(f=>!f.type.startsWith('image/'));if(files.length)sunoImport.open({files});else notify('음원 파일을 놓아 주세요. 그림은 그림 칸 위에 놓으면 들어갑니다.');}});
window.addEventListener('resize',()=>{drawCharts();});
// 좁은 화면(문서 스크롤)에서 위에 붙는 칸들이 위쪽 막대(줄바꿈으로 높이가 바뀜) 아래에 붙게
new ResizeObserver(()=>document.documentElement.style.setProperty('--sticky-top',document.querySelector('.topbar').offsetHeight+'px')).observe(document.querySelector('.topbar'));
// '나의 스튜디오'를 누르면 나오는 메뉴: 외부망 접속이면 로그아웃, 이 PC·내부망이면 외부 접속 비밀번호 설정
let accessLink='';
actions['studio-menu']=()=>openDialog(`<h2>나의 스튜디오</h2><div class="menu-list"><button class="btn wide" data-action="legacy">기존 Studio 보관함 불러오기</button>${accessLink}</div>`);
fetch('/api/auth/status',{cache:'no-store'}).then(r=>r.json()).then(s=>{
  accessLink=s.required?'<button class="btn wide" data-action="logout">로그아웃 · 외부 접속</button>':`<a class="btn wide" href="/login">외부 접속 비밀번호 ${s.enabled?'변경':'설정'}</a>`;
}).catch(()=>{});
actions.logout=async()=>{await api('/auth/logout',{method:'POST'});location.href='/login';};
initPlayer(()=>{},notify);readRoute();await refresh(true);
// 다른 탭을 보는 동안은 쉬고, 돌아오면 바로 받는다
setInterval(()=>{if(!document.hidden)refresh();},1500);
document.addEventListener('visibilitychange',()=>{
  if(!document.hidden)refresh();
  // 앱을 바꾸거나 탭을 닫을 때도 '떠나면 저장'(아이패드는 닫기 전 경고를 지원하지 않는다)
  else if(current()&&view==='studio'&&step==='video'&&unsavedVideo(selected+':'+videoKind))saveVideo().catch(()=>{});
});
const unsavedVideo=k=>{const [id,kind]=k.split(':'),t=state.tracks[id];return !!(t&&videoDrafts[k])&&JSON.stringify(videoDrafts[k])!==JSON.stringify(P.getProfile(t,kind));};
const unsavedUpload=id=>{const t=state.tracks[id],d=JSON.stringify(uploadDrafts[id]);return !!t&&d!==JSON.stringify(t.upload_text)&&d!==JSON.stringify(P.uploadTemplate(t,uploadDrafts[id].platform));};
window.addEventListener('beforeunload',e=>{if(Object.keys(videoDrafts).some(unsavedVideo)||Object.keys(uploadDrafts).some(unsavedUpload))e.preventDefault();});
// 미리보기 크게 보기: 미리보기 화면을 누르면 큰 창으로 보여 준다(←·→로 가사를 바꾸면 함께 바뀐다).
document.addEventListener('click',e=>{
  const source=e.target.closest?.('#imagePreview');if(!source||source.dataset.state==='loading'&&!source.width)return;
  let box=document.getElementById('previewZoom');
  if(!box){
    document.body.insertAdjacentHTML('beforeend','<dialog id="previewZoom" class="preview-zoom" aria-label="미리보기 크게 보기"><button class="preview-zoom-close" data-zoom-close aria-label="닫기">×</button><div class="preview-zoom-stage"><button class="preview-zoom-nav prev" data-zoom-step="-1" aria-label="이전 가사">‹</button><canvas></canvas><button class="preview-zoom-nav next" data-zoom-step="1" aria-label="다음 가사">›</button></div><p class="preview-zoom-info"></p></dialog>');
    box=document.getElementById('previewZoom');
    const view0=()=>box.querySelector('canvas');const step=d=>{const s=document.getElementById('previewLyric');if(!s||s.disabled)return;const i=s.selectedIndex+d;if(i<0||i>=s.options.length)return;s.selectedIndex=i;s.dispatchEvent(new Event('input',{bubbles:true}));};
    box.addEventListener('click',ev=>{if(ev.target===box||ev.target===view0()||ev.target.closest('[data-zoom-close]'))box.close();const b=ev.target.closest('[data-zoom-step]');if(b)step(Number(b.dataset.zoomStep));});
    box.addEventListener('keydown',ev=>{if(ev.key==='ArrowLeft'||ev.key==='ArrowRight'){ev.preventDefault();step(ev.key==='ArrowLeft'?-1:1);}});
  }
  const view=box.querySelector('canvas'),info=box.querySelector('.preview-zoom-info');
  // 열려 있는 동안 원래 미리보기를 계속 옮겨 그린다(설정·가사가 바뀌어도 그대로 따라옴)
  const copy=()=>{if(!box.open)return;const c=document.getElementById('imagePreview');if(c&&c.width){if(view.width!==c.width||view.height!==c.height){view.width=c.width;view.height=c.height;}view.getContext('2d').drawImage(c,0,0);const s=document.getElementById('previewLyric');info.textContent=s&&!s.disabled&&s.selectedIndex>=0?`${s.options[s.selectedIndex].textContent}  ·  ←·→ 가사 바꾸기, Esc 닫기`:'Esc 닫기';}requestAnimationFrame(copy);};
  box.showModal();copy();
});

// 쇼츠·플레이리스트·리릭 AI 이미지의 참고 이미지 창: 베이스(배경·구도 1장) · 소품 · 사람 — i2MV 컷 참고 이미지와 같은 방식
let designRefBox=null,designRefKind='base',designRefName='';
const REF_WORD={base:'베이스',prop:'소품',person:'사람'};
function refreshDesignRefs(){if(designRefBox?.open)showDesignRefs();}
function openDesignRefs(target){
  if(!designRefBox||!designRefBox.isConnected){
    designRefBox=document.createElement('dialog');designRefBox.className='mv-refs-dialog';designRefBox.tabIndex=-1;document.body.append(designRefBox);
    designRefBox.addEventListener('close',()=>{designRefBox.innerHTML='';});
    const box=designRefBox;
    const upload=async file=>{const target=box.dataset.target,kind=designRefKind,name=designRefName.trim();if(!file)return;if(!/^image\/(png|jpeg|webp)$/.test(file.type)){notify('PNG, JPG, WebP 이미지만 등록할 수 있습니다.');return;}
      if(kind!=='base'&&!name){notify(`${REF_WORD[kind]} 이름을 먼저 적어 주세요.`);return;}
      try{const form=new FormData();form.append('file',file);
        if(kind==='base'){notify('베이스 그림을 올리고 있습니다.');adopt(await api(`/tracks/${selected}/ai-design/${target}/base`,{method:'POST',body:form}));notify('베이스를 등록했습니다. 그리면 이 그림의 구도를 바탕으로 고쳐 그립니다.');}
        else{notify(`‘${name}’을(를) 등록하고 있습니다.`);form.append('name',name);form.append('kind',kind);const item=await api('/characters',{method:'POST',body:form});designRefName='';
          const now=P.designOf(current(),target).characters;adopt(await api(`/tracks/${selected}/ai-design/${target}`,{method:'PATCH',body:JSON.stringify({characters:[...new Set([...now,item.id])]})}));await refresh();notify(`‘${name}’을(를) 등록하고 이 그림에 넣었습니다.`);}
        refreshAiDialog();showDesignRefs();
      }catch(error){notify(error.message);}};
    box.ondragover=event=>{if(!event.dataTransfer?.types.includes('Files'))return;event.preventDefault();box.querySelector('[data-ref-drop-zone]')?.classList.add('on');};
    box.ondragleave=event=>{if(!box.contains(event.relatedTarget))box.querySelector('[data-ref-drop-zone]')?.classList.remove('on');};
    box.ondrop=event=>{event.preventDefault();box.querySelector('[data-ref-drop-zone]')?.classList.remove('on');upload(event.dataTransfer.files[0]);};
    box.onpaste=event=>{if(event.target.matches?.('input,textarea')&&!event.clipboardData?.files.length)return;const file=[...(event.clipboardData?.files||[])].find(f=>f.type.startsWith('image/'));if(file){event.preventDefault();upload(new File([file],file.name||'clipboard.png',{type:file.type}));}else if(!event.target.matches?.('input,textarea'))notify('클립보드에 이미지가 없습니다. 이미지를 복사한 뒤 붙여 넣어 주세요.');};
    box.oninput=event=>{if(event.target.hasAttribute('data-ref-name'))designRefName=event.target.value;};
    box.onclick=async event=>{if(event.target===box){const r=box.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)box.close();return;}
      const b=event.target.closest('button');if(!b||b.disabled)return;event.stopPropagation();const target=box.dataset.target;try{
        if(b.hasAttribute('data-ref-close'))box.close();
        else if(b.dataset.refKind){designRefKind=b.dataset.refKind;showDesignRefs();}
        else if(b.hasAttribute('data-ref-clear-base')){adopt(await api(`/tracks/${selected}/ai-design/${target}/base`,{method:'DELETE'}));refreshAiDialog();showDesignRefs();notify('베이스를 해제했습니다.');}
        else if(b.dataset.refToggle){const now=P.designOf(current(),target).characters,next=now.includes(b.dataset.refToggle)?now.filter(x=>x!==b.dataset.refToggle):[...now,b.dataset.refToggle];adopt(await api(`/tracks/${selected}/ai-design/${target}`,{method:'PATCH',body:JSON.stringify({characters:next})}));refreshAiDialog();showDesignRefs();notify(next.length>now.length?'이 그림에 넣었습니다. 그리면 반영됩니다.':'이 그림에서 뺐습니다.');}
        else if(b.dataset.refUpload){const kind=b.dataset.refUpload;if(kind!=='base'&&!designRefName.trim())throw new Error(`${REF_WORD[kind]} 이름을 먼저 적어 주세요.`);const input=box.querySelector('[data-ref-file]');input.onchange=()=>upload(input.files[0]);input.value='';input.click();}
      }catch(error){notify(error.message);}};
  }
  designRefBox.dataset.target=target;showDesignRefs();
}
function showDesignRefs(){
  const box=designRefBox,t=current();if(!box||!t)return;const target=box.dataset.target,d=P.designOf(t,target),kind=designRefKind,label=P.aiTargetLabel(videoKind,target);
  const tab=k=>`<button class="mv-ref-tab ${kind===k?'on':''}" data-ref-kind="${k}" aria-pressed="${kind===k}">${{base:'베이스 · 배경과 구도',prop:'소품',person:'사람'}[k]}</button>`;
  const castUrl=c=>`/api/characters/${c.id}/image?v=${encodeURIComponent(c.created||'')}`;
  let body='';
  if(kind==='base'){const url=d.base?`/api/tracks/${t.id}/ai-design/${target}/base?v=${encodeURIComponent(d.base)}`:'';
    body=`<div class="mv-ref-current">${url?`<img src="${url}" alt="베이스"><div><b>지금 베이스</b><button class="text-link quiet-link" data-ref-clear-base>해제</button></div>`:'<small>지금 베이스 없음</small>'}</div>`;}
  else{const lib=Object.values(state.characters||{}).filter(c=>(c.kind||'person')===kind),word=REF_WORD[kind];
    body=`<p class="hint">${kind==='person'?'이 그림에 나오는 사람입니다. 얼굴·머리·옷을 맞추고, 자세·각도·구도는 장면대로 그립니다. 정면·측면·뒷모습 설정표나 또렷한 사진이 좋습니다.':'이 그림에 나오는 소품입니다. 모양·색·재질을 맞추고, 놓이는 위치와 빛은 장면대로 그립니다. 배경이 단순한 사진이 좋습니다.'} i2MV에서 등록한 ${word}도 함께 보입니다.</p>
    <div class="row mv-cast-add"><input type="text" data-ref-name maxlength="40" value="${V.esc(designRefName)}" placeholder="${word} 이름 (예: ${kind==='person'?'제나':'빨간 우산'})"></div>
    <h4>등록한 ${word} · 눌러서 이 그림에 넣기/빼기 (최대 4개)</h4><div class="mv-ref-grid">${lib.length?lib.map(c=>`<button class="mv-ref-pick ${d.characters.includes(c.id)?'on':''}" data-ref-toggle="${c.id}" aria-pressed="${d.characters.includes(c.id)}"><img src="${castUrl(c)}" alt=""><span>${V.esc(c.name)}</span></button>`).join(''):`<small>아직 등록한 ${word}이 없습니다. 이름을 적고 새 이미지를 올려 등록하세요.</small>`}</div>`;}
  box.innerHTML=`<button class="mv-lb-close" data-ref-close aria-label="닫기">×</button><h2>${V.esc(label)} · 참고 이미지</h2><div class="mv-ref-tabs" role="group" aria-label="참고 이미지 종류">${tab('base')}${tab('prop')}${tab('person')}</div>${body}<input type="file" data-ref-file accept="image/png,image/jpeg,image/webp" hidden><div class="mv-ref-drop" data-ref-drop-zone><b>＋ ${REF_WORD[kind]} 이미지 등록</b><span>여기에 끌어다 놓기 · Ctrl+V 붙여넣기 · <button class="text-link" data-ref-upload="${kind}">파일 불러오기</button></span>${kind==='base'?'':'<small>이름을 먼저 적어 주세요</small>'}</div>`;
  if(!box.open)box.showModal();
  if(!box.contains(document.activeElement))box.focus({preventScroll:true});
}
