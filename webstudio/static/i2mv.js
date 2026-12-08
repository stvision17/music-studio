import {esc,time,media} from './views.js';
import {openFraming} from './framing.js';
import {overlayChecks} from './screen-overlay.js';
import {engineBar,engineInfo,engineNames,engineReady,activeEngine,stylePicker,styleLabel,firstStyle,styleGroupOf,videoActions} from './production.js';
const models=new Map();let generation=0;
async function request(url,options={}){const response=await fetch(url,{...options,headers:{'X-Studio-Request':'1',...(options.body&&!(options.body instanceof FormData)?{'Content-Type':'application/json'}:{}),...options.headers}});if(!response.ok){let e={};try{e=await response.json();}catch{}throw new Error(typeof e.detail==='string'?e.detail:'요청을 처리하지 못했습니다.');}return response.json();}
export function model(id){return models.get(id);}
// AI로 그린 이미지를 index번 가사 구간의 장면으로 넣는다(저장은 '설정 저장'에서).
export function assign(id,index,asset,url){
  const m=models.get(id);if(!m)throw new Error('i2MV 장면 정보를 불러온 뒤 다시 시도해 주세요.');
  const slot=m.data.slots[index];if(!slot)throw new Error('넣을 가사 구간을 골라 주세요.');
  m.data.assets[asset]=url;m.versions[slot.key]=(m.versions[slot.key]||0)+1;
  m.data.config.scenes[slot.key]={asset,start:{zoom:1,x:50,y:50},end:{zoom:1.25,x:50,y:50},effect:'zoom',framing_version:2};
  m.dirty=true;m.error='';
}
// 가사 번호(간주 제외) ↔ 구간 번호(간주 포함)
export function lyricIndex(id,slotIndex){const slots=models.get(id)?.data.slots||[];let n=-1;for(let i=0;i<=Math.min(slotIndex,slots.length-1);i++)if(!slots[i].gap&&!slots[i].cont)n++;return Math.max(0,n);}
function slotIndex(m,lyric){const slots=m.data.slots;if(m.pick!==undefined&&m.pickLyric===lyric&&slots[m.pick])return m.pick;let n=-1;for(let i=0;i<slots.length;i++)if(!slots[i].gap&&!slots[i].cont&&++n===lyric)return i;return slots.length-1;}
export function preview(track,index=0){const m=models.get(track.id);if(!m)return null;const slots=m.data.slots;index=slotIndex(m,index);let scene=null,leading=false;for(let i=0;i<=Math.min(index,slots.length-1);i++){if(m.data.config.scenes[slots[i].key])scene=m.data.config.scenes[slots[i].key];}const cover=track.album_cover?'album_cover':track.image?'image':track.playlist_image?'playlist_image':null;if(!scene&&!cover){scene=slots.map(s=>m.data.config.scenes[s.key]).find(Boolean);leading=!!scene;}if(!scene)return cover?{url:media(track,cover),frame:{zoom:1,x:50,y:50}}:null;return {url:m.data.assets[scene.asset],fullStart:leading||scene.effect==='zoom',frame:scene.start,end:scene.effect==='zoom'?scene.end:scene.start,progress:leading?0:m.progress||0};}
// 저장할 때 화면이 마지막으로 받아 본 서버 장면(base)을 함께 보내, 그사이 서버가 배치한 AI 컷을 덮어쓰지 않게 한다.
export async function save(id){const m=models.get(id);if(!m)return;const task=(m.saving||Promise.resolve()).catch(()=>{}).then(async()=>{let pending;do{pending=m.pending;await pending;}while(pending!==m.pending);if(!m.dirty)return;if(m.data.config.revision!==m.data.revision)throw new Error('가사 변경 후 장면 구간을 먼저 동기화해 주세요.');const snapshot=JSON.stringify(m.data.config),base=m.base?(JSON.parse(m.base).scenes||{}):{};await request(`/api/tracks/${id}/i2mv`,{method:'PUT',body:JSON.stringify({...m.data.config,base})});if(JSON.stringify(m.data.config)===snapshot)m.dirty=false;});m.saving=task;await task;}

// 서버(AI 컷 생성)가 바꾼 장면을 받아온다. 화면에서 고치는 중인 다른 구간은 그대로 둔다.
function syncFromServer(m,track){
  const server=track.i2mv?JSON.stringify(track.i2mv):null;
  for(const key of Object.keys(track.i2mv_assets||{}))m.data.assets[key]||=`/api/tracks/${track.id}/i2mv/images/${key}`;
  if(!server||server===m.base)return;
  const latest=JSON.parse(server),base=m.base?JSON.parse(m.base):{scenes:{}};
  if(!m.dirty)m.data.config=latest;
  else for(const key of new Set([...Object.keys(base.scenes||{}),...Object.keys(latest.scenes||{})])){
    if(JSON.stringify(base.scenes?.[key])===JSON.stringify(latest.scenes?.[key]))continue;
    if(latest.scenes[key])m.data.config.scenes[key]=latest.scenes[key];else delete m.data.config.scenes[key];
  }
  m.base=server;
}

