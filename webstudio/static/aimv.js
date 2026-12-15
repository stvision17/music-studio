// AI 영상 탭: 씬 구성 컷의 타이밍·확정 이미지로 클립마다 LTX 영상을 만든다.
// 단계: ① 영상 생성(후보로 쌓임) → ② 확정(나머지 후보 삭제) → ③ SR(1080p 다듬기 → 4K). 가사·제목은 파일 제작에서 얹는다.
import {esc,time} from './views.js';
import {videoTabs} from './production.js';
import {overlayChecks} from './screen-overlay.js';

const KINDS=['aimv_prompt','aimv_gen','aimv_sr','aimv_prepare'];
const inputs={},checks={};let hooks=null;
// C1 · 확정·4K 완료 클립은 한 줄로 접는다. 클립마다 펼침 기록이 우선이고, 없으면 전체 '펼치기' 설정을 따른다.
const unfold={};let showDone=false;
const foldable=c=>!!(c.sr||(c.chosen&&(c.candidates||[]).some(x=>x.id===c.chosen)));
export function setHooks(h){hooks=h;}
const num=n=>String(n).padStart(2,'0');
const fileUrl=(t,c,name,v='')=>`/api/tracks/${t.id}/aimv/clips/${c.id}/file/${name}?v=${encodeURIComponent(v)}`;
const sourceUrl=(t,c)=>`/api/tracks/${t.id}/aimv/clips/${c.id}/source?v=${encodeURIComponent(c.image)}`;
function statusOf(c){return c.sr?'done':c.chosen?'confirmed':(c.candidates||[]).length?'draft':'empty';}
const LABEL={empty:'영상 없음',draft:'후보 검토',confirmed:'확정',done:'4K 완료'};
const needsPrompt=c=>!c.prompt||(c.prompt_stale&&!c.prompt_edited);
function prevKey(clips,i){const p=clips[i-1];if(!p)return null;return p.sr?'sr:'+p.id:p.chosen||(p.candidates||[]).at(-1)?.id||null;}

