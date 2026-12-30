import {esc,icon,media,time,thumb,flowStage,isDone,subTabs,pane,pageBar,mp3Off,changedWhy} from './views.js?v=153';
import {previewLyrics,textStyle,STYLE_KEYS} from './image-preview.js?v=153';
import {lyricPreset,adaptProfile,layoutOf,placement,toPct,pt,px,sizeKeys,isLyric} from './lyric-layout.js?v=153';
import {overlayChecks,fullFrame} from './screen-overlay.js?v=153';
import {readSrt} from './timing.js?v=153';
export {lyricPreset,adaptProfile,placement,toPct,isLyric};
const fontList=await fetch('/api/video-fonts').then(r=>r.ok?r.json():{}).catch(()=>({}));
const fontNames=fontList.fonts||[],usedFonts=fontList.used||[];
// 글꼴 목록: 처음엔 '사용한 글꼴'과 '한글 글꼴'만, 맨 아래 '다른 글꼴 보기'를 고르면 이 PC의 나머지 글꼴까지(새로고침 전까지 유지)
export const fontsExpanded={value:false};
const HANGUL=/[가-힣ㄱ-ㆎ]/;
export function fontOptionsHtml(value,all=fontsExpanded.value){
  const used=[...new Set([value,...usedFonts,'hoonsGotic','hoonsGotic SemiBold'].filter(Boolean))],seen=new Set(used);
  const korean=[...new Set(['맑은 고딕','바탕','궁서',...fontNames])].filter(n=>HANGUL.test(n)&&!seen.has(n)).sort((a,b)=>a.replace(/^[-@]+/,'').localeCompare(b.replace(/^[-@]+/,''),'ko'));korean.forEach(n=>seen.add(n));
  const rest=[...new Set(['Segoe UI','Arial','Georgia',...fontNames])].filter(n=>!seen.has(n));
  const opts=list=>list.map(v=>`<option value="${esc(v)}" ${v===value?'selected':''}>${esc(v)}</option>`).join('');
  return `<optgroup label="사용한 글꼴">${opts(used)}</optgroup><optgroup label="한글 글꼴">${opts(korean)}</optgroup>`
    +(all?`<optgroup label="다른 글꼴">${opts(rest)}</optgroup>`:rest.length?`<option value="__more__">다른 글꼴 보기 (${rest.length}개)…</option>`:'');
}
const fontField=(key,label,value)=>`<label class="select-field">${label}<select data-video="${key}" data-font-select data-current="${esc(value||'')}">${fontOptionsHtml(value)}</select></label>`;
export const profileDefaults={aspect:'9:16',resolution:'fhd',background:'mirror',cover_ratio:'1:1',size_unit:'pct',font:'hoonsGotic',font_size:pt(36),font_color:'#FFFFFF',bold:true,outline:px(2),outline_color:'#101018',shadow:px(2),shadow_color:'#000000',lyric_y:79,lines:1,neighbors:'current',captions:true,visualizer:'bars',visualizer_color:'#B8F4D2',visualizer_y:92,visualizer_shadow:px(4),visualizer_shadow_color:'#000000',visualizer_roundness:70,visualizer_width:70,layout_version:2,lyric_auto_layout:true,lyric_layout:'default',lyric_highlight:false,lyric_highlight_color:'',lyric_highlight_opacity:50,italic:false,lyric_x:null,lyric_fx_all:false,lyric_fx_current:true,visualizer_height:100,...Object.fromEntries(['title','subtitle'].flatMap(s=>Object.entries({color:null,bold:null,italic:false,outline:null,outline_color:null,shadow:null,shadow_color:null,band:false,band_color:'',band_opacity:50}).map(([k,v])=>[s+'_'+k,v]))),title:'',subtitle:'',title_show:true,subtitle_show:true,title_size:pt(38),title_y:10,title_x:50,title_font:'hoonsGotic SemiBold',subtitle_font:'Segoe UI',subtitle_size:pt(24),subtitle_x:50,subtitle_y:19,visualizer_thickness:px(4),visualizer_bars:48,visualizer_fill:60,clip_start:0,clip_duration:60,clip_fade_in:.25,clip_fade_out:1.5,blur:10,darkness:.05,cover_scale:80,cover_x:null,cover_y:null};
export const kindNames={lyric_wide:'가로형',lyric:'세로형',lyric_short:'하이라이트',i2mv:'i2MV'};
// 영상 형식 탭. 'AI 영상'은 i2MV 컷으로 클립 영상을 만드는 탭(설정은 i2MV와 같이 씀)
export function videoTabs(kind,side=''){const tab=(key,name)=>`<button data-video-kind="${key}" class="${key===kind?'active':''}" aria-pressed="${key===kind}">${name}</button>`;
  // 결과물(곡 하나로 바로 만드는 영상)과 뮤직비디오(씬 구성 → AI 영상 순서로 만드는 작업)를 나눠 묶는다
  return `<div class="page-bar sub video-bar"><div class="video-tabs"><span class="tab-group" role="group" aria-label="영상 결과물"><span class="tab-group-label">영상</span>${tab('lyric_wide','가로형')}${tab('lyric','세로형')}</span><span class="tab-sep" aria-hidden="true"></span><span class="tab-group" role="group" aria-label="뮤직비디오 만들기"><span class="tab-group-label">뮤직비디오</span>${tab('i2mv','씬 구성')}<span class="tab-flow" aria-hidden="true">›</span>${tab('aimv','AI 영상')}</span></div>${side?`<div class="page-bar-side">${side}</div>`:''}</div>`;}
// 곡에 저장된 설정이 없으면 Instagram 기본값 칸을 그 곡의 설정처럼 쓴다(서버 profile()과 같은 규칙)
const filled=v=>v&&Object.keys(v).length?v:null;
// 서버 profile()과 같은 순서: 이 곡의 설정 → Instagram 기본값(가로형은 YouTube) → (하이라이트는 세로형 설정 · 가로형은 제목·부제 글자만)
function ownOrFallback(t,kind){const own=t.video_profiles||{},preset=k=>filled(slots.presets?.[k==='lyric_wide'?'youtube':'instagram']?.[k]);const v=filled(own[kind])||preset(kind);if(v)return v;if(kind==='lyric_wide'&&own.lyric){const keep=Object.fromEntries(['title','subtitle'].filter(k=>k in own.lyric).map(k=>[k,own.lyric[k]]));return filled(keep)&&{...keep,visualizer_fill:60};}return null;}
export function getProfile(t,kind){if(kind==='lyric_short'){const c=t.video_profiles?.lyric_short;return {...getProfile(t,'lyric'),clip_start:c?.clip_start??null,clip_duration:c?.clip_duration??30,clip_fade_in:c?.clip_fade_in??.25,clip_fade_out:c?.clip_fade_out??1.5};}// 하이라이트 = 세로형 설정 + 가사로 고른 구간(안 골랐으면 clip_start null)
  const raw=ownOrFallback(t,kind),saved=raw&&Object.keys(raw).length?{visualizer_fill:null,...toPct(raw)}:{},legacy=t.legacy_video_settings?.[kind]||{},preserved={};for(const [old,key] of Object.entries({visualizer_width:'visualizer_width',visualizer_shadow_size:'visualizer_shadow',visualizer_shadow_color:'visualizer_shadow_color',visualizer_thickness:'visualizer_thickness'})){if(legacy[old]!=null)preserved[key]=legacy[old];}for(const section of ['title','subtitle'])for(const [old,key] of Object.entries({font:section+'_font',x:section+'_x',y:section+'_y',font_size_pt:section+'_size'})){if(legacy[section]?.[old]!=null)preserved[key]=legacy[section][old];}const legacyPct=toPct(preserved);delete legacyPct.size_unit;const p={...profileDefaults,...legacyPct,...(isLyric(kind)?{aspect:ASPECT_OF(kind),cover_scale:100}:{}),...saved};if(isLyric(kind)){p.aspect=ASPECT_OF(kind);if(p.aspect==='16:9')p.lyric_layout='default';if(saved.layout_version!==2)Object.assign(p,lyricPreset(p.aspect,p.lyric_layout));}return adaptProfile(p,kind);}
const ASPECT_OF=kind=>kind==='lyric_wide'?'16:9':'9:16';