// ---------- AI 장면 전환 추천: 컷마다 완전히 다른 장면, 컷 사이는 색·빛·형태·감정으로 잇는다 ----------
const STATUS={planned:'그리기 전',generating:'그리는 중',review:'검토 대기',approved:'승인',failed:'실패'};
const ASPECTS={'16:9':'16:9 · 가로','9:16':'9:16 · 세로','1:1':'1:1 · 정사각'};
const pending=c=>['planned','failed','review'].includes(c.status);
const num=n=>String(n).padStart(2,'0');
// 접고 펼친 상태는 화면을 다시 그려도 그대로 둔다.
const openAttr=(m,key,fallback=false)=>(m.open[key]??fallback)?'open':'';
// C1 · 승인된 컷은 한 줄로 접는다(그림이 구간에 놓여 있을 때만). 컷마다 펼침 기록이 우선이고, 없으면 전체 '펼치기' 설정을 따른다.
const foldable=cut=>cut.status==='approved'&&!!cut.current;
const isFolded=(m,cut)=>foldable(cut)&&!((m.unfold||={})[cut.id]??!!m.showApproved);
function planForm(track,m,o,plan,p={}){
  const v=k=>m.inputs[k]??plan?.[k],busy=o.activeKinds.length>0,planning=o.activeKinds.includes('i2mv_plan');
  const style=v('style')||'watercolor',focus=v('focus')||'scene',useRef=v('use_reference')??true,engine=activeEngine(o.comfy),mode=v('mode')||'slide';
  // 순서: ① 영상 형태(비율·해상도) → ② 영상 방식 → ③ 컨셉 → ④ 화풍. 비율에 따라 그릴 수 있는 구도가 달라서 먼저 정한다.
  const aspect=p.aspect||'16:9',resolution=p.resolution||'fhd';
  const shape=`<div class="mv-plan-shape"><span class="mv-step">① 영상 형태</span><label class="select-field">비율<select data-video="aspect"><option value="16:9" ${aspect==='16:9'?'selected':''}>16:9 · 가로</option><option value="9:16" ${aspect==='9:16'?'selected':''}>9:16 · 세로</option></select></label><label class="select-field">출력 해상도<select data-video="resolution"><option value="fhd" ${resolution==='fhd'?'selected':''}>Full HD · 1080p</option><option value="hd" ${resolution==='hd'?'selected':''}>HD · 720p</option></select></label><small class="hint">${aspect==='9:16'?'세로 화면: 골목·계단·창·높은 하늘처럼 위아래로 긴 구도, 한 화면에 인물 1~2명.':'가로 화면: 넓은 풍경, 여럿이 나란히 선 장면, 좌우로 펼쳐지는 구도.'} 스토리·장면 설명·그림이 이 비율에 맞춰 만들어집니다.${plan&&plan.aspect&&plan.aspect!==aspect?` <b class="mv-stale">지금 추천은 ${esc(plan.aspect)}로 받았습니다. 다시 추천받아야 장면 구도가 맞습니다.</b>`:''}</small></div>`;
  return `<div class="mv-plan-form">${shape}
  <div class="mv-plan-mode" role="group" aria-label="영상 방식"><span class="mv-step">② 영상 방식</span><label class="mv-check"><input type="radio" name="plan-mode" data-plan-input="mode" value="slide" ${mode==='slide'?'checked':''}> <b>i2MV · 슬라이드</b> <small>컷 8~16개 · 그림을 천천히 확대 · 빠르게 완성</small></label><label class="mv-check"><input type="radio" name="plan-mode" data-plan-input="mode" value="ai" ${mode==='ai'?'checked':''}> <b>AI 영상</b> <small>컷마다 3~7.5초 · 가사 줄에 맞춰 나눔 · 그림이 실제로 움직임(LTX) · 오래 걸림</small></label></div>
  <div class="mv-step">③ 컨셉</div><label class="select-field">곡 컨셉 · 이야기 (인물 · 무대 · 일어나는 일 · 결말)<textarea data-plan-input="concept" rows="3" maxlength="2000" placeholder="예: 바닷가 마을에서 보낸 첫사랑의 여름. 비 온 뒤의 골목, 노을 진 방파제, 빈 버스 정류장처럼 장소가 바뀌며 기억이 흐려진다">${esc(v('concept')||'')}</textarea></label>
  <div class="mv-step">④ 화풍</div>
  <div class="mv-plan-options"><label class="mv-check"><input type="checkbox" data-plan-input="use_reference" ${useRef?'checked':''}> 참고 이미지를 화풍 기준으로 사용 <small>${track.ai_reference?'· 등록됨':'· 없음'}</small></label><button class="text-link" data-asset="ai_reference">참고 이미지 ${track.ai_reference?'변경':'등록'}</button></div>
  <div class="spaced">${stylePicker(o.ai||{},track,{style,focus,useReference:useRef},'plan')}</div>
  ${plan?'':`<div class="spaced">${engineBar(o.comfy,o.drawing)}</div><p class="hint engine-note ${engine||''}">${engine?esc(engineInfo(o.ai||{},engine,true)):''} 장면 전환 추천은 어느 엔진이든 Claude가 만듭니다.</p>`}
  <div class="row spaced"><button class="btn primary" data-plan-make ${busy?'disabled':''}>${planning?'추천 만드는 중…':plan?'이 컨셉으로 다시 추천':'✧ AI 장면 전환 추천받기'}</button>${plan?'<button class="text-link" data-plan-settings>컨셉·화풍만 저장</button>':''}</div>
  <p class="hint">Claude가 두 단계로 씬을 구성합니다(2~5분). ① 가사와 컨셉을 읽고 스토리(인물·무대·막별 사건)를 짭니다. ② 그 스토리를 가사 흐름에 맞춰 씬으로 배분하고, 컷마다 이야기·가사·장면 설명을 씁니다. 컨셉에 일어날 일과 결말을 적을수록 스토리가 정확해집니다. 추천 뒤에 컷을 더하거나 지울 수 있습니다.${plan?' 다시 추천받으면 컷 정보를 새로 쓰고, 이미 배치한 그림은 구간에 그대로 남습니다.':''}</p></div>`;
}
// 1단계에서 Claude가 짠 스토리: 한 줄 요약 · 이야기 · 인물(보이는 방식) · 막과 가사 구간
function storyPanel(plan,m){
  const s=plan.story;if(!s)return '';
  const people=(s.characters||[]).map(c=>`<li><b>${esc(c.name)}</b> · ${esc(c.role_ko||'')}<small>${esc(c.look_ko||'')}${c.shown_ko?` · 보이는 방식: ${esc(c.shown_ko)}`:''}</small></li>`).join('');
  const acts=(s.acts||[]).map(a=>`<li><b>${esc(a.title_ko||'')}</b> <small>구간 ${num(a.start+1)}~${num(a.end+1)}${a.emotion_ko?` · ${esc(a.emotion_ko)}`:''}</small><p>${esc(a.beat_ko||'')}</p></li>`).join('');
  return `<details class="mv-story" data-open-key="story" ${openAttr(m,'story')}><summary>스토리${s.logline_ko?` · ${esc(s.logline_ko)}`:''}</summary><p>${esc(s.story_ko||'')}</p>${s.setting_ko?`<small>무대 · ${esc(s.setting_ko)}</small>`:''}${people?`<h4>인물</h4><ul class="mv-story-people">${people}</ul>`:''}${acts?`<h4>막과 가사 구간</h4><ol class="mv-story-acts">${acts}</ol>`:''}${s.motifs_ko?`<small>상징·소품 · ${esc(s.motifs_ko)}</small>`:''}</details>`;
}
function planPanel(track,m,o,p){
  const plan=track.i2mv_plan,shape=ASPECTS[p.aspect]||esc(p.aspect||'');
  if(!plan)return `<section class="mv-plan"><div class="section-title"><div><h3>AI 장면 전환 추천</h3><small>컨셉을 알려 주면 장면이 바뀔 가사를 고르고, 컷마다 완전히 다른 장면과 프롬프트를 배치합니다.</small></div></div>${planForm(track,m,o,null,p)}</section>`;
  const cuts=plan.cuts,count=s=>cuts.filter(c=>c.status===s).length,busy=o.activeKinds.length>0,engine=activeEngine(o.comfy);
  const anchorUrl=plan.anchor&&m.data.assets[plan.anchor];
  const ref=plan.use_reference&&track.ai_reference?'올린 참고 이미지':anchorUrl?`<img class="mv-anchor" src="${esc(anchorUrl)}" alt="화풍 기준 컷"> 기준 컷의 화풍·색감만 따름 <button class="text-link" data-plan-anchor-clear>기준 해제</button>`:'아직 없음 · 첫 승인 컷(자동 생성은 처음 그린 컷)';
  const style=plan.style_ref?'참고 이미지의 화풍':`${esc(styleLabel(o.ai||{},plan.style))}${styleGroupOf(o.ai||{},plan.style)==='photo'?` · ${plan.focus==='person'?'인물 중심':'배경 중심'}`:''}`;
  return `<section class="mv-plan"><div class="section-title"><div><h3>장면 전환 추천 · ${cuts.length}컷</h3><small>승인 ${count('approved')} · 검토 대기 ${count('review')} · 그리기 전 ${count('planned')}${count('failed')?` · 실패 ${count('failed')}`:''}</small></div></div>
  ${plan.revision!==m.data.revision?'<div class="notice warning">장면 전환을 추천받은 뒤 가사가 바뀌었습니다. 위치가 맞지 않는 컷이 있으면 다시 추천받아 주세요.</div>':''}
  ${plan.aspect&&p.aspect&&plan.aspect!==p.aspect?`<div class="notice warning">추천은 ${esc(plan.aspect)} 화면으로 받았는데 지금 영상 형태는 ${esc(p.aspect)}입니다. 이제부터 그리는 컷은 ${esc(p.aspect)}로 그립니다. 이미 그린 컷은 다시 그려야 비율이 맞습니다.</div>`:''}
  ${storyPanel(plan,m)}
  <details class="mv-flow" data-open-key="flow" ${openAttr(m,'flow',!plan.story)}><summary>${plan.story?'씬 배분 흐름':'장면 전환 흐름'}</summary><p>${esc(plan.flow_ko||'')}</p>${plan.tone_ko?`<small>공통 색감·빛 · ${esc(plan.tone_ko)}</small>`:plan.look_ko?`<small>영상 톤 · ${esc(plan.look_ko)}</small>`:''}${plan.look_en&&!plan.tone_en?'<small class="warning-text">이전 방식(인물·소품을 이어 그리는 계획)으로 만든 추천입니다. 다시 추천받으면 장면 전환 방식으로 바뀝니다.</small>':''}</details>
  <div class="mv-engine">${engineBar(o.comfy,o.drawing)}${engine?`<p class="hint engine-note ${engine}">${esc(engineInfo(o.ai||{},engine,true))}</p>`:''}</div>
  <div class="mv-facts"><span>영상 방식 · ${plan.mode==='ai'?'AI 영상 (컷 3~7.5초)':'i2MV 슬라이드'}</span><span>화풍 · ${style}</span><span>화풍 기준 · ${ref}</span><span>영상 형태 · ${shape}</span></div>
  ${castPanel(o)}
  <details class="mv-howto" data-open-key="howto" ${openAttr(m,'howto')}><summary>사용 방법</summary><ol class="mv-modes"><li><b>한 컷씩</b> 컷에서 ‘이 컷 그리기’ → 검토 → 승인, 또는 수정 요청을 적고 다시 그리기</li><li><b>자동</b> 아래 막대의 ‘자동으로 그리기’ — 그림이 없는 컷을 순서대로 그려 검토 대기로 놓습니다</li><li><b>빠른 검토</b> 컷 그림을 누르면 크게 보입니다. ← → 로 컷을 넘기고 A 키(또는 ✓ 승인)로 승인합니다</li><li><b>되돌리기</b> 한 컷을 여러 번 그렸으면 그림 아래 작은 그림을 눌러 이전 그림으로 바꿉니다</li></ol></details>
  <details class="mv-replan" data-open-key="replan" ${openAttr(m,'replan')}><summary>영상 형태 · 방식 · 컨셉 · 화풍 고치기 / 다시 추천</summary>${planForm(track,m,o,plan,p)}<div class="row spaced"><button class="text-link quiet-link" data-plan-reset ${busy?'disabled':''}>추천 지우고 처음부터</button><small class="hint">컷 정보와 추천이 배치한 장면을 지웁니다. 그린 그림 파일은 남습니다.</small></div></details></section>`;
}
// 등장 인물(스튜디오 전체): 설정표나 사진을 등록하고, 컷에서 고르면 얼굴·머리·옷을 맞춰 그린다.
const castUrl=c=>`/api/characters/${c.id}/image?v=${encodeURIComponent(c.created||'')}`;
const KIND_KO={base:'베이스',prop:'소품',person:'사람'};
function castPanel(o){const list=Object.values(o.characters||{});if(!list.length)return '';
  return `<div class="mv-cast"><div class="mv-cast-head"><b>등록한 참고 이미지 · 사람·소품</b><small>여러 곡에서 함께 씁니다. 컷의 ‘＋ 참고 이미지’에서 등록하고 고릅니다.</small></div>
  <div class="mv-cast-list">${list.map(c=>`<div class="mv-cast-item"><img src="${castUrl(c)}" alt="${esc(c.name)}"><span><small>${KIND_KO[c.kind||'person']}</small> ${esc(c.name)}</span><button class="text-link quiet-link" data-cast-remove="${c.id}" aria-label="${esc(c.name)} 등록 삭제">삭제</button></div>`).join('')}</div></div>`;}