function comfyBar(o){
  const c=o.comfy||{},busy=o.kinds.length>0;
  if(!c.running)return `<p class="notice warning">ComfyUI가 꺼져 있습니다. AI 영상은 ComfyUI로만 만듭니다. 영상 단계의 AI 이미지 창이나 씬 구성에서 ComfyUI를 켜 주세요.</p>`;
  const state=c.loaded==='ltx'?'<b class="aimv-ready">● LTX-2.5 준비 완료</b>':c.loaded?`<b>● 다른 모델(${c.loaded==='qwen'?'Qwen 이미지':c.loaded}) 사용 중</b>`:'<b>● 모델 대기</b>';
  return `<div class="row aimv-comfy"><span>ComfyUI ${state}</span>${c.loaded==='ltx'?'':`<button class="btn small" data-aimv="prepare" ${busy?'disabled':''}>AI 영상 생성 준비 · LTX 올리기</button><small class="hint">${c.loaded?'다른 모델을 내리고 ':''}LTX를 올립니다(1~3분). 바로 생성해도 자동으로 올립니다.</small>`}</div>`;
}
function dock(t,o){
  const clips=t.aimv.clips,busy=o.kinds.length>0,count=s=>clips.filter(c=>statusOf(c)===s).length;
  const gen=clips.filter(c=>!c.sr&&!(c.candidates||[]).length),prompts=clips.filter(c=>!c.sr&&needsPrompt(c)),sr=clips.filter(c=>c.chosen&&!c.sr);
  const done=count('done'),pct=Math.round(done/clips.length*100),comfy=o.comfy?.running;
  const live=o.kinds.find(k=>KINDS.includes(k));
  return `<div class="mv-dock" role="toolbar" aria-label="AI 영상 클립"><div class="mv-dock-state"><div><b>4K 완료 ${done}/${clips.length}</b><small>확정 ${count('confirmed')} · 후보 검토 ${count('draft')} · 영상 없음 ${count('empty')}</small></div><span class="mv-meter" aria-hidden="true"><i style="width:${pct}%"></i></span>${live?`<span class="mv-live">● ${{aimv_gen:'영상 생성 중',aimv_sr:'SR 진행 중',aimv_prompt:'프롬프트 쓰는 중',aimv_prepare:'LTX 올리는 중'}[live]}</span>`:''}</div>
  <div class="mv-dock-actions">${live?'<button class="btn small" data-aimv="stop">■ 중지</button>':''}
  ${prompts.length?`<button class="btn small" data-aimv="prompt-all" ${busy?'disabled':''}>✎ 프롬프트 모두 쓰기 · ${prompts.length}개</button>`:''}
  ${gen.length?`<button class="btn small primary" data-aimv="gen-all" ${busy||!comfy?'disabled':''} title="영상이 없는 클립을 순서대로 만듭니다. 한 클립에 2~4분">▶ 일괄 영상 생성 · ${gen.length}개 (약 ${Math.ceil(gen.length*3)}분)</button>`:''}
  <button class="btn small" data-action="finish-flow">파일 제작으로</button>
  ${sr.length?`<button class="btn small primary" data-aimv="sr-all" ${busy||!comfy?'disabled':''} title="확정한 클립을 1080p로 다듬고 4K로 올립니다. 한 클립에 약 10분">▶ 일괄 SR · ${sr.length}개 (약 ${Math.ceil(sr.length*10/6)/10}시간)</button>`:''}</div></div>`;
}
function candidateCard(t,c,cand,i,clips){
  const chosen=c.chosen===cand.id,chain=c.part>0&&cand.start_from&&cand.start_from!==prevKey(clips,i);
  return `<figure class="aimv-cand ${chosen?'chosen':''}"><button class="aimv-thumb" data-aimv="play" data-clip="${c.id}" data-cand="${cand.id}" aria-label="후보 영상 크게 보기"><img src="${fileUrl(t,c,cand.thumb,cand.created)}" alt="" loading="lazy"><span class="aimv-play">▶</span></button>
  <figcaption>${chosen?'<b class="mv-badge approved">✓ 확정</b>':''}${chain?'<small class="mv-stale" title="앞 조각의 영상이 바뀌어 이어지는 부분이 맞지 않을 수 있습니다">⚠ 앞 조각과 다를 수 있음</small>':''}
  <span class="row">${chosen?`<button class="text-link" data-aimv="unconfirm" data-clip="${c.id}">확정 취소</button>`:`<button class="btn small primary" data-aimv="confirm" data-clip="${c.id}" data-cand="${cand.id}">확정</button>`}<button class="text-link quiet-link" data-aimv="delete" data-clip="${c.id}" data-cand="${cand.id}">삭제</button></span></figcaption></figure>`;
}
function clipBlock(t,o,c,i,clips){
  const busy=o.kinds.length>0,comfy=o.comfy?.running,status=statusOf(c),start=c.frame/30,end=(c.frame+c.frames_out)/30;
  const working=busy&&c.busy,desc=inputs['desc:'+c.id]??c.desc_ko??'',prompt=inputs['prompt:'+c.id]??c.prompt??'';
  if(foldable(c)&&!working&&!(unfold[c.id]??showDone)){const pick=c.sr||(c.candidates||[]).find(x=>x.id===c.chosen);
    return `<div class="mv-cut aimv-clip ${status} folded" id="aimv-${c.id}"><button class="aimv-thumb" data-aimv="play" data-clip="${c.id}" data-cand="${c.sr?'sr':c.chosen}" aria-label="CLIP ${num(i+1)} 영상 크게 보기"><img src="${fileUrl(t,c,pick.thumb,pick.created)}" alt="" loading="lazy"><span class="aimv-play">▶</span></button>
    <div class="aimv-fold-body"><div class="mv-cut-head"><b>CLIP ${num(i+1)}</b><span class="mv-badge approved">${LABEL[status]}${c.sr?.size?` ${c.sr.size.join('×')}`:''}</span><small>${time(start)} – ${time(end)} · ${(c.frames_out/30).toFixed(1)}초</small><button class="text-link" data-aimv="unfold" data-clip="${c.id}" aria-label="CLIP ${num(i+1)} 펼치기">펼치기</button></div>${desc?`<p class="mv-fold-line">${esc(desc)}</p>`:''}</div>
    ${c.sr?'':`<button class="btn small primary" data-aimv="sr" data-clip="${c.id}" ${busy||!comfy?'disabled':''}>▶ SR · 4K</button>`}</div>`;}
  const media=c.sr?`<figure class="aimv-cand chosen"><button class="aimv-thumb" data-aimv="play" data-clip="${c.id}" data-cand="sr" aria-label="4K 영상 크게 보기"><img src="${fileUrl(t,c,c.sr.thumb,c.sr.created)}" alt="" loading="lazy"><span class="aimv-play">▶</span></button><figcaption><b class="mv-badge approved">4K ${c.sr.size?.join('×')||''}</b><button class="text-link quiet-link" data-aimv="delete" data-clip="${c.id}" data-cand="sr">4K 삭제</button></figcaption></figure>`
    :(c.candidates||[]).map(cand=>candidateCard(t,c,cand,i,clips)).join('');
  const actions=working?`<span class="hint mv-live">${c.busy==='sr'?'SR 진행 중… (1080p → 4K)':'영상 생성 중…'}</span>`:c.sr?'':
    `<button class="btn small ${status==='empty'?'primary':''}" data-aimv="gen" data-clip="${c.id}" ${busy||!comfy?'disabled':''}>${status==='empty'?'▶ 영상 생성':'＋ 후보 하나 더 생성'}${needsPrompt(c)?' · 프롬프트부터':''}</button>
     ${c.chosen?`<button class="btn small primary" data-aimv="sr" data-clip="${c.id}" ${busy||!comfy?'disabled':''}>▶ SR · 4K (약 10분)</button>`:''}`;
  return `<div class="mv-cut aimv-clip ${status}" id="aimv-${c.id}"><div class="mv-cut-head"><b>CLIP ${num(i+1)}</b><span class="mv-badge ${status==='done'||status==='confirmed'?'approved':status==='draft'?'review':''}">${LABEL[status]}</span><small>${time(start)} – ${time(end)} · ${(c.frames_out/30).toFixed(1)}초${c.parts>1?` · 이어지는 장면 ${c.part+1}/${c.parts}`:''}</small>${foldable(c)&&!working?`<button class="text-link" data-aimv="fold" data-clip="${c.id}">접기</button>`:''}</div>
  <div class="aimv-body"><img class="aimv-source" src="${sourceUrl(t,c)}" alt="시작 이미지" loading="lazy" title="씬 구성 확정 이미지${c.part>0?' · 이 조각은 앞 조각의 마지막 프레임에서 시작합니다':''}">
  <div class="aimv-fields"><div class="select-field"><div class="aimv-desc-head"><span>움직임 설명 <small class="hint">비워 두면 Claude가 그림과 가사를 보고 제안합니다</small></span>${c.sr||working?'':`<button class="btn small" data-aimv="prompt" data-clip="${c.id}" ${busy?'disabled':''}>✎ Claude로 프롬프트 쓰기</button>`}</div><textarea data-aimv-desc="${c.id}" rows="2" maxlength="500" aria-label="움직임 설명" ${c.sr?'readonly':''} placeholder="예: 커튼이 바람에 천천히 흔들리고 햇빛이 조금씩 밝아진다. 카메라는 아주 느리게 다가간다.">${esc(desc)}</textarea></div>
  <details class="mv-spec"><summary>프롬프트 · 영어${c.prompt?'':' (없음 · 생성할 때 Claude가 씁니다)'}${c.prompt&&c.prompt_stale&&!c.prompt_edited?' <b class="mv-stale">· 설명이 바뀌어 다음 생성 때 새로 씁니다</b>':''}${c.prompt_edited?' <b>· 직접 고침</b>':''}</summary><textarea data-aimv-prompt="${c.id}" rows="5" maxlength="2000" ${c.sr?'readonly':''}>${esc(prompt)}</textarea>
  <label class="hint row"><input type="checkbox" data-aimv-people="${c.id}" ${c.people?'checked':''} ${c.sr?'disabled':''}>사람 움직임 허용 (걷기·머리카락 정도 · 립싱크는 만들지 않음)</label></details></div></div>
  ${media?`<div class="aimv-cands">${media}</div>`:''}
  ${c.error?`<p class="make-missing">⚠ ${esc(c.error)}</p>`:''}
  <div class="row mv-cut-actions">${actions}</div></div>`;
}
export function view(t,o){
  o={...o,kinds:(o.activeKinds||[]).filter(k=>KINDS.includes(k))};
  const data=t.aimv,changed=checks[t.id]?.changed;
  const head=`${videoTabs('aimv')}<section class="card aimv-head"><div class="section-title"><div><h2>AI 영상 · LTX-2.5</h2><small>씬 구성 컷의 타이밍과 확정 이미지로 클립마다 움직이는 영상을 만듭니다. ① 영상 생성 → ② 확정 → ③ SR(1080p 다듬기 → 4K). 가사·제목은 파일 제작에서 4K 위에 얹습니다.</small></div></div>
  ${comfyBar(o)}
  ${!data?`<div class="empty-state small"><p>씬 구성에서 만든 컷의 타이밍과 확정 이미지를 가져와 클립으로 나눕니다. 7.5초가 넘는 컷은 이어지는 조각으로 나눕니다.</p><button class="btn primary" data-aimv="import">씬 구성 컷 가져오기</button><button class="btn" data-action="finish-flow">AI 영상 없이 파일 제작으로</button></div>`
  :`${changed?`<p class="notice warning">씬 구성의 컷 타이밍이나 이미지가 바뀌었습니다. <button class="btn small" data-aimv="import" ${o.kinds.length?'disabled':''}>다시 가져오기</button> <small>그대로인 클립의 영상은 유지되고, 바뀐 클립만 새로 만듭니다.</small></p>`:''}
  ${t.i2mv_plan&&t.i2mv_plan.mode!=='ai'?'<p class="notice warning">씬 구성을 i2MV(슬라이드) 방식으로 추천받았습니다. 7.5초가 넘는 컷은 앞 조각의 마지막 프레임에서 이어 그리는 조각으로 나뉩니다. 씬 구성에서 영상 방식을 ‘AI 영상’으로 골라 다시 추천받으면 가사 줄에 맞춘 3~7.5초 컷이 됩니다.</p>':''}
  <div class="row aimv-hint-row"><p class="hint">SR이 끝나면 그 클립의 초안과 1080p 중간 파일은 지워지고 4K만 남습니다. 확정하면 나머지 후보는 지워집니다.</p>${data.clips.some(foldable)?`<button class="btn small mv-fold-all" data-aimv="fold-all">${showDone?'확정한 클립 모두 접기':`확정한 클립 ${data.clips.filter(foldable).length}개 모두 펼치기`}</button>`:''}</div>`}</section>${data?dock(t,o):''}`;
  if(!data)return head;
  return head+(data.aspect==='9:16'?`<div class="spaced">${overlayChecks(false)}</div>`:'')+`<section class="aimv-list ${data.aspect==='9:16'?'aimv-portrait':''}">${data.clips.map((c,i)=>clipBlock(t,o,c,i,data.clips)).join('')}</section>`;
}
// 화면을 그린 뒤: 가져온 뒤 씬 구성이 바뀌었는지 확인(가져온 버전·씬 구성 내용이 바뀔 때만 다시 묻는다)
export function after(t){
  if(!t?.aimv)return;const k=JSON.stringify([t.aimv.signature,t.i2mv,t.i2mv_assets,t.album_cover]);
  if(checks[t.id]?.key===k)return;checks[t.id]={key:k,changed:false};
  hooks.api(`/tracks/${t.id}/aimv/check`).then(r=>{if(checks[t.id]?.key!==k)return;checks[t.id].changed=r.changed;if(r.changed)hooks.render();}).catch(()=>{});
}