const option=(key,label,values,p)=>`<label class="select-field">${label}<select data-video="${key}">${values.map(([v,l])=>`<option value="${esc(v)}" ${String(p[key])===v?'selected':''}>${esc(l)}</option>`).join('')}</select></label>`;
const number=(key,label,min,max,step,p,v=p[key],hold='')=>`<label class="select-field">${label}<input type="number" data-video="${key}" min="${min}" max="${max}" step="${step}" value="${v==null||v===''?'':sizeKeys.includes(key)?+Number(v).toFixed(2):v}"${hold?` placeholder="${hold}" data-nullable`:''}></label>`;
// 막대 굵기: 한 칸 대비 %. 비워 두면 예전 굵기(화면 기준 선 두께)를 그대로 쓴다.
const fillField=p=>`<label class="select-field">막대 굵기 %<input type="number" data-video="visualizer_fill" min="5" max="100" step="5" value="${p.visualizer_fill??''}" placeholder="예전 굵기"></label>`;
const color=(key,label,p,v=p[key])=>`<label class="select-field color-field">${label}<input type="color" data-video="${key}" value="${v}"></label>`;
// 현재 구절 음영: 색(비우면 글자색의 보색)과 불투명도
const check=(key,label,p,v=p[key])=>`<label class="hint row"><input type="checkbox" data-video="${key}" ${v?'checked':''}>${label}</label>`;
// 가사·제목·부제목 공통 글자 설정: 폰트 종류·크기·색·굵게·기울임·테두리(+색)·그림자(+색)·줄 음영, 그리고 가로·세로 위치
function styleFields(t,kind,p,s){
  const k=STYLE_KEYS[s],e=textStyle(t,kind,p,s),lyric=s==='lyric',spec=layoutOf(p.aspect,isLyric(kind)?p.lyric_layout:'default');
  const size=s==='subtitle'?[.5,15]:[1,15],yRange=lyric?(isLyric(kind)?[spec.captions[1]+3,spec.captions[3]-3]:[15,92]):s==='title'?[3,95]:[0,100];
  const xHold=lyric?(isLyric(kind)?'자동':'가운데'):'',hold=lyric?'':'예전 값';
  return `<div class="video-fields style-fields">${fontField(k.font,'폰트',e.font)}${number(k.size,'크기 %',size[0],size[1],.01,p,e.size)}${color(k.color,'색',p,e.font_color)}`
    +`${number(k.outline,'테두리 %',0,1,.01,p,e.outline,hold)}${color(k.outline_color,'테두리 색',p,e.outline_color)}${number(k.shadow,'그림자 %',0,1.5,.01,p,e.shadow,hold)}${color(k.shadow_color,'그림자 색',p,e.shadow_color)}`
    +`${number(k.x,'가로 %',0,100,1,p,e.x??(lyric?'':50),xHold)}${number(k.y,'세로 %',yRange[0],yRange[1],1,p,e.y)}`
    +`<div class="style-checks">${check(k.bold,'굵게',p,e.bold)}${check(k.italic,'기울임',p,e.italic)}${check(k.band,'줄 음영',p,e.band)}</div>`
    +(e.band?`<label class="select-field color-field">음영 색<input type="color" data-video="${k.band_color}" value="${e.band_color}" title="${e.band_auto?'보색 자동':''}"></label><label class="select-field">음영 ${Math.round(e.band_opacity)}%<input type="range" data-video="${k.band_opacity}" min="0" max="100" step="5" value="${e.band_opacity}"></label><button class="btn small" data-action="band-auto" data-key="${k.band_color}">보색</button>`:'')+`</div>`;
}
function asset(t,key,title){return `<div class="video-asset" title="${title} · 끌어 놓기 · 마우스를 올리고 Ctrl+V"><button class="asset-picture" data-asset="${key}" aria-label="${title} ${t[key]?'변경':'등록'}">${t[key]?`<img src="${media(t,key)}" alt="${title}">`:'<span>＋</span>'}</button><div class="row asset-links"><b>${title}</b>${t[key]?`<button class="text-link" data-crop="${key}">위치 조정</button>`:''}</div></div>`;}
// 하이라이트 구간은 가사·자막에서 태그한다(timing.js). 여기는 저장한 구간이 지금 가사와 맞는지만 본다
export const clipCues=t=>{try{return readSrt(t.srt||'').filter(c=>c.text.trim());}catch{return [];}};
export function clipLines(t,p){if(p.clip_start==null)return [-1,-1];const c=clipCues(t),end=p.clip_start+p.clip_duration,a=c.findIndex(x=>x.start/1000>=(p.clip_start>0?p.clip_start+.29:0));let b=-1;c.forEach((x,i)=>{if(a>=0&&i>=a&&x.end/1000<=end+.15)b=i;});return b<0?[-1,-1]:[a,b];}
// ---------- 화풍 고르기: 참고 이미지를 쓰면 숨긴다 → 실사·애니·일러스트 → 스타일(예시 타일) → 실사면 인물/배경 ----------
const STYLE_ALIASES={anime:'anime_film',cinematic:'photo_cinematic',film:'photo_instant'};
export const styleKey=key=>STYLE_ALIASES[key]||key||'watercolor';
export function styleLabel(s,key){key=styleKey(key);for(const g of s.style_groups||[])for(const x of g.styles)if(x.key===key)return x.label;return key;}
export function styleGroupOf(s,key){key=styleKey(key);return (s.style_groups||[]).find(g=>g.styles.some(x=>x.key===key))?.key||'illust';}
export function firstStyle(s,group){return (s.style_groups||[]).find(g=>g.key===group)?.styles[0]?.key;}
export function stylePicker(s,t,{style,focus='scene',useReference},prefix){
  if(useReference&&t.ai_reference){
    // 참고 이미지의 분류(실사·애니·일러스트): 프롬프트의 첫 문장·시점 표현·네거티브가 이 분류를 따른다
    const info=t.ai_reference_class?.file===t.ai_reference?t.ai_reference_class:{},sample=t.ai_reference_style&&(s.style_groups||[]).find(g=>g.styles.some(x=>x.key===t.ai_reference_style))?.key;
    const auto=info.auto||sample,user=info.user,names={photo:'실사',anime:'애니',illust:'일러스트'};
    const classBar=`<div class="ref-class" role="group" aria-label="참고 이미지 분류"><span class="hint">분류</span><button type="button" class="${!user?'active':''}" data-ref-class="auto">자동${auto?` · ${names[auto]}`:' · 그릴 때 읽음'}</button>${Object.entries(names).map(([k,l])=>`<button type="button" class="${user===k?'active':''}" data-ref-class="${k}">${l}</button>`).join('')}</div>`;
    return `<div class="style-picker ref"><img src="${media(t,'ai_reference')}" alt="참고 이미지"><div><b>참고 이미지의 화풍을 따릅니다</b>${classBar}</div></div>`;}
  const groups=s.style_groups||[];
  if(!groups.length)return '<p class="hint">화풍 목록을 불러오는 중…</p>';
  const key=styleKey(style),current=groups.find(g=>g.styles.some(x=>x.key===key))||groups[0],sel=current.styles.find(x=>x.key===key)||current.styles[0],photo=current.key==='photo';
  return `<div class="style-picker"><div class="style-head"><span class="hint">화풍</span><div class="style-groups" role="tablist">${groups.map(g=>`<button type="button" role="tab" aria-selected="${g.key===current.key}" class="${g.key===current.key?'active':''}" data-${prefix}-group="${g.key}">${esc(g.label)}</button>`).join('')}</div>${photo?`<div class="style-focus"><span class="hint">촬영 중심</span>${Object.entries(s.focus||{person:'인물 중심',scene:'배경 중심'}).map(([k,l])=>`<button type="button" class="${focus===k?'active':''}" data-${prefix}-focus="${k}">${esc(l)}</button>`).join('')}</div>`:''}</div>
  <div class="style-tiles">${current.styles.map(x=>`<button type="button" class="style-tile ${x.key===sel.key?'active':''}" data-${prefix}-style="${x.key}" title="${esc(x.desc)}">${x.sample?`<img src="${x.sample}" alt="" loading="lazy">`:'<span class="no-sample">예시 준비 중</span>'}<b>${esc(x.label)}</b></button>`).join('')}</div>
  <div class="style-detail">${sel.sample?`<img src="${sel.sample}" alt="${esc(sel.label)} 예시 이미지">`:''}<div><b>${esc(sel.label)}${photo?` · ${focus==='person'?'인물 중심':'배경 중심'}`:''}</b><small>${esc(sel.desc)}${photo?(focus==='person'?' · 인물이 주인공, 85mm 인물 렌즈, 배경 흐림':' · 장소가 주인공, 광각, 인물은 작게'):''}</small>${sel.sample?`<button type="button" class="text-link" data-sample-ref="${sel.key}">이 예시를 참고 이미지로 쓰기</button>`:''}</div></div></div>`;
}
// ---------- AI 이미지: Codex(내장 이미지 생성) 또는 ComfyUI 서버(Qwen Image 2.1 Turbo) ----------
export const engineNames={codex:'Codex',comfy:'ComfyUI',claude:'Claude'};
// 생성 시점에 어떤 엔진인지 보이도록: 엔진 선택 버튼 + 엔진별 안내 + 후보·그림마다 엔진 표시
export function engineInfo(s,engine,scene=false){
  if(engine==='comfy'){const c=s.comfy||{};return !c.model?`ComfyUI 서버에 모델 파일 없음(${c.workflow||'Qwen'})`:`ComfyUI · ${c.model_name||'Qwen Image 2.1 Turbo'} · 서버 PC GPU`;}
  return !s.codex?'Codex CLI 없음':`Codex · ${s.codex_model||''}`;
}
// 그림 엔진은 ComfyUI 연결 여부로 정해진다: 연결됨 → ComfyUI만, 끊김 → Codex만, 연결·끊는 중 → 잠시 둘 다 멈춤
export function activeEngine(c){return !c?'codex':c.state==='running'?'comfy':c.state==='stopped'?'codex':null;}
export function engineReady(s,engine){return engine==='comfy'?!!s.comfy?.model:engine==='codex'?!!s.codex:false;}
export function engineBar(c,drawing=false){
  if(!c)return '<div class="engine-bar codex" role="status"><span class="engine-dot"></span><div><b>✧ Codex로 그립니다</b><small>ComfyUI 생성은 꺼져 있습니다.</small></div></div>';
  const rows={
    running:['comfy','◎ ComfyUI 연결됨 · ComfyUI로 그립니다',c.ahead?`서버의 앞 작업 ${c.ahead}개를 기다리는 중`:'',`<button class="btn small" data-comfy="stop">${icon('stop')} 연결 끊기</button>`],
    stopped:['codex','✧ Codex로 그립니다 · ComfyUI 연결 안 됨','',`<button class="btn small comfy-start" data-comfy="start">${icon('play')} ComfyUI 연결</button>`],
    starting:['busy','ComfyUI 연결 중…','','<button class="btn small" disabled>연결 중…</button>'],
    stopping:['busy','ComfyUI 연결 끊는 중…','','<button class="btn small" disabled>끊는 중…</button>']};
  let [cls,title,sub,button]=rows[c.state]||rows.stopped;
  // 그림 작업 중에는 엔진이 바뀌지 않도록 연결·끊기를 막는다(서버도 같은 규칙).
  if(drawing&&['running','stopped'].includes(c.state)){button=button.replace('<button ','<button disabled title="그림 작업이 끝난 뒤 누를 수 있습니다" ');}
  return `<div class="engine-bar ${cls}" role="status"><span class="engine-dot"></span><div><b>${title}</b><small>${sub}${c.error?` · ⚠ ${esc(c.error)}`:''}</small></div>${button}</div>`;
}
const lyricTargets=[['album_cover','앨범 커버 · 1:1'],['lyric_background','고정 배경']];
const aiTargets={lyric:lyricTargets,lyric_wide:lyricTargets,i2mv:[['i2mv_scene','i2MV 장면']]};
export function aiTargetOf(kind,target){const list=aiTargets[kind]||[];return list.some(([k])=>k===target)?target:list[0]?.[0];}
export function aiTargetLabel(kind,target){return (aiTargets[kind]||[]).find(([k])=>k===target)?.[1]||'';}
export function aiDefaults(kind){return {target:aiTargets[kind]?.[0]?.[0],style:'watercolor',focus:'scene',notes:'',description:'',slot:0,count:2,use_reference:true};}
export function aiCard(t,kind,ai){
  if(!aiTargets[kind])return '';
  const s=ai.status||{},f=ai.form,targets=aiTargets[kind],target=targets.some(([k])=>k===f.target)?f.target:targets[0][0];
  const list=(t.ai_images||[]).filter(c=>c.target===target);
  const scene=target==='i2mv_scene',slots=ai.slots||[],engine=activeEngine(ai.comfy),ready=engineReady(s,engine);
  if(!scene)return designCard(t,kind,ai,s,f,targets,target,list,engine,ready);
  const note=!s.loaded?'상태 확인 중…':engine?engineInfo(s,engine,scene):'ComfyUI를 연결하거나 끊는 중입니다. 잠시 뒤 그릴 수 있습니다.';
  return `<section class="ai-card"><div class="section-title"><div><h2>AI 이미지 만들기 · ${kindNames[kind]}</h2></div></div>
  ${scene?`<label class="select-field">원하는 이미지 · 한글로 자세히<textarea data-ai="description" rows="3" maxlength="500" placeholder="예: 비 오는 밤, 불 켜진 작은 카페 창가에 앉은 사람의 뒷모습. 유리창에 빗방울과 거리 불빛이 번진다.">${esc(f.description)}</textarea></label>`:''}
  <div class="video-fields">${targets.length>1?`<label class="select-field">적용할 곳<select data-ai="target">${targets.map(([k,l])=>`<option value="${k}" ${k===target?'selected':''}>${l}</option>`).join('')}</select></label>`:''}
  <label class="select-field">후보 수<select data-ai="count">${[1,2,3,4].map(n=>`<option value="${n}" ${n===Number(f.count)?'selected':''}>${n}장</option>`).join('')}</select></label></div>
  ${scene?`<label class="select-field spaced">넣을 가사 구간<select data-ai="slot">${slots.length?slots.map((x,i)=>`<option value="${i}" ${i===Number(f.slot)?'selected':''}>${String(i+1).padStart(2,'0')} · ${time(x.start)} · ${x.gap?`♪ 간주 ${Math.round(x.end-x.start)}초`:esc(x.text.replace(/\n/g,' ').slice(0,40))}</option>`).join(''):'<option value="0">가사 구간 정보를 불러오는 중…</option>'}</select></label>`:`<label class="select-field spaced">원하는 요소 · 피할 요소 (선택)<input type="text" data-ai="notes" maxlength="500" value="${esc(f.notes)}" placeholder="예: 바다와 노을, 사람 뒷모습만 / 도시 풍경은 피하기"></label>`}
  <div class="ai-reference spaced">${t.ai_reference?`<img src="${media(t,'ai_reference')}" alt="참고 이미지"><div><strong>참고 이미지${t.ai_reference_style?` <small class="hint">화풍 예시 · ${esc(styleLabel(s,t.ai_reference_style))}</small>`:''}</strong><label class="hint row"><input type="checkbox" data-ai="use_reference" ${f.use_reference?'checked':''}>화풍·색감 참고하기</label><div class="row"><button class="text-link" data-asset="ai_reference">변경</button><button class="text-link quiet-link" data-action="ai-reference-clear">지우기</button></div></div>`:`<button class="btn small" data-asset="ai_reference">＋ 참고 이미지 등록 (선택)</button>`}</div>
  <div class="spaced">${stylePicker(s,t,{style:f.style,focus:f.focus,useReference:f.use_reference},'ai')}</div>
  <div class="spaced">${engineBar(ai.comfy,ai.drawing)}</div>
  <div class="ai-engines spaced"><button class="btn primary engine-go ${engine||''}" data-action="ai-generate" data-engine="${engine||''}" ${ready?'':'disabled'}>${engine==='comfy'?'◎ ComfyUI로 그리기':engine==='codex'?'✧ Codex로 그리기':'엔진 전환 중…'}<small>${engine==='comfy'?'Claude 지시문 · Qwen Image 2.1':scene?'설명 → 명세 · 이미지 생성':'가사 해석 · 이미지 생성'}</small></button></div>
  <p class="hint spaced engine-note ${engine||''}">${esc(note)}</p>
  ${list.length?`<div class="ai-candidates spaced">${list.map(c=>`<figure class="ai-candidate" style="aspect-ratio:${c.size[0]} / ${c.size[1]}"><img src="/api/tracks/${t.id}/ai-images/${c.id}" alt="${esc(c.summary||'AI 이미지 후보')}" title="${esc(c.summary||'')}" loading="lazy"><span class="ai-engine-badge ${c.engine}">${engineNames[c.engine]||'AI'}</span><figcaption><button class="btn small primary" data-action="ai-apply" data-id="${c.id}">${scene?'구간에 넣기':'사용'}</button>${['codex','comfy'].includes(c.engine)&&c.prompt?`<button class="text-link" data-action="ai-refine" data-id="${c.id}">명세 · 다시</button>`:''}<button class="text-link quiet-link" data-action="ai-delete" data-id="${c.id}">삭제</button></figcaption></figure>`).join('')}</div>`:''}</section>`;
}
// 쇼츠·플레이리스트·리릭: i2MV 한 컷처럼 장면 설명 → 프롬프트 → 참고 이미지(베이스·소품·사람) → 그리기 → 수정 요청
const castUrl=c=>`/api/characters/${c.id}/image?v=${encodeURIComponent(c.created||'')}`;
const REF_KO={person:'사람',prop:'소품'};
export function designOf(t,target){return {scene_ko:'',spec:'',spec_edited:false,spec_stale:false,base:null,characters:[],...(t.ai_designs||{})[target]};}
function designCard(t,kind,ai,s,f,targets,target,list,engine,ready){
  const d=designOf(t,target),drafts=ai.drafts||{},chars=ai.characters||{},busy=!!ai.busy;
  const scene=drafts[`${t.id}:${target}:scene`]??d.scene_ko,spec=drafts[`${t.id}:${target}:spec`]??d.spec;
  const chosen=d.characters.map(id=>chars[id]).filter(Boolean),baseUrl=d.base?`/api/tracks/${t.id}/ai-design/${target}/base?v=${encodeURIComponent(d.base)}`:'';
  const who=engine?engineNames[engine]:'엔진 전환 중',note=!s.loaded?'상태 확인 중…':engine?engineInfo(s,engine,false):'ComfyUI를 연결하거나 끊는 중입니다. 잠시 뒤 그릴 수 있습니다.';
  const writing=!!ai.writing;
  return `<section class="ai-card design-card"><div class="section-title"><div><h2>AI 이미지 만들기 · ${kindNames[kind]}</h2></div></div>
  <div class="video-fields">${targets.length>1?`<label class="select-field">적용할 곳<select data-ai="target">${targets.map(([k,l])=>`<option value="${k}" ${k===target?'selected':''}>${l}</option>`).join('')}</select></label>`:''}
  <label class="select-field">후보 수<select data-ai="count">${[1,2,3,4].map(n=>`<option value="${n}" ${n===Number(f.count)?'selected':''}>${n}장</option>`).join('')}</select></label></div>
  <div class="select-field spaced design-scene"><div class="mv-scene-head"><span>장면 설명 · 원하는 무드 (한글)</span>${d.spec_stale?'<b class="mv-stale">수정됨 · 다음 그리기 때 이 설명으로 프롬프트를 새로 씁니다</b>':''}</div><textarea data-design="scene_ko" data-design-target="${target}" rows="3" maxlength="500" aria-label="장면 설명" placeholder="예: 비 갠 저녁, 젖은 골목에 가로등 불빛이 번지고 우산을 든 사람이 멀리 걸어간다. 쓸쓸하지만 따뜻한 느낌.">${esc(scene)}</textarea></div>
  <div class="row design-write"><button class="btn small" data-action="design-prompt" data-design-target="${target}" ${busy||writing?'disabled':''}>${writing?'프롬프트 쓰는 중…':'✎ Claude로 프롬프트 쓰기'}</button><small class="hint">${scene.trim()?'적은 설명을 영어 프롬프트로 씁니다.':'비워 두면 가사를 읽고 장면을 제안한 뒤 프롬프트를 씁니다.'}</small></div>
  <details class="mv-spec spaced" ${spec?'open':''}><summary>프롬프트 · 영어 명세${spec?d.spec_edited?' · 직접 고침':'':' (없음 · 그릴 때 장면 설명으로 작성)'}</summary><textarea data-design="spec" data-design-target="${target}" class="mono" rows="10" maxlength="6000" aria-label="영어 프롬프트">${esc(spec)}</textarea></details>
  <div class="mv-refs spaced ${baseUrl||chosen.length?'on':''}"><div class="mv-refs-head"><b>참고 이미지</b><button class="text-link" data-action="design-refs" data-design-target="${target}">＋ 참고 이미지</button></div>${baseUrl||chosen.length?`<div class="mv-refs-list">${baseUrl?`<span class="mv-chip on"><img src="${baseUrl}" alt=""><small>베이스</small><button class="mv-chip-x" data-action="design-base-clear" data-design-target="${target}" aria-label="베이스 빼기">×</button></span>`:''}${chosen.map(c=>`<span class="mv-chip on"><img src="${castUrl(c)}" alt=""><small>${REF_KO[c.kind||'person']}</small>${esc(c.name)}<button class="mv-chip-x" data-action="design-char-drop" data-design-target="${target}" data-char="${c.id}" aria-label="${esc(c.name)} 빼기">×</button></span>`).join('')}</div><small>그리면 이 참고 이미지로 그립니다.</small>`:'<small>없음 · 배경·구도(베이스), 소품, 사람 그림을 넣으면 그 모습대로 그립니다.</small>'}</div>
  <div class="ai-reference spaced">${t.ai_reference?`<img src="${media(t,'ai_reference')}" alt="화풍 참고 이미지"><div><strong>곡 전체 화풍 참고${t.ai_reference_style?` <small class="hint">화풍 예시 · ${esc(styleLabel(s,t.ai_reference_style))}</small>`:''}</strong><label class="hint row"><input type="checkbox" data-ai="use_reference" ${f.use_reference?'checked':''}>화풍·색감 참고하기</label><div class="row"><button class="text-link" data-asset="ai_reference">변경</button><button class="text-link quiet-link" data-action="ai-reference-clear">지우기</button></div></div>`:`<button class="btn small" data-asset="ai_reference">＋ 화풍 참고 이미지 (선택)</button>`}</div>
  <div class="spaced">${stylePicker(s,t,{style:f.style,focus:f.focus,useReference:f.use_reference},'ai')}</div>
  <div class="spaced">${engineBar(ai.comfy,ai.drawing)}</div>
  <div class="ai-engines spaced"><button class="btn primary engine-go ${engine||''}" data-action="ai-generate" data-engine="${engine||''}" ${ready&&!writing?'':'disabled'}>${engine==='comfy'?'◎ ComfyUI로 그리기':engine==='codex'?'✧ Codex로 그리기':'엔진 전환 중…'}<small>${baseUrl?'베이스 바탕 · ':''}${chosen.length?`참고 ${chosen.length}개 · `:''}${spec&&!d.spec_stale?'지금 프롬프트로':'프롬프트를 쓴 뒤'}</small></button></div>
  <p class="hint spaced engine-note ${engine||''}">${esc(note)}</p>
  ${list.some(fullPortrait)?`<div class="spaced">${overlayChecks(false)}</div>`:''}${list.length?`<div class="ai-candidates design-candidates spaced">${list.map(c=>`<figure class="ai-candidate"><div class="ai-candidate-img ${fullPortrait(c)?'ov-916':''}" style="aspect-ratio:${c.size[0]} / ${c.size[1]}"><img src="/api/tracks/${t.id}/ai-images/${c.id}" alt="${esc(c.summary||'AI 이미지 후보')}" title="${esc(c.summary||'')}" loading="lazy"><span class="ai-engine-badge ${c.engine}">${engineNames[c.engine]||'AI'}</span><figcaption><button class="btn small primary" data-action="ai-apply" data-id="${c.id}">사용</button>${['codex','comfy'].includes(c.engine)&&c.prompt?`<button class="text-link" data-action="ai-refine" data-id="${c.id}">명세</button>`:''}<button class="text-link quiet-link" data-action="ai-delete" data-id="${c.id}">삭제</button></figcaption></div>${['codex','comfy'].includes(c.engine)&&c.prompt?`<div class="design-revise"><input type="text" data-revise="${c.id}" maxlength="800" placeholder="수정 요청 예: 더 어둡게, 사람을 왼쪽에" value="${esc(drafts['fb:'+c.id]||'')}"><button class="btn small engine-go-outline ${engine||''}" data-action="design-revise" data-id="${c.id}" ${ready&&!writing?'':'disabled'}>${who}로 다시</button></div>`:''}</figure>`).join('')}</div>`:''}</section>`;
}
// 화면을 꽉 채우는 세로 AI 이미지(배경·장면)에만 앱 화면을 겹쳐 보인다. 앨범 커버는 화면 안의 일부라 제외.
// ComfyUI는 896×1600(9:16), Codex는 2:3으로 돌려줄 수 있어 너비/높이 0.7 이하를 세로로 본다(겹침은 가운데 9:16 틀)
function fullPortrait(c){return fullFrame(c.target)&&Array.isArray(c.size)&&c.size[0]/c.size[1]<=.7;}
// 이미지 미리보기 카드(쇼츠·플레이리스트·리릭은 오른쪽 열, i2MV는 가사 스타일·제목 설정 옆)
// 화면 가림 피하기: 세로 화면에서 릴스 버튼·설명 자리를 비우는 배치
// 앨범 커버 가운데 위치: 비워 두면 지금 배치의 자리(흐린 숫자)를 따른다
function coverFields(p){const spec=layoutOf(p.aspect,p.lyric_layout),at=v=>String(+(v*100).toFixed(1));return `${number('cover_x','커버 가로 %',0,100,.5,p,p.cover_x,p.captions===false?'50':at(spec.cover[0]))}${number('cover_y','커버 세로 %',0,100,.5,p,p.cover_y,at(spec.cover[1]))}`;}
// 기본값 칸: 공통(형식별 예전 기본값) + 플랫폼별(YouTube·Instagram·TikTok). 저장한 칸은 서버(작업 공간)에 남는다
export const PLATFORMS=[['common','공통'],['youtube','YouTube'],['instagram','Instagram'],['tiktok','TikTok']];
export const slots={common:{},presets:{}},slotPick={value:'instagram'};
export function syncSlots(state){slots.common=state.video_defaults||{};slots.presets=state.video_presets||{};}
export const slotName=platform=>PLATFORMS.find(([k])=>k===platform)?.[1]||platform;
export const slotValue=(kind,platform,sub)=>{const s=(platform==='common'?slots.common:slots.presets[platform])||{};return isLyric(kind)&&sub?.trim()&&s[kind+'_subtitle']||s[kind];};
// 설정 불러오기 창: 다른 곡의 저장한 설정 · 기본값 칸(불러오기·저장) · 공통 프리셋. 불러오기는 초안만 바꾼다(저장은 '설정 저장')
export function loadDialog(t,kind,tracks,p){
  const thumbOf=x=>{const k=['album_cover','image','shorts_image','playlist_image'].find(k=>x[k]);return k?`<img src="/api/tracks/${x.id}/media/${k}?thumb=true&v=${encodeURIComponent(x[k])}" alt="">`:'♪';};
  const others=tracks.filter(x=>x.id!==t.id&&!x.archived&&Object.keys(x.video_profiles?.[kind]||{}).length).sort((a,b)=>(b.created||'').localeCompare(a.created||''));
  const sub=isLyric(kind)&&!!p.subtitle?.trim(),rows=isLyric(kind)?[[kind,kindNames[kind],false],[kind+'_subtitle',kindNames[kind]+' · 부제목 있음',true]]:[[kind,kindNames[kind],false]];
  const slotRows=PLATFORMS.flatMap(([pk,pn])=>rows.map(([slot,label,needsSub])=>{const has=!!((pk==='common'?slots.common:slots.presets[pk])||{})[slot],mine=!isLyric(kind)||needsSub===sub;
    return `<tr><td>${pn}</td><td>${label}</td><td class="muted">${has?'저장됨':'비어 있음'}</td><td><button class="btn small" data-action="video-load-slot" data-platform="${pk}" data-slot="${slot}" ${has?'':'disabled'}>불러오기</button></td><td>${mine?`<button class="btn small" data-action="video-default-set" data-platform="${pk}">지금 설정 저장</button>`:''}</td></tr>`;}).join('')).join('');
  const presets=[...(isLyric(kind)&&kind!=='lyric_wide'?[['preset-reels','릴스 배치']]:[]),['video-defaults','추천 글꼴·배경'],...(isLyric(kind)?[['lyric-preset','추천 배치 · 큰 가사']]:[])];
  return `<h2>설정 불러오기 · ${kindNames[kind]}</h2><div class="load-dialog">
  <section><h3>다른 곡</h3>${others.length?`<ul class="load-list">${others.map(x=>`<li><span class="crumb-cover">${thumbOf(x)}</span><span class="load-name" title="${esc(x.name)}">${esc(x.name)}</span><button class="btn small" data-action="video-load-from" data-from="${x.id}">불러오기</button></li>`).join('')}</ul>`:'<p class="hint">저장한 곡 없음</p>'}</section>
  <section><h3>기본값</h3><table class="table load-slots"><tbody>${slotRows}</tbody></table><h3>프리셋</h3><div class="row">${presets.map(([a,l])=>`<button class="btn small" data-action="${a}" data-close-dialog>${l}</button>`).join('')}</div></section></div>`;
}
function previewCard(t,kind,ratio,cues,previewIndex,p){return `<section class="card preview-card">${p?.aspect==='9:16'?overlayChecks():''}<div class="render-preview" style="aspect-ratio:${ratio}"><canvas id="imagePreview" role="img" aria-label="${kindNames[kind]} 이미지 배치 미리보기"></canvas></div><p id="imagePreviewStatus" class="hint" role="status"></p><div class="preview-row"><select id="previewLyric" aria-label="미리볼 가사" ${!cues.length?'disabled':''}>${cues.length?cues.map((line,i)=>`<option value="${i}" ${i===previewIndex?'selected':''}>${i+1}. ${esc(line.replace(/\n/g,' ').slice(0,55))}</option>`).join(''):'<option>가사 없음</option>'}</select>${aiTargets[kind]&&kind!=='i2mv'?`<button class="btn" data-action="ai-open">✧ AI 이미지${(t.ai_images||[]).length?` <span class="hint">${(t.ai_images||[]).length}</span>`:''}</button>`:''}</div></section>`;}
// 영상 설정의 저장·다음(미리보기 열 맨 위, 씬 구성은 검토 막대 오른쪽 끝)
export function videoActions(t,small=false){return small?`<div class="video-actions in-dock"><button class="btn small primary" data-action="finish-flow" title="설정을 저장하고 파일 제작으로 갑니다"><span class="long">${isDone(t)?'파일 제작으로 '+icon('play'):'작업 완료 ✓'}</span><span class="short">완료 ${icon('play')}</span></button></div>`:`<div class="video-actions card step-actions"><button class="btn wide" data-action="save-video">설정 저장</button><button class="btn primary wide" data-action="finish-flow">${isDone(t)?'저장 · 파일 제작으로':'저장 · 작업 완료 ✓'}</button></div>`;}
export const undoLoad={on:false};   // '설정 불러오기' 직후에만 '원래대로' 단추를 보인다
export function videoView(t,kind,p,previewIndex=0,ai={status:{},form:aiDefaults(kind)}){
  const cues=previewLyrics(t),ratio=p.aspect==='9:16'?'9 / 16':'16 / 9',preview=previewCard(t,kind,ratio,cues,previewIndex,p);
  const side=`${undoLoad.on?'<button class="btn small" data-action="video-undo-load">↶ 원래대로</button>':''}<button class="btn small" data-action="video-load">설정 불러오기</button><button class="btn small" data-action="save-video">설정 저장</button><button class="btn small primary" data-action="finish-flow">${isDone(t)?'저장 · 파일 제작으로':'저장 · 작업 완료 ✓'}</button>`;
  const tabs=subTabs('video',[['screen',kind==='i2mv'?'씬 구성':'화면 · 배경'],['lyric','가사',p.captions?'':'일반형은 가사 없음'],['title','제목'],['subtitle','부제목'],['viz','시각화']]);
  const frame=`${kind==='i2mv'?option('aspect','영상 형태',[['9:16','9:16 세로'],['16:9','16:9 가로']],p):''}${option('resolution','해상도',[['fhd','1080p'],['hd','720p']],p)}`;
  // 일반형 = 커버·제목·시각화만, 리릭형 = 가사까지
  const form=`<label class="select-field">형식<select data-video="captions" data-bool><option value="true" ${p.captions?'selected':''}>리릭형</option><option value="false" ${p.captions?'':'selected'}>일반형</option></select></label>`;
  const screen=kind==='i2mv'?'<section id="i2mvEditor">장면 구간 불러오는 중…</section><button class="text-link spaced" data-asset="album_cover">기본 이미지 · 앨범 커버</button>'
    :`<div class="screen-grid"><div class="asset-col">${asset(t,'album_cover','앨범 커버')}${p.background==='fixed'?asset(t,'lyric_background','고정 배경'):''}</div><div class="video-fields">${form}${option('background','배경',[['mirror','미러 배경'],['fixed','고정 배경']],p)}${option('cover_ratio','커버 형태',[['original','원래 비율'],['1:1','1:1'],['16:9','16:9'],['9:11','9:11'],['4:3','4:3'],['3:4','3:4'],['9:16','9:16'],['6:4','6:4'],['4:6','4:6']],p)}${frame}${p.aspect==='9:16'?option('lyric_layout','화면 가림 피하기',[['default','사용 안 함'],['reels','릴스 자리 비우기']],p):''}${number('blur','배경 흐림',5,80,1,p)}${number('darkness','어둡기',0,.85,.05,p)}${number('cover_scale','커버 크기 %',35,150,5,p)}${coverFields(p)}</div></div>`;
  const panes=`<div data-pane="video:screen">${screen}</div>${kind==='i2mv'?'<div class="i2mv-style-grid"><div>':''}
  <div data-pane="video:lyric"><div class="video-fields">${kind==='i2mv'?check('captions','가사 표시',p):''}${option('lines','최대 줄 수',[['1','1줄'],['2','2줄']],p)}${option('neighbors','가사 전환',[['current','현재만'],['next','현재+다음'],['both','앞·현재·뒤'],['stack','5구절']],p)}</div>${styleFields(t,kind,p,'lyric')}<div class="style-checks spaced">${check('lyric_fx_all','전체 가사 음영·그림자',p)}${check('lyric_fx_current','표시 구절 음영·그림자',p)}${isLyric(kind)?check('lyric_auto_layout','비율 따라 위치 자동',p):''}</div></div>
  <div data-pane="video:title"><div class="video-fields">${check('title_show','제목 표시',p)}<label class="select-field">제목<input type="text" data-video="title" maxlength="160" value="${esc(p.title)}" placeholder="${esc(t.name)}"></label></div>${styleFields(t,kind,p,'title')}</div>
  <div data-pane="video:subtitle"><div class="video-fields">${check('subtitle_show','부제목 표시',p)}<label class="select-field">부제목<input type="text" data-video="subtitle" maxlength="200" value="${esc(p.subtitle)}" placeholder="내맘플리 · hoon's music studio"></label></div>${styleFields(t,kind,p,'subtitle')}</div>
  <div data-pane="video:viz"><div class="video-fields">${option('visualizer','시각화',[['bars','대칭 막대'],['columns','막대그래프'],['wave','파형'],['none','사용 안 함']],p)}${color('visualizer_color','색',p)}${number('visualizer_y','세로 %',5,97,1,p)}${number('visualizer_width','가로 넓이 %',5,100,1,p)}${number('visualizer_height','높이 %',20,300,10,p)}${number('visualizer_bars','막대 수',8,64,2,p)}${fillField(p)}${number('visualizer_thickness','선 두께 %',.05,3,.01,p)}${number('visualizer_roundness','둥글기 %',0,100,5,p)}${number('visualizer_shadow','그림자 %',0,1.5,.01,p)}${color('visualizer_shadow_color','그림자 색',p)}</div></div>
  ${kind==='i2mv'?`</div><aside class="video-preview-column i2mv-preview" data-pane-hide="video:screen">${preview}</aside></div>`:''}`;
  return `${videoTabs(kind,side)}<div class="studio-grid production-grid ${kind==='i2mv'?'single':''}"><section class="card video-settings">${tabs}${panes}</section>${kind==='i2mv'?'':`<aside class="right-column video-preview-column">${preview}</aside>`}</div>`;
}
export function lyricsView(track, capabilities) {
  return `<section class="card timing-card" id="timingEditor">
    <div class="section-title timing-heading">${subTabs('lyrics',[['timing','자막 타이밍'],['source','원본 가사 · 자동 배치'],['srt','SRT']])}<div class="timing-save"><p class="hint" role="status" data-timing-status></p><button class="btn small" data-timing="upload-srt" title="Suno에서 받은 .srt 파일 불러오기">⤒ SRT 올리기</button><input type="file" accept=".srt,text/plain" data-timing-file hidden>${track.master_engine==='external'?'<button class="btn small" data-action="replace-master">완성본 바꾸기</button>':''}<button class="btn small" data-action="save-text">저장</button><button class="btn small primary" data-step="video" data-advance="1">다음 · 영상 설정</button></div></div>
    <div data-pane="lyrics:timing" class="timing-top">
    <div class="timing-transport">
      <button class="btn primary timing-play" data-timing="play" aria-label="재생">${icon('play')} 재생</button>
      <span data-timing-clock class="mono timing-clock">00:00.000</span><small data-timing-duration></small>
      <label>속도 <select data-timing-rate aria-label="재생 속도"><option value=".75">0.75×</option><option value="1" selected>1×</option><option value="1.25">1.25×</option></select></label>
      <label>파형 <select data-timing-zoom aria-label="파형 확대"><option value="1">전체</option><option value="2">2×</option><option value="4">4×</option><option value="8">8×</option><option value="16">16×</option></select></label><button type="button" class="text-link" data-timing="locate">재생 위치</button>
      <div class="timing-live" data-timing-live></div>
    </div>
    </div>
    <fieldset class="timing-tools" data-timing-tools>
    <div data-pane="lyrics:timing" class="timing-main">
      <div class="timing-scroll" data-timing-scroll>
        <div class="timing-rail" data-timing-rail>
          <div class="timing-ruler" data-timing-ruler aria-hidden="true"></div>
          <svg class="timing-wave" data-timing-wave viewBox="0 0 1200 100" preserveAspectRatio="none" aria-hidden="true"></svg>
          <div data-timing-blocks class="timing-blocks"></div><i data-timing-head class="timing-head"></i>
        </div>
      </div>
      <div class="timing-columns">
        <div class="timing-list-panel">
          <div class="timing-list-header"><strong>가사 구절 <small data-timing-count></small></strong><div class="timing-actions"><button class="btn small" data-timing="add">＋ 추가</button><button class="btn small" data-timing="undo">↶ 되돌리기</button></div></div>
          <div class="timing-list" data-timing-list aria-label="자막 구절"></div>
        </div>
        <div class="timing-inspector">
          <div class="timing-list-header"><strong data-timing-selected>구절 선택</strong><button class="text-link" data-timing="remove" data-needs-cue>삭제</button></div>
          <fieldset class="timing-tools" data-timing-fields>
            <textarea data-timing-text aria-label="선택 구절 가사" rows="2" placeholder="구절의 가사"></textarea>
            <div class="timing-edges">
              <div><label>시작 · 초<input type="number" min="0" step=".001" data-timing-edge="start"></label><div class="timing-edge-buttons"><button class="btn small" data-timing="start-earlier" aria-label="시작 앞당기기">−</button><button class="btn small" data-timing="start" title="I / Ctrl+I">현재 = 시작</button><button class="btn small" data-timing="start-later" aria-label="시작 늦추기">＋</button></div></div>
              <div><label>종료 · 초<input type="number" min="0" step=".001" data-timing-edge="end"></label><div class="timing-edge-buttons"><button class="btn small" data-timing="end-earlier" aria-label="종료 앞당기기">−</button><button class="btn small" data-timing="end" title="O / Ctrl+O">현재 = 종료</button><button class="btn small" data-timing="end-later" aria-label="종료 늦추기">＋</button></div></div>
            </div>
            <div class="timing-actions timing-hl-buttons"><button class="btn small" data-timing="hl-start">하이라이트 시작</button><button class="btn small" data-timing="hl-end">하이라이트 끝</button><span class="timing-hl" data-timing-highlight></span></div>
            <div class="timing-actions timing-audition"><button class="btn small" data-timing="audition">${icon('play')} 구절 듣기</button><label><input type="checkbox" data-timing-loop> 반복</label><label title="I 시작 · O 종료 · 스페이스 재생"><input type="checkbox" data-timing-link checked> 경계 함께</label></div>
          </fieldset>
          <div class="timing-offset">
            <label>간격 <select data-timing-delta aria-label="이동 간격"><option value="10">0.01초</option><option value="50">0.05초</option><option value="100" selected>0.1초</option><option value="250">0.25초</option><option value="1000">1초</option></select></label>
            <label><input type="checkbox" data-timing-all> 전체</label>
            <div class="timing-actions"><button class="btn small" data-timing="earlier" data-needs-cue>← 당기기</button><button class="btn small" data-timing="later" data-needs-cue>밀기</button></div>
          </div>
        </div>
      </div>
    </div>
    <div data-pane="lyrics:source" class="timing-side-pane">
      <label class="select-field">원본 가사<textarea id="lyrics" rows="14" placeholder="한 줄에 한 구절">${esc(track.lyrics)}</textarea></label>
      <div class="timing-actions spaced"><label class="select-field">가사 언어<select id="language"><option value="auto">자동</option><option value="ko">한국어</option><option value="ja">일본어</option><option value="en">영어</option></select></label><button class="btn" data-action="align" ${capabilities.alignment ? '' : 'disabled'}>✧ 가사 자동 배치</button><button class="btn" data-action="srt-restore" ${track.srt_previous?'':'hidden'}>↶ 이전 자막으로</button></div>
    </div>
    <div data-pane="lyrics:srt" class="timing-side-pane">
      <label class="select-field">SRT<textarea id="srt" class="mono" rows="14" placeholder="00:00:01,000 --> 00:00:04,000">${esc(track.srt)}</textarea></label>
      <div class="timing-actions spaced"><button class="btn small" data-timing="apply-srt">표에 적용</button><button class="text-link" data-timing="reset-srt">표의 내용으로 복원</button><button class="btn small" data-download="srt">↓ SRT</button><button class="btn small" data-download="lrc">↓ LRC</button></div>
    </div>
    </fieldset>
  </section>`;
}