// ---------- 컷의 참고 이미지 창: 종류(베이스 · 소품 · 사람)를 고르고 등록하거나 고른다 ----------
let refBox=null;
function refDialog(){if(!refBox||!refBox.isConnected){refBox=document.createElement('dialog');refBox.className='mv-refs-dialog';refBox.tabIndex=-1;document.body.append(refBox);refBox.addEventListener('close',()=>{refBox.innerHTML='';refBox.dataset.cut='';});}return refBox;}
function showRefs(m,o,track,cutId){
  const plan=track.i2mv_plan,cuts=plan?.cuts||[],i=cuts.findIndex(c=>c.id===cutId);if(i<0){refBox?.open&&refBox.close();return;}
  const cut=cuts[i],kind=m.refKind||'base',chosen=cut.characters||[],d=refDialog();d.dataset.cut=cut.id;
  const tab=k=>`<button class="mv-ref-tab ${kind===k?'on':''}" data-ref-kind="${k}" aria-pressed="${kind===k}">${{base:'베이스 · 배경과 구도',prop:'소품',person:'사람'}[k]}</button>`;
  let body='';
  if(kind==='base'){
    const baseUrl=cut.base&&m.data.assets[cut.base],approved=cuts.filter(c=>c.status==='approved'&&c.current&&m.data.assets[c.current]);
    body=`<p class="hint">배경과 구도의 바탕이 되는 그림입니다(컷마다 1장). 다시 그리면 이 그림의 구도·배치를 유지하며 장면 설명에 맞게 고칩니다.</p>
    <div class="mv-ref-current">${baseUrl?`<img src="${esc(baseUrl)}" alt="베이스"><div><b>지금 베이스</b><button class="text-link quiet-link" data-ref-clear-base>해제</button></div>`:'<small>지금 베이스 없음</small>'}</div>
    <h4>승인된 컷에서 가져오기</h4><div class="mv-ref-grid">${approved.length?approved.map(c=>{const n=cuts.indexOf(c)+1;return `<button class="mv-ref-pick ${c.current===cut.base?'on':''}" data-ref-base="${c.current}"><img src="${esc(m.data.assets[c.current])}" alt=""><span>CUT ${num(n)}</span></button>`;}).join(''):'<small>아직 승인된 컷이 없습니다.</small>'}</div>`;
  }else{
    const lib=Object.values(o.characters||{}).filter(c=>(c.kind||'person')===kind),word=KIND_KO[kind];
    body=`<p class="hint">${kind==='person'?'이 컷에 나오는 사람입니다. 얼굴·머리·옷을 맞추고, 자세·각도·구도는 장면대로 그립니다. 정면·측면·뒷모습 설정표나 또렷한 사진이 좋습니다.':'이 컷에 나오는 소품입니다. 모양·색·재질을 맞추고, 놓이는 위치와 빛은 장면대로 그립니다. 배경이 단순한 사진이 좋습니다.'}</p>
    <div class="row mv-cast-add"><input type="text" data-ref-name maxlength="40" value="${esc(m.refName||'')}" placeholder="${word} 이름 (예: ${kind==='person'?'제나':'빨간 우산'})"></div>
    <h4>등록한 ${word} · 눌러서 이 컷에 넣기/빼기</h4><div class="mv-ref-grid">${lib.length?lib.map(c=>`<button class="mv-ref-pick ${chosen.includes(c.id)?'on':''}" data-ref-toggle="${c.id}" aria-pressed="${chosen.includes(c.id)}"><img src="${castUrl(c)}" alt=""><span>${esc(c.name)}</span></button>`).join(''):`<small>아직 등록한 ${word}${kind==='person'?'이':'이'} 없습니다. 이름을 적고 새 이미지를 올려 등록하세요.</small>`}</div>`;
  }
  d.innerHTML=`<button class="mv-lb-close" data-ref-close aria-label="닫기">×</button><h2>CUT ${num(i+1)} · 참고 이미지</h2><div class="mv-ref-tabs" role="group" aria-label="참고 이미지 종류">${tab('base')}${tab('prop')}${tab('person')}</div>${body}<input type="file" data-ref-file accept="image/png,image/jpeg,image/webp" hidden><div class="mv-ref-drop" data-ref-drop-zone><b>＋ ${KIND_KO[kind]} 이미지 등록</b><span>여기에 끌어다 놓기 · Ctrl+V 붙여넣기 · <button class="text-link" data-ref-upload="${kind}">파일 불러오기</button></span>${kind==='base'?'':'<small>이름을 먼저 적어 주세요</small>'}</div><p class="hint spaced">참고 이미지를 바꾼 뒤 컷에서 ‘다시 그리기’를 누르면 반영됩니다. 곡 전체의 화풍 참고는 화풍(색감·질감·빛)만 따릅니다.</p>`;
  if(!d.open)d.showModal();
  // 내용을 바꾸면 눌렀던 버튼이 사라져 포커스가 창 밖으로 나가므로, 붙여넣기(Ctrl+V)가 계속 되게 창에 포커스를 둔다.
  if(!d.contains(document.activeElement))d.focus({preventScroll:true});
}
// 컷 목록을 내려가도 위에 붙어 있는 진행 막대: 진행률 · 컷 이동 · 일괄 승인 · 자동 생성 · 돌려보기
function dock(track,m,o){
  const cuts=track.i2mv_plan.cuts,n=s=>cuts.filter(c=>c.status===s).length,kinds=o.activeKinds,busy=kinds.length>0;
  const approved=n('approved'),review=cuts.filter(c=>c.status==='review'&&c.current).length,todo=cuts.filter(c=>!c.current&&c.status!=='approved').length;
  const auto=kinds.includes('i2mv_auto'),drafting=kinds.includes('i2mv_draft'),engine=activeEngine(o.comfy),ready=engineReady(o.ai||{},engine),who=engine?engineNames[engine]:'엔진 전환 중';
  const live=cuts.findIndex(c=>c.status==='generating'),pct=cuts.length?Math.round(approved/cuts.length*100):0,draft=track.i2mv_draft,fresh=track.i2mv_draft_current;
  return `<div class="mv-dock" role="toolbar" aria-label="컷 검토"><div class="mv-dock-state"><div><b>승인 ${approved}/${cuts.length}</b><small>검토 대기 ${review}${todo?` · 그림 없음 ${todo}`:''}${n('failed')?` · 실패 ${n('failed')}`:''}</small></div><span class="mv-meter" aria-hidden="true"><i style="width:${pct}%"></i></span>${live>=0?`<span class="mv-live">● CUT ${num(live+1)} 그리는 중</span>`:drafting?'<span class="mv-live">● 돌려보기 인코딩 중</span>':''}</div>
  <div class="mv-dock-actions"><button class="btn small" data-plan-prev aria-label="앞의 검토할 컷">◀</button><button class="btn small" data-plan-next>다음 검토할 컷 ▶</button>${review?`<button class="btn small" data-plan-approve-all>✓ 검토 대기 ${review}컷 모두 승인</button>`:''}${auto?`<button class="btn small" data-plan-auto-stop>■ 자동 생성 중지</button>`:todo?`<button class="btn small primary engine-go ${engine||''}" data-plan-auto ${busy||!ready?'disabled':''}>▶ ${todo}컷 자동으로 그리기 · ${who}</button>`:''}${draft?`<button class="btn small" data-mv-play>▶ 돌려보기${fresh?'':' · 이전 구성'}</button>`:''}${!draft||!fresh?`<button class="btn small" data-mv-draft ${busy?'disabled':''}>${drafting?'인코딩 중…':draft?'↻ 다시 인코딩 · 720p':'전체 영상 인코딩 · 720p'}</button>`:''}${videoActions(track,true)}</div></div>`;
}
function cutBlock(m,o,cut,number,isFirst){
  const engine=activeEngine(o.comfy),busy=o.activeKinds.length>0||!engine,fb=m.inputs['fb:'+cut.id]??'',who=engine?engineNames[engine]:'엔진 전환 중';
  // 그림이 있는 컷의 장면 설명은 잠가 두고, '✎ 수정'을 누르면(=수정됨) 풀린다. 다시 그리면 프롬프트를 새로 쓰고 다시 잠긴다.
  const edited=!!(cut.current&&cut.spec_stale),locked=!!cut.current&&!cut.spec_stale&&cut.status!=='generating';
  const used=(cut.takes||[]).find(t=>t.asset===cut.current)?.engine,scene=m.inputs['scene:'+cut.id]??cut.scene_ko??'',spec=m.inputs['spec:'+cut.id]??cut.spec??'';
  const n=m.inputs['count:'+cut.id]||1,countSel=`<select class="mv-count" data-cut-count="${cut.id}" aria-label="한 번에 그릴 장 수" title="한 번에 여러 장을 그려 그린 그림에서 고릅니다" ${busy?'disabled':''}>${[1,2,3].map(k=>`<option value="${k}" ${k===n?'selected':''}>${k}장</option>`).join('')}</select>`;
  const actions=cut.status==='generating'?`<span class="hint mv-live">그리는 중…</span>`:!cut.current?`${countSel}<button class="btn small primary engine-go ${engine||''}" data-cut-draw="${cut.id}" ${busy?'disabled':''}>${who}로 ${cut.base?'베이스 바탕으로 ':''}이 컷 그리기</button>`:`${cut.status==='approved'?`<button class="btn small" data-cut-approve="${cut.id}" data-approved="0">승인 취소</button>`:`<button class="btn small primary" data-cut-approve="${cut.id}" data-approved="1">✓ 승인 · 다음 컷</button>`}<input type="text" class="mv-feedback" data-cut-feedback="${cut.id}" maxlength="800" placeholder="수정 요청 (선택) 예: 더 어둡게, 창을 왼쪽에" value="${esc(fb)}">${countSel}<button class="btn small engine-go-outline ${engine||''}" data-cut-draw="${cut.id}" ${busy?'disabled':''}>${who}로 ${cut.base?'베이스 바탕으로 ':edited?'바뀐 설명으로 ':''}다시 그리기</button>`;
  return `<div class="mv-cut ${cut.status}" id="cut-${cut.id}"><div class="mv-cut-head"><b>CUT ${num(number)}</b><span class="mv-badge ${cut.status}">${STATUS[cut.status]||cut.status}</span>${used?`<span class="engine-chip ${used}" title="이 그림을 그린 엔진입니다. 다시 그리기 버튼은 지금 켜진 엔진을 씁니다.">${engineNames[used]}로 그림</span>`:''}<small>${esc(cut.role_ko||'')}</small>${foldable(cut)?`<button class="text-link" data-cut-fold="${cut.id}">접기</button>`:''}${isFirst?'':`<button class="text-link quiet-link mv-cut-delete" data-cut-delete="${cut.id}" title="이 컷을 지우면 앞 컷의 장면이 이 구간까지 이어집니다">컷 삭제</button>`}</div>
  ${cut.lyric_ko?`<p class="mv-lyric-line">♪ ${esc(cut.lyric_ko)}</p>`:''}${cut.story_ko?`<p class="mv-story-line"><b>이야기</b> ${esc(cut.story_ko)}</p>`:''}
  ${cut.transition_ko?`<p class="mv-transition"><b>${isFirst?'▶ 시작':'↪ 전환'}</b> ${esc(cut.transition_ko)}</p>`:''}
  <div class="select-field mv-scene-field"><div class="mv-scene-head"><span>장면 설명</span>${locked?`<button class="text-link" data-cut-unlock="${cut.id}">✎ 수정</button>`:edited?'<b class="mv-stale">수정됨 · 다시 그릴 때 이 설명으로 프롬프트를 새로 씁니다</b>':''}</div><textarea data-cut-scene="${cut.id}" rows="3" maxlength="500" aria-label="장면 설명" ${locked?'readonly title="그린 그림의 설명입니다. 고치려면 ‘✎ 수정’을 누르세요."':''}>${esc(scene)}</textarea></div>
  <details class="mv-spec" data-open-key="spec:${cut.id}" ${openAttr(m,'spec:'+cut.id)}><summary>프롬프트 · 영어 명세${cut.spec?'':' (없음 · 그릴 때 장면 설명으로 작성)'}${cut.spec&&cut.spec_stale?' <b class="mv-stale">· 다음 그리기 때 장면 설명으로 새로 씁니다</b>':''}</summary><textarea data-cut-spec="${cut.id}" rows="9" maxlength="6000">${esc(spec)}</textarea><small>칸을 벗어나면 저장되고 다음 그리기부터 그대로 쓰입니다.</small></details>
  ${cut.error?`<p class="make-missing">⚠ ${esc(cut.error)}</p>`:''}
  <div class="row mv-cut-actions">${actions}</div></div>`;
}