let box=null;
function lightbox(t,c,cand){
  if(!box||!box.isConnected){box=document.createElement('dialog');box.className='mv-lightbox';document.body.append(box);box.addEventListener('close',()=>{box.innerHTML='';});box.addEventListener('click',e=>{if(e.target===box||e.target.closest('[data-lb=close]'))box.close();});}
  const item=cand==='sr'?c.sr:(c.candidates||[]).find(x=>x.id===cand);if(!item)return;
  box.innerHTML=`<button class="mv-lb-close" data-lb="close" aria-label="닫기">×</button>${document.querySelector('.aimv-portrait')?`<div class="ov-frame block ov-916"><video controls autoplay muted loop playsinline src="${fileUrl(t,c,item.file,item.created)}"></video></div><div class="spaced">${overlayChecks(false)}</div>`:`<video controls autoplay muted loop playsinline src="${fileUrl(t,c,item.file,item.created)}"></video>`}<p class="hint spaced">${cand==='sr'?`4K ${item.size?.join('×')||''} · 30fps`:'초안 960×544 · 24fps (SR하면 1080p로 다듬고 4K로 올립니다)'} · 시드 ${item.seed??'-'}</p><details class="mv-spec"><summary>이 영상의 프롬프트</summary><p>${esc(item.prompt||'')}</p></details>`;
  if(!box.open)box.showModal();
}