// ---------- 업로드 준비: 썸네일 + 문구 초안 ----------
const CHANNEL_LINKS=['▶ YouTube https://www.youtube.com/@내맘Ply','▶ AI 뮤직타운 https://www.aimusictown.com/creators/hoons','▶ Suno https://suno.com/@hoons81'];
export const uploadLimits={title:100,description:5000,tags:500};
export const uploadLimit=(field,platform)=>field==='description'&&platform==='social'?2200:uploadLimits[field];   // 인스타 캡션은 2,200자
export const platformNames={youtube:'YouTube 일반',shorts:'YouTube Shorts',social:'릴스 · 틱톡'};
export function uploadTemplate(t,platform){
  const name=t.name,intro=(t.description||'').trim(),
    lyrics=(t.lyrics||'').split('\n').filter(l=>!/^\s*\[.*\]\s*$/.test(l)).join('\n').replace(/\n{3,}/g,'\n\n').trim();   // [Intro: …] 같은 Suno 지시문은 뺀다
  const firstLines=lyrics.split(/\n+/).map(s=>s.trim()).filter(Boolean).slice(0,2).join('\n');
  if(platform==='social')return {platform,title:'',tags:'',description:[`🎵 ${name}`,intro||'(상황 하나 — 이모지 하나와 짧은 에피소드)\n(상황 둘 — 이모지 하나와 짧은 에피소드)','(마무리 질문)',`🎵 ${name}\n✍️ 일상에서 주운 이야기\n🎧 Suno로 소리를 입힌 노래\n🎩 hoons`,`#SunoAI #AI음악 #일상공감 #창작음악 #${name.replace(/[^0-9A-Za-z가-힣]/g,'')}`].join('\n\n')};
  if(platform==='shorts')return {platform,title:`${name} #Shorts`.slice(0,100),tags:'내맘플리, AI음악, Suno, Shorts',description:[intro||`${name} · 내맘플리`,firstLines,'전체 곡은 채널에서 들어 보세요.',CHANNEL_LINKS.join('\n'),'#Shorts #내맘플리 #AI음악'].filter(Boolean).join('\n\n')};
  return {platform,title:`${name} | 내맘플리`.slice(0,100),tags:`내맘플리, AI음악, Suno, ${name}, 플레이리스트`.slice(0,500),
    description:[intro,`🎧 ${name}\nby 내맘플리 · hoon's music studio`,lyrics?`[가사]\n${lyrics}`:'','Made with Suno AI · Mastered in hoon\'s music studio',CHANNEL_LINKS.join('\n'),'#내맘플리 #AI음악 #Suno'].filter(Boolean).join('\n\n').slice(0,5000)};
}
const counter=(value,limit)=>`<small class="char-count ${value.length>limit?'over':''}" data-count-for>${value.length.toLocaleString()} / ${limit.toLocaleString()}자</small>`;
function uploadCard(t,draft){
  const saved=t.upload_text,text=draft||saved||uploadTemplate(t,'youtube'),platform=text.platform||'youtube',social=platform==='social';
  const shot=t.thumbnail?`<img src="${media(t,'thumbnail')}" alt="${esc(t.name)} 썸네일">`:'<span>썸네일 없음</span>';
  // 세 플랫폼 모두 같은 크기: 릴스·틱톡은 제목·태그 칸 자리까지 캡션 칸이 채운다
  return `<section class="card upload-card"><div class="section-title"><div class="song-head"><span class="crumb-cover">${thumb(t)?`<img src="${thumb(t)}" alt="">`:'♪'}</span><h2>${esc(t.name)}</h2></div><span class="pill">${draft?'저장 안 됨':saved?'저장됨':'초안'}</span></div>
  <div class="upload-grid"><div class="upload-thumb"><div class="thumb-preview">${shot}</div><div class="row spaced">${makeButton(t,'thumbnail','썸네일')}${t.thumbnail?'<button class="text-link" data-download="thumbnail">↓ JPG</button>':''}</div>${stateLine(t,'thumbnail')}</div>
  <div class="upload-fields ${social?'social':''}"><div class="target-options">${Object.entries(platformNames).map(([k,l])=>`<button data-upload-platform="${k}" class="${platform===k?'selected':''}">${l}</button>`).join('')}</div>
  ${social?'':`<label class="select-field">제목 ${counter(text.title,uploadLimits.title)}<input type="text" data-upload="title" value="${esc(text.title)}"></label>`}
  <label class="select-field upload-body" title="YouTube 기준: 제목 100자 · 설명 5,000자 · 태그 500자">${social?'캡션':'설명'} ${counter(text.description,uploadLimit('description',platform))}<textarea data-upload="description">${esc(text.description)}</textarea></label>
  ${social?'':`<label class="select-field">태그 · 쉼표로 구분 ${counter(text.tags,uploadLimits.tags)}<input type="text" data-upload="tags" value="${esc(text.tags)}"></label>`}
  <div class="row upload-actions"><button class="btn small" data-copy="title" ${social?'hidden':''}>제목 복사</button><button class="btn small" data-copy="description">${social?'캡션':'설명'} 복사</button><button class="btn small" data-copy="tags" ${social?'hidden':''}>태그 복사</button><span class="spacer"></span><button class="text-link quiet-link" data-action="upload-reset">템플릿으로 다시 채우기</button><button class="btn small primary" data-action="upload-save">저장</button></div></div></div></section>`;
}
// 여러 곡 합치기: 가로형끼리 또는 세로형끼리. 곡마다 저장한 그 형식 설정의 해상도(서버 video_profiles.canvas와 같은 계산)
export const combineKind={value:'lyric_wide'};
// 그 형식(가로형·세로형) 설정을 곡에 저장한 적이 있어야 합치기 목록에 나온다
export const hasProfile=(t,kind)=>!!Object.keys(t.video_profiles?.[kind]||{}).length;
export function playlistSize(t){const p=getProfile(t,combineKind.value),[w,h]=p.resolution==='hd'?[1280,720]:[1920,1080];return p.aspect==='9:16'?`${h}×${w}`:`${w}×${h}`;}
function playlistTable(tracks,hiddenCount){
  return `<div class="playlist-table"><table class="table"><thead><tr><th><input type="checkbox" id="playlistAll" aria-label="전체 선택"></th><th>곡 이름</th><th>길이</th><th>해상도</th></tr></thead><tbody>${tracks.map(x=>{const ready=isDone(x);return `<tr class="${ready?'pick-row':'disabled-row'}" ${ready?`data-pick-row="${x.id}"`:''}><td><input type="checkbox" data-playlist-track="${x.id}" data-size="${playlistSize(x)}" ${ready?'':'disabled'} aria-label="${esc(x.name)} 선택"></td><td><span class="title">${esc(x.name)}</span>${ready?'':'<small>영상 설정 완료 전이라 고를 수 없음</small>'}</td><td class="muted">${time(x.analysis?.duration)}</td><td class="mono">${playlistSize(x)}</td></tr>`;}).join('')||`<tr><td colspan="4" class="muted">${combineKind.value==='lyric'?'세로형':'가로형'} 설정을 저장한 곡이 없습니다.</td></tr>`}</tbody></table>${hiddenCount?`<p class="hint spaced">${combineKind.value==='lyric'?'세로형':'가로형'} 설정이 없는 ${hiddenCount}곡은 나오지 않습니다. 그 곡의 영상 설정에서 저장하면 여기에 나옵니다.</p>`:''}</div>`;
}
// 영상 제작 전에 필요한 정보 (서버 video_composition / render_worker / i2mv 검사와 같은 조건)
export function videoMissing(t,kind){
  const need=[],timed=!!(t.srt||'').trim();
  if(isLyric(kind)){
    const p=getProfile(t,kind);
    if(!t.album_cover&&!t.image)need.push(['video','앨범 커버']);
    if(p.background==='fixed'&&!t.lyric_background)need.push(['video','고정 배경 이미지']);
    if((p.captions||kind==='lyric_short')&&!timed)need.push(['lyrics','가사 타이밍(SRT)']);
    else if(kind==='lyric_short'&&clipLines(t,p)[0]<0)need.push(['lyrics','하이라이트 태그(가사·자막)']);
  }
  if(kind==='i2mv'){
    if(!timed)need.push(['lyrics','가사 타이밍(SRT)']);
    if(!Object.keys(t.i2mv?.scenes||{}).length&&!t.album_cover&&!t.image&&!t.playlist_image)need.push(['video','장면 이미지 또는 앨범 커버']);
  }
  return need.length?{step:need[0][0],text:need.map(([,name])=>name).join(' · ')}:null;   // 부족한 것을 한 번에 모두 적는다
}
// ---------- 파일 제작: 목록에서 곡을 골라 만든다 ----------
// 상태: none(아직 없음) · current(만든 뒤 바뀐 것 없음) · changed(설정·소스가 바뀜) · imported(PC 버전에서 가져온 영상)
export const fileNames={mp3:'MP3 파일',thumbnail:'썸네일',lyric_wide:'가로형 영상',lyric:'세로형 영상',lyric_short:'하이라이트 영상',i2mv:'i2MV 영상'};
const fileColumns=[['mp3','MP3'],['thumbnail','썸네일'],['lyric_wide','가로'],['lyric','세로'],['lyric_short','하이라이트'],['i2mv','i2MV']];
export function fileStatus(t,kind){
  if(kind==='mp3')return !t.mp3?'none':mp3Off(t)?'changed':'current';
  if(kind==='thumbnail')return !t.thumbnail?'none':t.thumbnail_current?'current':'changed';
  if(!t['video_'+kind])return 'none';
  const s=t.video_status?.[kind]||{};
  return s.current?'current':s.imported?'imported':'changed';
}
const marks={current:['made','✓','만든 파일이 최신입니다'],imported:['made','✓','PC 버전에서 가져온 영상'],changed:['changed','↻','만든 뒤 바뀐 것이 있음 · 다시 만들기 권장'],none:['not-made','—','아직 만들지 않음']};
const mark=(state,title)=>{const [c,icon,label]=marks[state];return `<span class="${c}" title="${esc(title||label)}">${icon}</span>`;};
// 표 칸을 눌러 그 곡의 파일을 바로 만든다(최신이면 다시 만들지 먼저 묻는다)
const CELL_HINT={none:'눌러서 만들기',changed:'눌러서 다시 만들기(권장)',current:'최신 · 누르면 다시 만들지 묻습니다',imported:'PC 버전 영상 · 누르면 다시 만들지 묻습니다'};
const cellButton=(id,kind,state,title)=>{const [c,icon]=marks[state];return `<button class="cell-make ${c}" data-cell-make="${kind}" data-cell-track="${id}" title="${esc((title?title+' · ':'')+fileNames[kind]+' — '+CELL_HINT[state])}" aria-label="${esc(fileNames[kind]+' '+CELL_HINT[state])}">${icon}</button>`;};
function fileList(tracks,selectedId){
  return `<section class="card"><div class="section-title"><div><h2>파일 제작</h2></div></div>
  <div class="playlist-table file-table"><table class="table"><thead><tr><th>곡 이름</th><th>길이</th>${fileColumns.map(([,l])=>`<th class="center">${l}</th>`).join('')}<th></th></tr></thead><tbody>${tracks.map(x=>{
    const ready=isDone(x),picked=x.id===selectedId&&ready;
    const cells=fileColumns.map(([k])=>{const st=fileStatus(x,k);return `<td class="center">${ready?cellButton(x.id,k,st,st==='changed'?changedWhy(x,k):''):mark(st)}</td>`;}).join('');
    return `<tr class="${ready?'':'disabled-row'} ${picked?'selected-row':''}"><td><span class="title">${esc(x.name)}</span>${ready?'':'<small>영상 설정 완료 전</small>'}</td><td class="muted">${time(x.analysis?.duration)}</td>${cells}<td class="right">${ready?`<button class="btn small ${picked?'primary':''}" data-file-track="${x.id}" ${picked?'aria-current="true"':''}>${picked?'선택됨':'선택'}</button>`:`<button class="text-link" data-track="${x.id}">이어서 작업</button>`}</td></tr>`;}).join('')||'<tr><td colspan="9" class="muted">등록한 곡이 없습니다.</td></tr>'}</tbody></table></div></section>`;
}
// 홈페이지에 나오는 곡(서버 catalog.is_public과 같은 조건)
function siteList(tracks){
  const on=tracks.filter(x=>isDone(x)&&x.visible!==false).length;
  return `<section class="card" data-pane="files:site"><div class="section-title"><div><h2>홈페이지에 공개 중 ${on}곡</h2></div><a class="text-link" href="/">홈페이지 열기</a></div>
  <div class="playlist-table file-table"><table class="table"><thead><tr><th>곡 이름</th><th>길이</th><th>상태</th><th></th></tr></thead><tbody>${tracks.map(x=>{const done=isDone(x),shown=done&&x.visible!==false;return `<tr class="${shown?'':'disabled-row'}"><td><span class="song-head"><span class="crumb-cover">${thumb(x)?`<img src="${thumb(x)}" alt="" loading="lazy">`:'♪'}</span><span class="title">${esc(x.name)}</span></span></td><td class="muted">${time(x.analysis?.duration)}</td><td><span class="pill">${shown?'공개 중':done?'숨김':'작업 완료 전'}</span></td><td class="right">${done?`<button class="btn small" data-visible-track="${x.id}">${shown?'숨기기':'공개하기'}</button>`:`<button class="text-link" data-track="${x.id}">이어서 작업</button>`}</td></tr>`;}).join('')}</tbody></table></div></section>`;
}
// 만든 적 없거나 바뀐 파일은 바로 만들고, 바뀐 것이 없으면 '다시 만들 필요 없음'으로 안내(누르면 확인 후 제작)
function makeButton(t,kind,label){
  const st=fileStatus(t,kind);
  if(st==='none')return `<button class="btn primary small" data-make="${kind}">${label} 만들기</button>`;
  if(st==='changed')return `<button class="btn primary small" data-make="${kind}">다시 만들기 · 권장</button>`;
  return `<button class="btn small" data-make="${kind}">다시 만들기</button>`;
}
// i2MV AI 컷 계획의 검토 상태: 최종 영상을 만들기 전에 승인하지 않은 컷이 있는지 알린다.
export function planReview(t){
  const cuts=t.i2mv_plan?.cuts||[];if(!cuts.length)return null;
  const count=s=>cuts.filter(c=>c.status===s).length;
  return {total:cuts.length,approved:count('approved'),review:count('review'),planned:count('planned')+count('failed'),generating:count('generating'),pending:cuts.length-count('approved')};
}
function reviewLine(t){
  const r=planReview(t);if(!r)return '';
  if(!r.pending)return `<p class="file-state current"><span class="made">✓</span> AI 컷 ${r.total}개 모두 승인</p>`;
  return `<p class="make-missing">⚠ AI 컷 승인 ${r.approved}/${r.total}${r.review?` · 검토 대기 ${r.review}`:''}${r.planned?` · 그림 없음 ${r.planned}`:''}${r.generating?` · 그리는 중 ${r.generating}`:''}</p>`;
}
const stateLine=(t,kind)=>{const st=fileStatus(t,kind);return `<p class="file-state ${st}">${mark(st)} ${({none:'없음',current:'최신',changed:changedWhy(t,kind),imported:'PC 버전 영상'})[st]}</p>`;};
export function filesView(allTracks,t,uploadDraft=null){
  const list=fileList(allTracks,t?.id);
  const combine=`<section class="card combine-card"><div class="section-title"><div><h2>플레이리스트 · 여러 곡 합치기</h2></div></div>
  <div class="combine-grid"><div class="combine-pick">${(ready=>playlistTable(ready.filter(x=>hasProfile(x,combineKind.value)),ready.filter(x=>!hasProfile(x,combineKind.value)).length))(allTracks.filter(x=>x.master))}</div>
  <aside class="combine-side"><div id="playlistPicked" class="picked-list" aria-live="polite"></div>
  <div class="playlist-fields"><label class="select-field">형식<select id="playlistKind"><option value="lyric_wide" ${combineKind.value==='lyric_wide'?'selected':''}>가로형</option><option value="lyric" ${combineKind.value==='lyric'?'selected':''}>세로형</option></select></label><label class="select-field">플레이리스트 이름<input id="playlistName" type="text" maxlength="100" value="내맘플리"></label><label class="select-field">반복 횟수<input id="playlistLoops" type="number" value="1" min="1" max="100"></label><label class="select-field">곡 사이 페이드 · 초<input id="playlistFade" type="number" value="1" min="0" max="10" step=".5"></label></div>
  <p id="playlistCheck" class="hint" role="status"></p><button class="btn primary wide" data-action="playlist-start">플레이리스트 만들기</button></aside></div></section>`;
  const why=!t?'왼쪽 목록에서 곡을 고르면 열립니다':'영상 설정까지 마친 곡만 파일을 만들 수 있습니다';
  if(!t||!isDone(t))return `${pageBar(subTabs('files',[['list','곡별 파일 상태'],['track','선택한 곡 파일',why],['upload','업로드 준비',why],['combine','여러 곡 합치기'],['site','홈페이지 표시']]))}${pane('files','list',`${list}`)}${pane('files','combine',combine)}${siteList(allTracks)}`;
  const after=t.master_report?.after,coverKey=['album_cover','image','playlist_image','shorts_image'].find(k=>t[k]);
  // 한 화면에 다: 곡 이름·수치 한 줄, 음원·이미지 3칸, 영상 4칸
  const tile=(name,note,body,extra='')=>`<div class="file-tile"><div><strong>${name}</strong><small>${note}</small>${extra}</div><div class="row">${body}</div></div>`;
  const tiles=`<div class="file-tiles">${tile('WAV 완성 음원','무손실 · 24-bit / 48 kHz','<button class="btn primary small" data-download="master">↓ WAV</button><button class="btn small" data-action="replace-master">완성본 바꾸기</button>')}${tile('MP3','320 kbps · 음량·피크 검사 후 저장',`${t.mp3?'<button class="btn small primary" data-download="mp3">↓ MP3</button>':''}${makeButton(t,'mp3','MP3')}`,stateLine(t,'mp3'))}${coverKey?tile('앨범 커버 원본',`올린 그대로 · ${esc(String(t[coverKey]).split('.').pop().toUpperCase())}`,`<button class="btn small primary" data-download="${coverKey}">↓ 커버 원본</button>`):tile('앨범 커버','아직 없음','<button class="btn small" data-asset="album_cover">커버 등록</button>')}</div>`;
  return `${pageBar(subTabs('files',[['list','곡별 파일 상태'],['track','선택한 곡 파일'],['upload','업로드 준비'],['combine','여러 곡 합치기'],['site','홈페이지 표시']]))}${pane('files','list',list)}<div data-pane="files:track"><section class="card file-track"><div class="file-track-head"><h2>${esc(t.name)}</h2><span class="file-stats"><b>${after?.lufs??'—'}</b> LUFS <b>${after?.true_peak_db??'—'}</b> dBTP <b>${time(t.analysis.duration)}</b></span>${t.master_report?.imported?'<span class="hint">가져온 완성본</span>':''}<button class="text-link" data-track="${t.id}">스튜디오에서 설정 보기</button></div>
  <h3 class="file-sub">음원 · 이미지</h3>${tiles}<h3 class="file-sub">영상 파일</h3><div class="make-grid">${Object.entries(kindNames).map(([kind,label])=>`<div class="make-card"><h4>${label}</h4>${stateLine(t,kind)}${kind==='i2mv'?reviewLine(t):''}${(m=>m?`<p class="make-missing">⚠ ${esc(m.text)} 필요</p><button class="btn small" data-make="${kind}">${m.step==='lyrics'?'가사·자막으로 이동':'영상 설정으로 이동'}</button>`:`<div class="row make-row">${makeButton(t,kind,label)}${t['video_'+kind]?`<button class="btn small" data-watch="${media(t,'video_'+kind)}">${icon('play')} 보기</button><a class="text-link" href="${media(t,'video_'+kind,true)}">↓ MP4</a>`:''}</div>`)(videoMissing(t,kind))}</div>`).join('')}</div></section></div>
  ${pane('files','upload',uploadCard(t,uploadDraft))}
  ${pane('files','combine',combine)}
  ${siteList(allTracks)}`;
}
export function cleanupView(t,s){return `<section class="card cleanup-card"><div class="section-title"><div><h2>Deshimmer · AI 노이즈 정리</h2></div></div><div class="cleanup-modes">${[['gentle','약하게 · 권장'],['normal','보통'],['strong','강하게']].map(([key,label])=>`<button data-cleanup="${key}" class="${s.cleanup===key?'active':''}">${label}</button>`).join('')}</div><div class="row spread spaced"><button class="btn" data-action="cleanup" ${s.cleanup==='off'?'disabled':''}>Deshimmer 정리본 만들기</button></div><div class="listen-tabs spaced"><button data-listen="source" class="listen-tab">원본</button><button data-listen="cleaned" class="listen-tab" ${!t.cleaned?'disabled':''}>정리본</button><button data-listen="residual" class="listen-tab" ${!t.residual?'disabled':''}>제거 성분</button>${t.cleaned?`<span class="hint">마지막 정리: ${esc(({gentle:'약하게',normal:'보통',strong:'강하게'})[t.cleanup_rendered_mode]||'')}</span>`:''}</div></section>`;}