// ---------- 크게 보기: 컷 그림을 넘겨 보며 승인하고, 돌려보기 영상도 여기서 재생한다 ----------
let box=null;
function overlay(){if(!box||!box.isConnected){box=document.createElement('dialog');box.className='mv-lightbox';box.tabIndex=-1;document.body.append(box);box.addEventListener('close',()=>{box.innerHTML='';box.dataset.cut='';});}return box;}
function playDraft(track){const d=overlay();d.dataset.cut='';d.innerHTML=`<button class="mv-lb-close" data-lb="close" aria-label="닫기">×</button><video controls autoplay src="${media(track,'i2mv_draft')}&c=${encodeURIComponent(track.i2mv_draft_created||'')}"></video><p class="hint spaced">${track.i2mv_draft_current?'✓ 지금 장면 구성과 같은 돌려보기입니다.':'⚠ 인코딩한 뒤 장면이나 설정이 바뀌었습니다. ‘다시 인코딩’을 누르면 반영됩니다.'} 720p 확인용이며 최종 파일은 파일 제작에서 만듭니다.</p>`;if(!d.open)d.showModal();}
function showCut(m,track,cutId){
  const cuts=track.i2mv_plan?.cuts||[],i=cuts.findIndex(c=>c.id===cutId);if(i<0){box?.open&&box.close();return;}
  const cut=cuts[i],index=m.data.slots.findIndex(s=>s.key===cut.start),slot=m.data.slots[index],scene=m.data.config.scenes[cut.start];
  const url=scene?m.data.assets[scene.asset]:cut.current&&m.data.assets[cut.current],used=(cut.takes||[]).find(t=>t.asset===cut.current)?.engine;
  const d=overlay();d.dataset.cut=cut.id;
  d.innerHTML=`<button class="mv-lb-close" data-lb="close" aria-label="닫기">×</button><div class="mv-lb-stage"><button class="mv-lb-nav prev" data-lb="prev" aria-label="이전 컷" ${i?'':'disabled'}>‹</button>${url?(document.querySelector('.mv-portrait')?`<span class="ov-frame ov-916"><img src="${esc(url)}" alt="CUT ${num(i+1)}"></span>`:`<img src="${esc(url)}" alt="CUT ${num(i+1)}">`):`<div class="mv-lb-empty">${cut.status==='generating'?'그리는 중입니다…':'아직 그림이 없습니다'}</div>`}<button class="mv-lb-nav next" data-lb="next" aria-label="다음 컷" ${i<cuts.length-1?'':'disabled'}>›</button></div>
  ${url&&document.querySelector('.mv-portrait')?`<div class="spaced">${overlayChecks(false)}</div>`:''}<div class="mv-lb-info"><div class="mv-cut-head"><b>CUT ${num(i+1)} / ${num(cuts.length)}</b><span class="mv-badge ${cut.status}">${STATUS[cut.status]||cut.status}</span>${used?`<span class="engine-chip ${used}" title="이 그림을 그린 엔진입니다. 다시 그리기 버튼은 지금 켜진 엔진을 씁니다.">${engineNames[used]}로 그림</span>`:''}<small>${esc(cut.role_ko||'')}</small></div>${slot?`<p class="mv-lb-lyric">${num(index+1)} · ${time(slot.start)} · ${slot.gap?`♪ 간주 ${Math.round(slot.end-slot.start)}초 · 가사 없음`:esc(slot.text)}</p>`:''}<p>${esc(cut.scene_ko||'')}</p></div>
  <div class="row mv-lb-actions">${cut.current&&cut.status!=='generating'?(cut.status==='approved'?'<button class="btn" data-lb="unapprove">승인 취소</button>':'<button class="btn primary" data-lb="approve">✓ 승인 · 다음 컷</button>'):''}<button class="btn" data-lb="goto">이 컷에서 고치기</button><small class="hint">← → 컷 이동 · A 승인 · Esc 닫기</small></div>`;
  if(!d.open)d.showModal();
  // 내용을 바꾸면 눌렀던 버튼이 사라져 포커스가 창 밖으로 나가므로, 키보드 이동이 계속되게 창에 포커스를 둔다.
  if(!d.contains(document.activeElement))d.focus({preventScroll:true});
}