async function flush(t,ids){
  for(const id of ids){
    const body={};if(('desc:'+id) in inputs)body.desc_ko=inputs['desc:'+id];if(('prompt:'+id) in inputs)body.prompt=inputs['prompt:'+id];
    if(!Object.keys(body).length)continue;
    hooks.adopt(await hooks.api(`/tracks/${t.id}/aimv/clips/${id}`,{method:'PATCH',body:JSON.stringify(body)}));
    delete inputs['desc:'+id];delete inputs['prompt:'+id];
  }
}
async function start(t,kind,ids,message){await flush(t,ids);const j=await hooks.api(`/tracks/${t.id}/aimv/${kind}`,{method:'POST',body:JSON.stringify({clips:ids})});hooks.onJob(j);hooks.notify(message);}

document.addEventListener('click',async e=>{
  const b=e.target.closest('[data-aimv]');if(!b||b.disabled||!hooks)return;
  const t=hooks.current();if(!t)return;const clips=t.aimv?.clips||[],c=clips.find(x=>x.id===b.dataset.clip),act=b.dataset.aimv;
  try{
    if(act==='play')return lightbox(t,c,b.dataset.cand);
    if(act==='fold'||act==='unfold'){unfold[c.id]=act==='unfold';hooks.render();return document.getElementById('aimv-'+c.id)?.scrollIntoView({block:'nearest'});}
    if(act==='fold-all'){showDone=!showDone;for(const k in unfold)delete unfold[k];return hooks.render();}
    if(act==='import'){hooks.adopt(await hooks.api(`/tracks/${t.id}/aimv/import`,{method:'POST'}));delete checks[t.id];hooks.render();hooks.notify(`씬 구성 컷을 ${hooks.current().aimv.clips.length}개 클립으로 가져왔습니다.`);}
    else if(act==='prepare'){const j=await hooks.api(`/tracks/${t.id}/aimv/prepare`,{method:'POST'});hooks.onJob(j);hooks.notify('LTX-2.5를 올리고 있습니다. 1~3분 걸립니다.');}
    else if(act==='stop'){const j=Object.values(hooks.jobs()).find(j=>j.track_id===t.id&&KINDS.includes(j.kind)&&['running','queued'].includes(j.status));if(j){await hooks.api(`/jobs/${j.id}/cancel`,{method:'POST'});hooks.notify('지금 클립까지만 하고 멈춥니다.');}}
    else if(act==='prompt')await start(t,'prompt',[c.id],'Claude가 그림과 가사를 보고 움직임 프롬프트를 쓰고 있습니다.');
    else if(act==='prompt-all'){const ids=clips.filter(x=>!x.sr&&needsPrompt(x)).map(x=>x.id);await start(t,'prompt',ids,`${ids.length}개 클립의 프롬프트를 쓰고 있습니다.`);}
    else if(act==='gen')await start(t,'generate',[c.id],'[ComfyUI · LTX] 영상을 만들고 있습니다. 한 클립에 2~4분, 처음엔 모델 로딩으로 더 걸립니다.');
    else if(act==='gen-all'){const ids=clips.filter(x=>!x.sr&&!(x.candidates||[]).length).map(x=>x.id);if(!confirm(`영상이 없는 ${ids.length}개 클립을 순서대로 만듭니다(약 ${Math.ceil(ids.length*3)}분). 진행할까요?`))return;await start(t,'generate',ids,`${ids.length}개 클립 일괄 생성을 시작했습니다.`);}
    else if(act==='sr')await start(t,'sr',[c.id],'SR을 시작했습니다. 1080p 다듬기 후 4K로 올립니다(약 10분).');
    else if(act==='sr-all'){const ids=clips.filter(x=>x.chosen&&!x.sr).map(x=>x.id);if(!confirm(`확정한 ${ids.length}개 클립을 1080p로 다듬고 4K로 올립니다(약 ${Math.ceil(ids.length*10/6)/10}시간). 끝난 클립의 초안과 1080p 중간 파일은 지워집니다. 진행할까요?`))return;await start(t,'sr',ids,`${ids.length}개 클립 일괄 SR을 시작했습니다.`);}
    else if(act==='confirm'){const others=(c.candidates||[]).length-1;if(others>0&&!confirm(`이 후보로 확정할까요? 나머지 후보 ${others}개는 삭제됩니다.`))return;hooks.adopt(await hooks.api(`/tracks/${t.id}/aimv/clips/${c.id}/confirm`,{method:'POST',body:JSON.stringify({candidate:b.dataset.cand})}));hooks.render();hooks.notify('확정했습니다. SR을 누르면 4K로 만듭니다.');}
    else if(act==='unconfirm'){hooks.adopt(await hooks.api(`/tracks/${t.id}/aimv/clips/${c.id}/confirm`,{method:'POST',body:JSON.stringify({})}));hooks.render();}
    else if(act==='delete'){const sr=b.dataset.cand==='sr';if(!confirm(sr?'4K 영상을 삭제할까요? 초안은 이미 지워졌으므로 이 클립은 영상 생성부터 다시 해야 합니다.':'이 후보 영상을 삭제할까요?'))return;hooks.adopt(await hooks.api(`/tracks/${t.id}/aimv/clips/${c.id}/candidates/${b.dataset.cand}`,{method:'DELETE'}));hooks.render();}
  }catch(error){hooks.notify(error.message);}
});
document.addEventListener('input',e=>{const d=e.target.dataset;if(d.aimvDesc)inputs['desc:'+d.aimvDesc]=e.target.value;else if(d.aimvPrompt)inputs['prompt:'+d.aimvPrompt]=e.target.value;});
document.addEventListener('change',async e=>{
  const d=e.target.dataset,t=hooks?.current();if(!t||!(d.aimvDesc||d.aimvPrompt||d.aimvPeople))return;
  try{
    if(d.aimvPeople)hooks.adopt(await hooks.api(`/tracks/${t.id}/aimv/clips/${d.aimvPeople}`,{method:'PATCH',body:JSON.stringify({people:e.target.checked})}));
    else await flush(t,[d.aimvDesc||d.aimvPrompt]);
    hooks.render();
  }catch(error){hooks.notify(error.message);}
});