export async function mount(track,p,{notify,onChange,onSelect,onJob=()=>{},onTrack=()=>{},saveAll=async()=>{},stopAuto=async()=>false,activeKinds=[],styles=null,ai=null,comfy=null,drawing=false,characters={},reload=async()=>{}}){
  const token=++generation,root=document.getElementById('i2mvEditor');if(!root)return;
  const o={activeKinds,styles,stopAuto,ai,comfy,drawing,characters};
  let m=models.get(track.id);
  try{
    if(!m){const data=await request(`/api/tracks/${track.id}/i2mv`);if(token!==generation||!root.isConnected)return;m={data,srt:track.srt,dirty:false,pending:Promise.resolve(),error:'',progress:0,versions:{},inputs:{},open:{},base:track.i2mv?JSON.stringify(track.i2mv):null};models.set(track.id,m);}
    else if(m.srt!==track.srt){const latest=await request(`/api/tracks/${track.id}/i2mv`);if(token!==generation||!root.isConnected)return;m.data={...latest,config:m.dirty?m.data.config:latest.config};m.srt=track.srt;m.base=track.i2mv?JSON.stringify(track.i2mv):null;}
    if(token!==generation||!root.isConnected)return;
    syncFromServer(m,track);
    const plan=track.i2mv_plan,cutAt=new Map((plan?.cuts||[]).map((c,i)=>[c.start,[c,i+1]]));
    const status=text=>{const el=root.querySelector('[data-mv-status]');if(el)el.textContent=text;};
    // 컷이 아닌 가사 줄(추천이 있을 때)은 작게 접고 이미지 불러오기를 막는다. '＋ 여기서 새 컷 시작'으로만 새 장면을 연다.
    const sceneControls=(index,scene,withEffect)=>scene?`${withEffect?`<label class="select-field mv-camera">화면 움직임<select data-mv-effect="${index}"><option value="none" ${scene.effect==='none'?'selected':''}>고정</option><option value="zoom" ${scene.effect==='zoom'?'selected':''}>점점 커지기 · 천천히 확대</option></select></label>`:''}<div class="row mv-scene-links">${scene.effect==='zoom'?`<small>시작: 전체 원본</small><button class="text-link" data-mv-frame="${index}" data-end="1">최종 확대 영역 지정</button>`:`<button class="text-link" data-mv-frame="${index}" data-end="0">이미지 구도 조정</button>`}<button class="text-link" data-mv-remove="${index}">배치 해제</button></div>`:'';
    const lineOf=(slot,index)=>slot.cont?`<div class="mv-line gap"><span class="mv-time">${num(index+1)} · ${time(slot.start)}–${time(slot.end)}</span><p><b>↳ 이어서</b> · 앞 ${slot.parent_gap?'간주':'가사 줄'}이 계속되는 구간 · AI 영상은 여기서 새 컷(다른 시점의 새 그림)을 시작할 수 있습니다</p></div>`:slot.gap?`<div class="mv-line gap"><span class="mv-time">${num(index+1)} · ${time(slot.start)}–${time(slot.end)}</span><p><b>♪ 간주 ${Math.round(slot.end-slot.start)}초</b> · 가사 없음 · 새 장면을 넣기 좋은 구간</p></div>`
      :`<div class="mv-line"><span class="mv-time">${num(index+1)} · ${time(slot.start)}–${time(slot.end)}</span><p>${esc(slot.text)}</p></div>`;
    // 목록에서 고른 구간을 미리보기에 보낸다(미리보기 번호는 가사 번호라 간주는 따로 기억한다)
    const select=index=>{m.pick=index;m.pickLyric=lyricIndex(track.id,index);onSelect(m.pickLyric);};
    // 컷 줄: 왼쪽은 그림(누르면 크게 보기)·그린 그림들·화면 움직임, 오른쪽은 가사·장면 설명·검토 버튼
    const cutRow=(slot,index,scene,cut,number)=>{
      const url=scene&&m.data.assets[scene.asset],effect=scene?.effect||cut.camera,unplaced=!scene&&cut.current&&m.data.assets[cut.current];
      if(url&&isFolded(m,cut))return `<article class="mv-scene cut-start folded ${m.focus===cut.id?'focused':''} ${slot.gap?'gap':''}" data-slot="${index}"><button class="mv-image" data-mv-view="${cut.id}" aria-label="CUT ${num(number)} 크게 보기"><img src="${esc(url)}" alt="CUT ${num(number)}" loading="lazy"></button><div class="mv-fold-body" id="cut-${cut.id}"><div class="mv-cut-head"><b>CUT ${num(number)}</b><span class="mv-badge approved">${STATUS.approved}</span><small>${num(index+1)} · ${time(slot.start)}–${time(slot.end)}</small><button class="text-link" data-cut-unfold="${cut.id}" aria-label="CUT ${num(number)} 펼치기">펼치기</button></div><p class="mv-fold-line">${slot.gap?`♪ 간주 ${Math.round(slot.end-slot.start)}초`:esc(slot.text||'')}${cut.scene_ko?` <span>${slot.gap||slot.text?'· ':''}${esc(cut.scene_ko)}</span>`:''}</p></div></article>`;
      const image=url?`<button class="mv-image" data-mv-view="${cut.id}" aria-label="CUT ${num(number)} 크게 보기"><img src="${esc(url)}" alt="CUT ${num(number)}"><span class="mv-zoom">⤢ 크게 보기</span></button>`
        :unplaced?`<button class="mv-image unplaced" data-take-cut="${cut.id}" data-take-asset="${cut.current}" aria-label="CUT ${num(number)} 그림 다시 배치"><img src="${esc(unplaced)}" alt=""><span class="mv-zoom">구간에서 빠진 그림 · 눌러서 다시 배치</span></button>`
        :`<button class="mv-image ${cut.status==='generating'?'busy':''}" data-mv-upload="${index}" aria-label="${index+1}번 구간 이미지 등록"><span>${cut.status==='generating'?'…':'＋'}<small>${cut.status==='generating'?'그리는 중':'아직 그림 없음 · 눌러서 내 이미지 올리기'}</small></span></button>`;
      const takes=(cut.takes||[]).length>1?`<div class="mv-takes"><small>그린 그림 ${cut.takes.length}장 · 눌러서 바꾸기</small><div>${cut.takes.map((t,i)=>{const on=t.asset===cut.current&&!!url;return `<button class="mv-take ${t.asset===cut.current?'current':''}" data-take-cut="${cut.id}" data-take-asset="${t.asset}" ${on?'disabled':''} title="${i+1}번째 그림 · ${engineNames[t.engine||'codex']}${t.feedback?' · 요청: '+esc(t.feedback):''}${on?' · 사용 중':' · 이 그림으로 바꾸기'}"><img src="${esc(m.data.assets[t.asset]||'')}" alt="${i+1}번째 그림"><span class="mv-take-engine ${t.engine||'codex'}">${(t.engine||'codex')==='comfy'?'Q':'C'}</span></button>`;}).join('')}</div></div>`:'';
      const motion=`<div class="mv-motion"><label class="select-field mv-camera">화면 움직임<select data-cut-camera="${cut.id}"><option value="zoom" ${effect==='zoom'?'selected':''}>점점 커지기 · 천천히 확대</option><option value="none" ${effect==='none'?'selected':''}>고정</option></select></label>${scene?`<button class="text-link" data-mv-frame="${index}" data-end="${effect==='zoom'?1:0}">${effect==='zoom'?'최종 확대 영역 지정':'이미지 구도 조정'}</button>`:''}</div>`;
      const links=scene?`<div class="row mv-scene-links"><button class="text-link" data-mv-upload="${index}">내 이미지로 바꾸기</button><button class="text-link" data-mv-remove="${index}">배치 해제</button></div>`:'';
      // 참고 이미지(베이스 · 소품 · 사람) 요약: 다시 그리면 이 그림들로 그린다. 바꾸기는 '＋ 참고 이미지' 창에서.
      const baseUrl=cut.base&&m.data.assets[cut.base],chosen=(cut.characters||[]).map(id=>(o.characters||{})[id]).filter(Boolean);
      const refsBox=`<div class="mv-refs ${baseUrl||chosen.length?'on':''}"><div class="mv-refs-head"><b>참고 이미지</b><button class="text-link" data-ref-open="${cut.id}">＋ 참고 이미지</button></div>${baseUrl||chosen.length?`<div class="mv-refs-list">${baseUrl?`<span class="mv-chip on"><img src="${esc(baseUrl)}" alt=""><small>베이스</small><button class="mv-chip-x" data-ref-drop-base="${cut.id}" aria-label="베이스 빼기">×</button></span>`:''}${chosen.map(c=>`<span class="mv-chip on"><img src="${castUrl(c)}" alt=""><small>${KIND_KO[c.kind||'person']}</small>${esc(c.name)}<button class="mv-chip-x" data-ref-drop="${cut.id}" data-char="${c.id}" aria-label="${esc(c.name)} 빼기">×</button></span>`).join('')}</div><small>다시 그리면 이 참고 이미지로 그립니다.</small>`:'<small>없음 · 배경·구도(베이스), 소품, 사람 그림을 넣으면 그 모습대로 그립니다</small>'}</div>`;
      return `<article class="mv-scene cut-start ${scene?'assigned':''} ${m.focus===cut.id?'focused':''} ${slot.gap?'gap':''}" data-slot="${index}"><div class="mv-media">${image}${takes}${motion}${links}${refsBox}</div><div class="mv-scene-body">${lineOf(slot,index)}${cutBlock(m,o,cut,number,index===0||number===1)}</div></article>`;
    };
    function draw(){if(!root.isConnected)return;const {slots,config,revision}=m.data;const count=Object.keys(config.scenes).length,gapCount=slots.filter(s=>s.gap).length,gapEmpty=slots.filter(s=>s.gap&&!config.scenes[s.key]&&!cutAt.has(s.key)).length,listTop=root.querySelector('.mv-scenes')?.scrollTop||0;
      root.className=p.aspect==='9:16'?'mv-portrait':'';
      root.innerHTML=`<div class="section-title"><div><h2>씬 구성</h2><small>가사에 장면을 더합니다 · 음원별로 따로 저장 · ${count}개 이미지 · ${slots.filter(s=>!s.gap&&!s.cont).length}개 가사 구간${gapCount?` · 간주 ${gapCount}곳${gapEmpty?` (장면 없음 ${gapEmpty})`:''}`:''}${plan?` · ${plan.cuts.length}컷`:''}</small></div></div>${slots.length?planPanel(track,m,o,p):''}${config.revision!==revision?'<div class="notice warning">가사가 변경되었습니다. 같은 구절의 장면은 유지하고 사라진 구절은 제외할 수 있습니다. <button class="text-link" data-mv-sync>장면 구간 동기화</button></div>':''}${plan&&slots.length?dock(track,m,o):''}<div class="mv-list-head"><p class="hint">${plan?'컷이 시작되는 가사만 크게 보입니다. 나머지 가사 줄은 앞 컷의 장면이 이어지며, 그 줄에서 새 장면을 시작하려면 ‘＋ 여기서 새 컷 시작’을 누르세요.':'이미지 없는 구간은 앞 이미지를 이어갑니다. 첫 이미지 전에는 앨범 커버를 사용하며, 커버도 없으면 첫 등록 이미지를 사용합니다.'} 점점 커지기는 전체 원본에서 시작해 지정한 최종 영역으로 천천히 확대됩니다.</p>${plan&&plan.cuts.some(foldable)?`<button class="btn small mv-fold-all" data-mv-fold-all>${m.showApproved?'승인된 컷 모두 접기':`승인된 컷 ${plan.cuts.filter(foldable).length}개 모두 펼치기`}</button>`:''}<label class="select-field mv-fade">장면 페이드 · 초<input type="number" data-mv-fade min="0" max="3" step=".1" value="${config.fade_seconds}"></label></div><div class="mv-scenes spaced ${plan?'with-plan':''}">${slots.map((slot,index)=>{const scene=config.scenes[slot.key],[cut,number]=cutAt.get(slot.key)||[];
        if(cut)return cutRow(slot,index,scene,cut,number);
        const compact=!!plan,picture=scene?`<img src="${esc(m.data.assets[scene.asset])}" alt="${index+1}번 장면">`:compact?'<span class="mv-continue">↓</span>':'<span>＋<small>앞 이미지 이어가기</small></span>';
        const image=compact?`<div class="mv-image locked" title="‘＋ 여기서 새 컷 시작’을 누른 뒤 이미지를 넣을 수 있습니다">${picture}</div>`:`<button class="mv-image" data-mv-upload="${index}" aria-label="${index+1}번 구간 이미지 ${scene?'변경':'등록'}">${picture}</button>`;
        const body=compact?`<button class="${slot.gap&&!scene?'btn small mv-add-cut gap':'text-link mv-add-cut'}" data-cut-add="${index}">＋ ${slot.gap?'간주에 새 컷 시작 · 추천':'여기서 새 컷 시작'}</button>${sceneControls(index,scene,true)}`:scene?sceneControls(index,scene,true):`<small>${slot.gap?'지금은 앞 장면이 이어집니다. 이미지를 넣으면 간주부터 새 장면이 시작됩니다.':'이미지를 등록하면 이 구간부터 새 장면이 시작됩니다.'}</small>`;
        return `<article class="mv-scene ${scene?'assigned':''} ${compact?'compact':''} ${slot.gap?'gap':''}" data-slot="${index}">${image}<div class="mv-scene-body">${lineOf(slot,index)}${body}</div></article>`;}).join('')||'<div class="notice">가사·자막 단계에서 SRT를 저장하면 이미지 삽입 구간이 나타납니다. 가사가 없으면 앨범 커버 한 장으로 제작할 수 있습니다.</div>'}</div><input data-mv-file type="file" accept="image/png,image/jpeg,image/webp" hidden><p class="hint spaced" data-mv-status role="status">${esc(m.error||(m.dirty?'장면 변경을 저장하는 중…':'장면 변경은 자동으로 저장됩니다. 점점 커지기를 고르면 최종 확대 영역을 지정할 수 있습니다.'))}</p>`;
      const list=root.querySelector('.mv-scenes');if(list&&listTop)list.scrollTop=listTop;}
    // 장면(배치·효과·구도·페이드)을 바꾸면 잠시 뒤 i2MV 장면만 자동 저장한다.
    const autosave=()=>{clearTimeout(m.autosave);m.autosave=setTimeout(async()=>{if(!m.dirty||m.data.config.revision!==m.data.revision)return;try{await save(track.id);status('장면 구성을 저장했습니다.');}catch(e){status(e.message);}},700);};
    const mutate=()=>{m.dirty=true;m.error='';draw();onChange();autosave();};
    const applyEffect=(scene,value)=>{scene.effect=value;if(value==='zoom'){if(scene.framing_version!==2&&scene.start.zoom>1&&scene.end.zoom===scene.start.zoom&&scene.end.x===50&&scene.end.y===50&&(scene.start.x!==50||scene.start.y!==50)){scene.legacy_framing||={start:{...scene.start},end:{...scene.end}};scene.end={...scene.start};}scene.start={zoom:1,x:50,y:50};scene.framing_version=2;}};
    const api=async(path,method='POST',body)=>request(`/api/tracks/${track.id}${path}`,{method,...(body!==undefined?{body:JSON.stringify(body)}:{})});
    const planValues=()=>({concept:String(m.inputs.concept??plan?.concept??''),style:m.inputs.style??plan?.style??'watercolor',focus:m.inputs.focus??plan?.focus??'scene',use_reference:m.inputs.use_reference??plan?.use_reference??true,mode:m.inputs.mode??plan?.mode??'slide'});
    const slotOf=cutId=>m.data.slots.findIndex(s=>s.key===plan.cuts.find(c=>c.id===cutId)?.start);
    const focus=(cut)=>{if(!cut)return;const index=slotOf(cut.id);m.focus=cut.id;root.querySelectorAll('.mv-scene.focused').forEach(e=>e.classList.remove('focused'));const el=document.getElementById('cut-'+cut.id);el?.closest('.mv-scene')?.classList.add('focused');el?.scrollIntoView({behavior:'smooth',block:'center'});if(index>=0){select(index);onChange();}};
    // 검토할 컷(그리기 전·검토 대기·실패)을 지금 컷 다음(또는 앞)부터 찾는다.
    const seek=(from,dir)=>{const cuts=plan?.cuts||[],n=cuts.length,at=cuts.findIndex(c=>c.id===from),origin=at<0?(dir>0?-1:n):at;for(let k=1;k<=n;k++){const c=cuts[((origin+dir*k)%n+n)%n];if(c&&pending(c))return c;}return null;};
    // 그리기 전에 화면에서 고친 장면·설정을 먼저 저장해 서버 작업과 섞이지 않게 한다.
    const startJob=async(path,body,message)=>{await saveAll();const j=await api(path,'POST',body);onJob(j);notify(message);};
    // 가사 구간에 그림을 넣는다(버튼으로 고르거나 끌어다 놓은 파일)
    const uploadSlot=(index,file)=>{const slot=m.data.slots[index],revision=m.data.revision;const version=(m.versions[slot.key]||0)+1;m.versions[slot.key]=version;m.error='';const task=m.pending.catch(()=>{}).then(async()=>{notify('장면 이미지를 등록하고 있습니다.');const form=new FormData();form.append('file',file);const asset=await request(`/api/tracks/${track.id}/i2mv/images`,{method:'POST',body:form});m.data.assets[asset.asset]=asset.url;if(m.data.revision!==revision)throw new Error('가사가 변경되어 이미지를 배치하지 않았습니다. 해당 구간에 다시 등록해 주세요.');if(m.versions[slot.key]!==version)return;const cut=cutAt.get(slot.key)?.[0];m.data.config.scenes[slot.key]={asset:asset.asset,start:{zoom:1,x:50,y:50},end:{zoom:1.25,x:50,y:50},effect:cut?.camera||'none',framing_version:2};mutate();select(index);notify(cut?'이미지를 넣었습니다. 이 컷은 내 이미지로 나갑니다(AI 그림 기록은 그대로).':'이미지를 등록했습니다. 점점 커지기를 선택하고 최종 확대 영역을 지정하세요.');});m.pending=task.catch(e=>{m.error=e.message;notify(e.message);draw();});};
    const approveCut=async(id,ok)=>{const t=await api(`/i2mv/plan/cuts/${id}/approve`,'POST',{approved:ok});const cuts=t.i2mv_plan.cuts,i=cuts.findIndex(c=>c.id===id);m.lbNext=ok&&i+1<cuts.length?cuts[i+1].id:id;onTrack(t);return t;};
    root.onclick=async event=>{const b=event.target.closest('button');if(!b||b.disabled)return;try{
      if(b.hasAttribute('data-plan-make')){if(plan&&!confirm('장면 전환을 다시 추천받을까요? 컷 정보(설명·프롬프트·그림 기록)를 새로 씁니다. 이미 배치한 그림은 구간에 남습니다.'))return;await startJob('/i2mv/plan',planValues(),'Claude가 장면 전환을 추천하고 있습니다. 1~3분 걸립니다.');}
      if(b.dataset.planGroup){m.inputs.style=firstStyle(o.ai||{},b.dataset.planGroup)||m.inputs.style;draw();}
      if(b.dataset.planStyle){m.inputs.style=b.dataset.planStyle;draw();}
      if(b.dataset.planFocus){m.inputs.focus=b.dataset.planFocus;draw();}
      if(b.dataset.cutUnfold||b.dataset.cutFold){const id=b.dataset.cutUnfold||b.dataset.cutFold;(m.unfold||={})[id]=!!b.dataset.cutUnfold;draw();document.getElementById('cut-'+id)?.closest('.mv-scene')?.scrollIntoView({block:'nearest'});return;}
      if(b.hasAttribute('data-mv-fold-all')){m.showApproved=!m.showApproved;m.unfold={};draw();return;}
      if(b.hasAttribute('data-plan-reset')){if(!confirm('장면 전환 추천을 지우고 처음 상태로 되돌릴까요? 컷 정보(설명·프롬프트·그림 기록)와 추천이 배치한 장면이 지워집니다. 그린 그림 파일은 남습니다.'))return;await saveAll();onTrack(await api('/i2mv/plan/reset'));notify('장면 전환 추천을 지웠습니다. 컨셉을 적고 다시 추천받으세요.');}
      if(b.hasAttribute('data-plan-settings')){onTrack(await api('/i2mv/plan','PATCH',planValues()));notify('컨셉·화풍을 저장했습니다.');}
      if(b.hasAttribute('data-plan-anchor-clear')){onTrack(await api('/i2mv/plan/anchor/clear'));notify('기준 컷을 해제했습니다. 다음 승인 컷이 새 기준이 됩니다.');}
      if(b.hasAttribute('data-plan-auto'))await startJob('/i2mv/plan/auto',undefined,`[${engineNames[activeEngine(o.comfy)]||''}] 자동 생성을 시작했습니다. 한 컷이 끝날 때마다 검토 대기로 배치됩니다.`);
      if(b.hasAttribute('data-plan-auto-stop')){const ok=await o.stopAuto();notify(ok?'자동 생성 중지를 요청했습니다. 그리던 컷까지만 정리합니다.':'진행 중인 자동 생성이 없습니다.');}
      if(b.hasAttribute('data-plan-next')||b.hasAttribute('data-plan-prev')){const next=seek(m.focus,b.hasAttribute('data-plan-prev')?-1:1);if(next)focus(next);else notify('검토할 컷이 없습니다. 모든 컷이 승인되었습니다.');}
      if(b.hasAttribute('data-plan-approve-all')){const n=plan.cuts.filter(c=>c.status==='review'&&c.current).length;if(!confirm(`검토 대기 ${n}컷을 모두 승인할까요? 승인한 뒤에도 컷마다 ‘승인 취소’를 누를 수 있습니다.`))return;onTrack(await api('/i2mv/plan/approve-all'));notify(`${n}컷을 승인했습니다. 전체 영상 인코딩으로 흐름을 확인해 보세요.`);}
      if(b.hasAttribute('data-mv-draft'))await startJob('/i2mv/draft',undefined,'곡 전체를 720p로 인코딩합니다. 끝나면 막대의 ‘▶ 돌려보기’로 재생할 수 있습니다.');
      if(b.hasAttribute('data-mv-play'))playDraft(track);
      if(b.dataset.mvView){m.lbNext=null;showCut(m,track,b.dataset.mvView);}
      if(b.dataset.cutDraw){const id=b.dataset.cutDraw;m.focus=id;
        // 고치던 장면 설명·명세가 있으면 먼저 저장하고 같은 클릭으로 바로 그린다.
        const draft={};if(m.inputs['scene:'+id]!==undefined)draft.scene_ko=m.inputs['scene:'+id];if(m.inputs['spec:'+id]!==undefined)draft.spec=m.inputs['spec:'+id];
        if(Object.keys(draft).length){await api(`/i2mv/plan/cuts/${id}`,'PATCH',draft);delete m.inputs['scene:'+id];delete m.inputs['spec:'+id];}const feedback=String(m.inputs['fb:'+id]||'').trim(),count=Number(m.inputs['count:'+id]||1);await startJob(`/i2mv/plan/cuts/${id}/generate`,{feedback,count},`[${engineNames[activeEngine(o.comfy)]||''}] `+(feedback?'수정 요청을 반영해 다시 그립니다.':'이 컷을 그리고 있습니다.')+(count>1?` ${count}장을 차례로 그리고, 다 그리면 그린 그림에서 골라 쓸 수 있습니다.`:''));delete m.inputs['fb:'+id];}
      if(b.dataset.cutApprove){const id=b.dataset.cutApprove,ok=b.dataset.approved==='1';await saveAll();const t=await api(`/i2mv/plan/cuts/${id}/approve`,'POST',{approved:ok});onTrack(t);if(ok){const next=t.i2mv_plan.cuts.find((c,i,all)=>i>all.findIndex(x=>x.id===id)&&pending(c))||t.i2mv_plan.cuts.find(pending);notify(next?'승인했습니다. 다음 컷으로 이동합니다.':'승인했습니다. 모든 컷 검토가 끝났습니다 — 전체 영상 인코딩으로 확인해 보세요.');if(next)setTimeout(()=>{m.focus=next.id;const el=document.getElementById('cut-'+next.id);document.getElementById('i2mvEditor')?.querySelectorAll('.mv-scene.focused').forEach(e=>e.classList.remove('focused'));el?.closest('.mv-scene')?.classList.add('focused');el?.scrollIntoView({behavior:'smooth',block:'center'});const index=m.data.slots.findIndex(s=>s.key===next.start);if(index>=0){select(index);onChange();}},80);}}
      if(b.dataset.takeCut){await saveAll();onTrack(await api(`/i2mv/plan/cuts/${b.dataset.takeCut}/take`,'POST',{asset:b.dataset.takeAsset}));notify(b.classList.contains('unplaced')?'그림을 다시 배치했습니다.':'이 그림으로 바꿨습니다.');}
      if(b.dataset.refOpen){m.refKind=m.refKind||'base';showRefs(m,o,track,b.dataset.refOpen);}
      if(b.dataset.refDropBase){onTrack(await api(`/i2mv/plan/cuts/${b.dataset.refDropBase}`,'PATCH',{base:''}));notify('베이스를 뺐습니다.');}
      if(b.dataset.refDrop){const cut=plan.cuts.find(c=>c.id===b.dataset.refDrop);onTrack(await api(`/i2mv/plan/cuts/${cut.id}`,'PATCH',{characters:(cut.characters||[]).filter(x=>x!==b.dataset.char)}));notify('참고 이미지를 뺐습니다.');}
      if(b.dataset.castRemove){const c=(o.characters||{})[b.dataset.castRemove];if(!confirm(`‘${c?.name||'인물'}’ 등록을 지울까요? 이 인물을 고른 컷에서도 빠집니다. 이미 그린 그림은 그대로입니다.`))return;await request(`/api/characters/${b.dataset.castRemove}`,{method:'DELETE'});await reload();notify('인물 등록을 지웠습니다.');}
      if(b.dataset.cutUnlock){const id=b.dataset.cutUnlock;onTrack(await api(`/i2mv/plan/cuts/${id}`,'PATCH',{rewrite:true}));const el=document.querySelector(`[data-cut-scene="${id}"]`);if(el){el.focus();el.setSelectionRange(el.value.length,el.value.length);}notify('장면 설명을 고칠 수 있습니다. 다시 그리면 이 설명으로 프롬프트를 새로 씁니다.');}
      if(b.dataset.cutAdd!==undefined){const slot=m.data.slots[Number(b.dataset.cutAdd)];onTrack(await api('/i2mv/plan/cuts','POST',{start:slot.key,scene_ko:''}));notify('새 컷을 만들었습니다. 장면 설명을 적고 ‘이 컷 그리기’를 누르세요.');}
      if(b.dataset.cutDelete){if(!confirm('이 컷을 지울까요? 앞 컷의 그림이 이 구간까지 이어집니다. 그린 그림 파일은 남습니다.'))return;await saveAll();onTrack(await api(`/i2mv/plan/cuts/${b.dataset.cutDelete}`,'DELETE'));notify('컷을 지웠습니다.');}
      if(b.hasAttribute('data-mv-sync')){const keys=new Set(m.data.slots.map(s=>s.key));m.data.config.scenes=Object.fromEntries(Object.entries(m.data.config.scenes).filter(([k])=>keys.has(k)));m.data.config.revision=m.data.revision;mutate();}
      if(b.dataset.mvSelect!==undefined){select(Number(b.dataset.mvSelect));onChange();}
      if(b.dataset.mvUpload!==undefined){const index=Number(b.dataset.mvUpload),input=root.querySelector('[data-mv-file]');input.onchange=()=>{const file=input.files[0];if(file)uploadSlot(index,file);};input.value='';input.click();}
      if(b.dataset.mvRemove!==undefined){const key=m.data.slots[Number(b.dataset.mvRemove)].key;m.versions[key]=(m.versions[key]||0)+1;delete m.data.config.scenes[key];mutate();}
      if(b.dataset.mvFrame!==undefined){const index=Number(b.dataset.mvFrame),key=m.data.slots[index].key,scene=m.data.config.scenes[key],end=b.dataset.end==='1';const result=await openFraming({src:m.data.assets[scene.asset],title:end?'전체 원본 → 최종 확대 영역':'이미지 구도 조정',ratio:p.aspect,chooseRatio:false,frame:end?scene.end:scene.start,fullStart:end,overlay:p.aspect==='9:16'});if(result&&m.data.config.scenes[key]===scene){const {ratio,...frame}=result;scene[end?'end':'start']=frame;if(end){scene.start={zoom:1,x:50,y:50};scene.framing_version=2;}select(index);mutate();}}
    }catch(e){notify(e.message);}};
    root.oninput=event=>{const el=event.target;
      if(el.dataset.planInput){m.inputs[el.dataset.planInput]=el.type==='checkbox'?el.checked:el.value;if(el.dataset.planInput==='use_reference')draw();return;}
      if(el.dataset.cutFeedback){m.inputs['fb:'+el.dataset.cutFeedback]=el.value;return;}
      if(el.dataset.cutCount){m.inputs['count:'+el.dataset.cutCount]=Number(el.value)||1;return;}
      // 입력 중인 장면 설명·명세는 작업 상태가 바뀌어 화면을 다시 그려도 지워지지 않게 둔다(칸을 벗어나면 저장).
      if(el.dataset.cutScene){m.inputs['scene:'+el.dataset.cutScene]=el.value;return;}
      if(el.dataset.cutSpec){m.inputs['spec:'+el.dataset.cutSpec]=el.value;return;}
      if(el.hasAttribute('data-mv-fade')){const v=Number(el.value);if(el.value!==''&&v>=0&&v<=3){m.data.config.fade_seconds=v;m.dirty=true;autosave();}}if(el.hasAttribute('data-mv-progress')){m.progress=Number(el.value);onChange();}if(el.dataset.mvEffect!==undefined){applyEffect(m.data.config.scenes[m.data.slots[Number(el.dataset.mvEffect)].key],el.value);mutate();}};
    // 컷 설명·명세·카메라는 칸을 벗어날 때 바로 저장한다.
    root.onchange=async event=>{const el=event.target,id=el.dataset.cutScene||el.dataset.cutSpec||el.dataset.cutCamera;if(!id)return;
      const body=el.dataset.cutScene?{scene_ko:el.value}:el.dataset.cutSpec?{spec:el.value}:{camera:el.value},draftKey=el.dataset.cutScene?'scene:'+id:el.dataset.cutSpec?'spec:'+id:null;
      if(draftKey&&m.inputs[draftKey]===undefined)return;   // 그리기 버튼이 이미 저장한 내용
      if(el.dataset.cutCamera){const cut=plan?.cuts.find(c=>c.id===id),scene=cut&&m.data.config.scenes[cut.start];if(scene){applyEffect(scene,el.value);m.dirty=true;}}
      try{if(el.dataset.cutCamera)await saveAll();const t=await api(`/i2mv/plan/cuts/${id}`,'PATCH',body);if(draftKey&&m.inputs[draftKey]===el.value)delete m.inputs[draftKey];onTrack(t);notify('컷을 저장했습니다.');}catch(e){notify(e.message);}};
    // 설명·명세를 고치다 버튼을 누르면, 칸이 먼저 저장되며 화면이 다시 그려져 그 클릭이 사라졌다.
    // 버튼을 누를 때는 칸의 포커스를 유지하고(저장은 버튼 동작이 맡음) 클릭이 한 번에 실행되게 한다.
    root.onmousedown=event=>{if(event.target.closest('button')&&document.activeElement?.matches?.('[data-cut-scene],[data-cut-spec]'))event.preventDefault();};
    root.onkeydown=event=>{if(event.key==='Enter'&&event.target.dataset.cutFeedback){event.preventDefault();root.querySelector(`[data-cut-draw="${event.target.dataset.cutFeedback}"]`)?.click();}};
    if(!root.dataset.toggleBound){root.dataset.toggleBound='1';root.addEventListener('toggle',event=>{const key=event.target.dataset?.openKey;if(key)m.open[key]=event.target.open;},true);}
    // 크게 보기 창: 화면을 다시 그릴 때마다 지금 곡 정보로 손잡이를 다시 건다.
    const d=overlay(),move=(id,dir)=>{const cuts=plan?.cuts||[],j=cuts.findIndex(c=>c.id===id)+dir;if(j<0||j>=cuts.length){notify(dir>0?'마지막 컷입니다.':'첫 컷입니다.');return;}showCut(m,track,cuts[j].id);};
    d.onclick=async event=>{if(event.target===d){const r=d.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)d.close();return;}const b=event.target.closest('[data-lb]');if(!b||b.disabled)return;const id=d.dataset.cut;try{
      if(b.dataset.lb==='close')d.close();
      else if(b.dataset.lb==='prev'||b.dataset.lb==='next')move(id,b.dataset.lb==='next'?1:-1);
      else if(b.dataset.lb==='approve'||b.dataset.lb==='unapprove'){b.disabled=true;await approveCut(id,b.dataset.lb==='approve');}
      else if(b.dataset.lb==='goto'){d.close();(m.unfold||={})[id]=true;draw();focus(plan?.cuts.find(c=>c.id===id));}
    }catch(e){b.disabled=false;notify(e.message);}};
    d.onkeydown=event=>{const id=d.dataset.cut;if(!id||event.target.closest?.('input,textarea,select'))return;
      if(event.key==='ArrowRight'||event.key==='ArrowLeft'){event.preventDefault();move(id,event.key==='ArrowRight'?1:-1);}
      if(event.key==='a'||event.key==='A'||event.key==='ㅁ'){const cut=plan?.cuts.find(c=>c.id===id);if(cut?.current&&!['approved','generating'].includes(cut.status)){event.preventDefault();approveCut(id,true).catch(e=>notify(e.message));}}};
    draw();onChange();
    if(d.open&&d.dataset.cut){showCut(m,track,m.lbNext||d.dataset.cut);m.lbNext=null;}
    const rd=refDialog(),cutApi=(id,body)=>api(`/i2mv/plan/cuts/${id}`,'PATCH',body);
    const uploadRef=async(id,cut,kind,file)=>{const name=String(m.refName||'').trim();if(kind!=='base'&&!name){notify(`${KIND_KO[kind]} 이름을 먼저 적어 주세요.`);return;}try{const form=new FormData();form.append('file',file);
          if(kind==='base'){notify('베이스 그림을 올리고 있습니다.');const asset=await request(`/api/tracks/${track.id}/i2mv/images`,{method:'POST',body:form});m.data.assets[asset.asset]=asset.url;onTrack(await cutApi(id,{base:asset.asset}));notify('베이스를 등록했습니다. 다시 그리면 이 그림을 바탕으로 고칩니다.');}
          else{notify(`‘${name}’을(를) 등록하고 있습니다.`);form.append('name',name);form.append('kind',kind);const item=await request('/api/characters',{method:'POST',body:form});m.refName='';const latest=cut;onTrack(await cutApi(id,{characters:[...new Set([...(latest.characters||[]),item.id])]}));await reload();notify(`‘${name}’을(를) 등록하고 이 컷에 넣었습니다.`);}
        }catch(e){notify(e.message);}};
    // 참고 이미지 창: 끌어다 놓기 · 클립보드 붙여넣기(Ctrl+V) · 파일 불러오기 — 지금 고른 종류로 등록
    const takeFile=file=>{const id=rd.dataset.cut,cut=plan?.cuts.find(c=>c.id===id);if(!cut||!file)return;if(!/^image\/(png|jpeg|webp)$/.test(file.type)){notify('PNG, JPG, WebP 이미지만 등록할 수 있습니다.');return;}uploadRef(id,cut,m.refKind||'base',file);};
    rd.ondragover=event=>{if(!event.dataTransfer?.types.includes('Files'))return;event.preventDefault();rd.querySelector('[data-ref-drop-zone]')?.classList.add('on');};
    rd.ondragleave=event=>{if(!rd.contains(event.relatedTarget))rd.querySelector('[data-ref-drop-zone]')?.classList.remove('on');};
    rd.ondrop=event=>{event.preventDefault();rd.querySelector('[data-ref-drop-zone]')?.classList.remove('on');takeFile(event.dataTransfer.files[0]);};
    rd.onpaste=event=>{if(event.target.matches?.('input,textarea')&&!event.clipboardData?.files.length)return;const file=[...(event.clipboardData?.files||[])].find(f=>f.type.startsWith('image/'));if(file){event.preventDefault();takeFile(new File([file],file.name||'clipboard.png',{type:file.type}));}else if(!event.target.matches?.('input,textarea'))notify('클립보드에 이미지가 없습니다. 이미지를 복사한 뒤 붙여 넣어 주세요.');};
    rd.oninput=event=>{if(event.target.hasAttribute('data-ref-name'))m.refName=event.target.value;};
    rd.onclick=async event=>{if(event.target===rd){const r=rd.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)rd.close();return;}
      const b=event.target.closest('button');if(!b||b.disabled)return;const id=rd.dataset.cut,cut=plan?.cuts.find(c=>c.id===id);if(!cut)return;try{
      if(b.hasAttribute('data-ref-close'))rd.close();
      if(b.dataset.refKind){m.refKind=b.dataset.refKind;showRefs(m,o,track,id);}
      if(b.dataset.refBase){onTrack(await cutApi(id,{base:b.dataset.refBase}));notify('베이스를 정했습니다. 다시 그리면 이 그림을 바탕으로 고칩니다.');}
      if(b.hasAttribute('data-ref-clear-base')){onTrack(await cutApi(id,{base:''}));notify('베이스를 해제했습니다.');}
      if(b.dataset.refToggle){const now=cut.characters||[],next=now.includes(b.dataset.refToggle)?now.filter(x=>x!==b.dataset.refToggle):[...now,b.dataset.refToggle];onTrack(await cutApi(id,{characters:next}));notify(next.length>now.length?'이 컷에 넣었습니다. 다시 그리면 반영됩니다.':'이 컷에서 뺐습니다.');}
      if(b.dataset.refUpload){const kind=b.dataset.refUpload;if(kind!=='base'&&!String(m.refName||'').trim())throw new Error(`${KIND_KO[kind]} 이름을 먼저 적어 주세요.`);const input=rd.querySelector('[data-ref-file]');input.onchange=()=>{const file=input.files[0];if(file)uploadRef(id,cut,kind,file);};input.value='';input.click();}
    }catch(e){notify(e.message);}};
    if(rd.open&&rd.dataset.cut)showRefs(m,o,track,rd.dataset.cut);
  }catch(error){if(root.isConnected)root.textContent=error.message;notify(error.message);}
}
