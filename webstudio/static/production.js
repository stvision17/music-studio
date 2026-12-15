import {esc,media,time,flowStage,isDone,subTabs,pane} from './views.js';
import {previewLyrics,textStyle,STYLE_KEYS} from './image-preview.js';
import {lyricPreset,adaptProfile,layoutOf,placement,toPct,pt,px,sizeKeys} from './lyric-layout.js';
import {overlayChecks,fullFrame} from './screen-overlay.js';
export {lyricPreset,adaptProfile,placement,toPct};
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
export const profileDefaults={aspect:'9:16',resolution:'fhd',background:'mirror',cover_ratio:'1:1',size_unit:'pct',font:'hoonsGotic',font_size:pt(36),font_color:'#FFFFFF',bold:true,outline:px(2),outline_color:'#101018',shadow:px(2),shadow_color:'#000000',lyric_y:79,lines:1,neighbors:'current',captions:true,visualizer:'bars',visualizer_color:'#B8F4D2',visualizer_y:92,visualizer_shadow:px(4),visualizer_shadow_color:'#000000',visualizer_roundness:70,visualizer_width:70,layout_version:2,lyric_auto_layout:true,lyric_layout:'default',lyric_highlight:false,lyric_highlight_color:'',lyric_highlight_opacity:50,italic:false,lyric_x:null,lyric_fx_all:false,lyric_fx_current:true,visualizer_height:100,...Object.fromEntries(['title','subtitle'].flatMap(s=>Object.entries({color:null,bold:null,italic:false,outline:null,outline_color:null,shadow:null,shadow_color:null,band:false,band_color:'',band_opacity:50}).map(([k,v])=>[s+'_'+k,v]))),title:'',subtitle:'',title_show:true,subtitle_show:true,title_size:pt(38),title_y:10,title_x:50,title_font:'hoonsGotic SemiBold',subtitle_font:'Segoe UI',subtitle_size:pt(24),subtitle_x:50,subtitle_y:19,visualizer_thickness:px(4),visualizer_bars:48,visualizer_fill:60,clip_start:0,clip_duration:60,blur:10,darkness:.05,cover_scale:80,cover_x:null,cover_y:null};
export const kindNames={shorts:'쇼츠',playlist:'플레이리스트',lyric:'리릭 비디오',i2mv:'i2MV'};
// 영상 형식 탭. 'AI 영상'은 i2MV 컷으로 클립 영상을 만드는 탭(설정은 i2MV와 같이 씀)
export function videoTabs(kind){const tab=(key,name)=>`<button data-video-kind="${key}" class="${key===kind?'active':''}" aria-pressed="${key===kind}">${name}</button>`;
  // 결과물(곡 하나로 바로 만드는 영상)과 뮤직비디오(씬 구성 → AI 영상 순서로 만드는 작업)를 나눠 묶는다
  return `<div class="video-tabs"><span class="tab-group" role="group" aria-label="영상 결과물"><span class="tab-group-label">영상</span>${tab('shorts','쇼츠')}${tab('playlist','플레이리스트')}${tab('lyric','리릭 비디오')}</span><span class="tab-sep" aria-hidden="true"></span><span class="tab-group" role="group" aria-label="뮤직비디오 만들기"><span class="tab-group-label">뮤직비디오</span>${tab('i2mv','씬 구성')}<span class="tab-flow" aria-hidden="true">›</span>${tab('aimv','AI 영상')}</span></div>`;}
// 곡에 저장된 설정이 없으면 Instagram 기본값 칸을 그 곡의 설정처럼 쓴다(서버 profile()과 같은 규칙)
export function getProfile(t,kind){const own=t.video_profiles?.[kind],raw=own&&Object.keys(own).length?own:slots.presets?.instagram?.[kind],saved=raw&&Object.keys(raw).length?{visualizer_fill:null,...toPct(raw)}:{},legacy=t.legacy_video_settings?.[kind]||{},preserved={};for(const [old,key] of Object.entries({visualizer_width:'visualizer_width',visualizer_shadow_size:'visualizer_shadow',visualizer_shadow_color:'visualizer_shadow_color',visualizer_thickness:'visualizer_thickness'})){if(legacy[old]!=null)preserved[key]=legacy[old];}for(const section of ['title','subtitle'])for(const [old,key] of Object.entries({font:section+'_font',x:section+'_x',y:section+'_y',font_size_pt:section+'_size'})){if(legacy[section]?.[old]!=null)preserved[key]=legacy[section][old];}const legacyPct=toPct(preserved);delete legacyPct.size_unit;const p={...profileDefaults,...legacyPct,...(kind==='shorts'?{aspect:'9:16',font_size:pt(44),clip_duration:180}:{}),...saved};if(kind==='lyric'&&saved.layout_version!==2)Object.assign(p,lyricPreset(p.aspect));return adaptProfile(p,kind);}

const option=(key,label,values,p)=>`<label class="select-field">${label}<select data-video="${key}">${values.map(([v,l])=>`<option value="${esc(v)}" ${String(p[key])===v?'selected':''}>${esc(l)}</option>`).join('')}</select></label>`;
const number=(key,label,min,max,step,p,v=p[key],hold='')=>`<label class="select-field">${label}<input type="number" data-video="${key}" min="${min}" max="${max}" step="${step}" value="${v==null||v===''?'':sizeKeys.includes(key)?+Number(v).toFixed(2):v}"${hold?` placeholder="${hold}" data-nullable`:''}></label>`;
// 막대 굵기: 한 칸 대비 %. 비워 두면 예전 굵기(화면 기준 선 두께)를 그대로 쓴다.
const fillField=p=>`<label class="select-field">막대 굵기 · 칸 대비 %<input type="number" data-video="visualizer_fill" min="5" max="100" step="5" value="${p.visualizer_fill??''}" placeholder="예전 굵기"></label>`;
const color=(key,label,p,v=p[key])=>`<label class="select-field color-field">${label}<input type="color" data-video="${key}" value="${v}"></label>`;
// 현재 구절 음영: 색(비우면 글자색의 보색)과 불투명도
const check=(key,label,p,v=p[key])=>`<label class="hint row"><input type="checkbox" data-video="${key}" ${v?'checked':''}>${label}</label>`;
// 가사·제목·부제목 공통 글자 설정: 폰트 종류·크기·색·굵게·기울임·테두리(+색)·그림자(+색)·줄 음영, 그리고 가로·세로 위치
function styleFields(t,kind,p,s){
  const k=STYLE_KEYS[s],e=textStyle(t,kind,p,s),lyric=s==='lyric',spec=layoutOf(p.aspect,kind==='lyric'?p.lyric_layout:'default');
  const size=s==='subtitle'?[.5,15]:[1,15],yRange=lyric?(kind==='lyric'?[spec.captions[1]+3,spec.captions[3]-3]:[15,92]):s==='title'?[3,95]:[0,100];
  const xHold=lyric?(kind==='lyric'?'가사 영역 가운데':'가운데'):'';
  const hold=key=>lyric?'':'예전 설정';
  return `<div class="video-fields style-fields">${fontField(k.font,'폰트',e.font)}${number(k.size,'글자 크기 · 화면 %',size[0],size[1],.01,p,e.size)}${color(k.color,'글자 색상',p,e.font_color)}`
    +`<div class="style-checks">${check(k.bold,'굵게',p,e.bold)}${check(k.italic,'기울임',p,e.italic)}</div>`
    +`${number(k.outline,'테두리 두께 · 화면 %',0,1,.01,p,e.outline,hold())}${color(k.outline_color,'테두리 색상',p,e.outline_color)}${number(k.shadow,'그림자 두께 · 화면 %',0,1.5,.01,p,e.shadow,hold())}${color(k.shadow_color,'그림자 색상',p,e.shadow_color)}</div>`
    +`<div class="row spaced">${check(k.band,'줄 음영',p,e.band)}</div>${e.band?`<div class="video-fields band-fields"><label class="select-field color-field">음영 색${e.band_auto?' · 보색 자동':''}<input type="color" data-video="${k.band_color}" value="${e.band_color}"></label><label class="select-field">음영 불투명도 · ${Math.round(e.band_opacity)}%<input type="range" data-video="${k.band_opacity}" min="0" max="100" step="5" value="${e.band_opacity}"></label><button class="text-link" data-action="band-auto" data-key="${k.band_color}">보색으로</button></div>`:''}`
    +`<div class="video-fields spaced">${number(k.x,'가로 위치 · %',0,100,1,p,e.x??(lyric?'':50),xHold)}${number(k.y,'세로 위치 · %',yRange[0],yRange[1],1,p,e.y)}</div>`;
}
function asset(t,key,title,description){return `<div class="video-asset"><button class="asset-picture" data-asset="${key}" aria-label="${title}">${t[key]?`<img src="${media(t,key)}" alt="${title}">`:'<span>＋</span>'}</button><h3>${title}</h3><small>${description}</small><small class="hint asset-drop-hint">끌어 놓기 · 마우스를 올리고 Ctrl+V</small><button class="text-link" data-asset="${key}">${t[key]?'이미지 변경':'이미지 등록'}</button>${t[key]?`<button class="text-link" data-crop="${key}">비율 · 확대 · 위치 조정</button>`:''}</div>`;}
// 쇼츠 배포 기준 (YouTube 공식: 3분 이하 + 세로/정사각이면 Shorts, 1분 초과 Shorts는 저작권 클레임 시 전 세계 차단)
export function shortsWarnings(t,p){
  const duration=t.analysis?.duration||0,start=Math.min(p.clip_start,duration),length=Math.max(0,Math.min(p.clip_duration,duration-start)),out=[];
  if(p.aspect!=='9:16')out.push('가로형(16:9)은 YouTube Shorts로 분류되지 않습니다. 쇼츠는 9:16 세로로 만드세요.');
  if(length>60)out.push({info:true,text:`${Math.round(length)}초 쇼츠 · 1분을 넘는 Shorts는 저작권(Content ID) 클레임이 걸리면 전 세계에서 차단됩니다(YouTube 공식). 음원 유통사를 통해 Content ID에 등록한 곡이면 60초 하이라이트가 안전합니다.`});
  if(duration>180&&p.clip_duration>=180)out.push(`곡이 3분(${time(duration)})을 넘어 앞 180초만 사용합니다. 하이라이트 추천으로 구간을 고를 수도 있습니다.`);
  if(p.clip_start>=duration-1&&duration)out.push('시작 위치가 곡 끝에 너무 가깝습니다.');
  if(p.resolution!=='fhd')out.push('릴스·틱톡은 일반적으로 1080×1920을 권장합니다(비공식 기준).');
  return out;
}
function shortsGuide(t,p){
  const duration=t.analysis?.duration||0,start=Math.min(p.clip_start,duration),length=Math.max(0,Math.min(p.clip_duration,duration-start)),warnings=shortsWarnings(t,p);
  return `<div class="preset-row spaced"><span class="hint">배포 프리셋</span><button class="btn small" data-action="shorts-full">곡 전체 · 3분 이내</button><button class="btn small" data-action="shorts-highlight">60초 하이라이트 추천</button></div>
  <div class="video-fields spaced">${number('clip_start','시작 위치 · 초',0,Math.max(0,duration-1),.1,p)}${number('clip_duration','길이 · 초 (최대 180)',1,180,1,p)}</div>
  <p class="hint spaced">실제 구간 <strong>${time(start)} ~ ${time(start+length)}</strong> · ${Math.round(length)}초${start>0||start+length<duration-.05?' · 잘린 부분에 짧은 페이드 적용':' · 곡 전체'}</p>
  ${warnings.map(w=>typeof w==='string'?`<div class="notice warning">${esc(w)}</div>`:`<div class="notice">${esc(w.text)}</div>`).join('')}`;
}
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
    return `<div class="style-picker ref"><img src="${media(t,'ai_reference')}" alt="참고 이미지"><div><b>참고 이미지의 화풍을 따릅니다</b>${classBar}<small>분류에 따라 프롬프트의 첫 문장, 시점 표현(실사만 렌즈·심도), 반대 화풍 네거티브가 정해집니다. ${t.ai_reference_style?`화풍 예시 ‘${esc(styleLabel(s,t.ai_reference_style))}’를 참고 이미지로 쓰는 중입니다. `:''}참고 그림 자체는 생성 모델에 넘기지 않고 화풍 설명 글로만 따릅니다. 화풍을 직접 고르려면 ‘참고 이미지 사용’을 끄거나 참고 이미지를 지우세요.</small></div></div>`;}
  const groups=s.style_groups||[];
  if(!groups.length)return '<p class="hint">화풍 목록을 불러오는 중…</p>';
  const key=styleKey(style),current=groups.find(g=>g.styles.some(x=>x.key===key))||groups[0],sel=current.styles.find(x=>x.key===key)||current.styles[0],photo=current.key==='photo';
  return `<div class="style-picker"><div class="style-head"><span class="hint">화풍</span><div class="style-groups" role="tablist">${groups.map(g=>`<button type="button" role="tab" aria-selected="${g.key===current.key}" class="${g.key===current.key?'active':''}" data-${prefix}-group="${g.key}">${esc(g.label)}</button>`).join('')}</div>${photo?`<div class="style-focus"><span class="hint">촬영 중심</span>${Object.entries(s.focus||{person:'인물 중심',scene:'배경 중심'}).map(([k,l])=>`<button type="button" class="${focus===k?'active':''}" data-${prefix}-focus="${k}">${esc(l)}</button>`).join('')}</div>`:''}</div>
  <div class="style-tiles">${current.styles.map(x=>`<button type="button" class="style-tile ${x.key===sel.key?'active':''}" data-${prefix}-style="${x.key}" title="${esc(x.desc)}">${x.sample?`<img src="${x.sample}" alt="" loading="lazy">`:'<span class="no-sample">예시 준비 중</span>'}<b>${esc(x.label)}</b></button>`).join('')}</div>
  <div class="style-detail">${sel.sample?`<img src="${sel.sample}" alt="${esc(sel.label)} 예시 이미지">`:''}<div><b>${esc(sel.label)}${photo?` · ${focus==='person'?'인물 중심':'배경 중심'}`:''}</b><small>${esc(sel.desc)}${photo?(focus==='person'?' · 인물이 주인공, 85mm 인물 렌즈, 배경 흐림':' · 장소가 주인공, 광각, 인물은 작게'):''}</small><small class="hint">예시는 모든 화풍에서 같은 장면(해 질 녘 바닷가의 사람)을 그린 것입니다.</small>${sel.sample?`<button type="button" class="text-link" data-sample-ref="${sel.key}">이 예시를 참고 이미지로 쓰기</button>`:''}</div></div></div>`;
}
// ---------- AI 이미지: Codex(내장 이미지 생성) 또는 ComfyUI(로컬 Qwen Image 2.1 Turbo) ----------
export const engineNames={codex:'Codex',comfy:'ComfyUI',claude:'Claude'};
// 생성 시점에 어떤 엔진인지 보이도록: 엔진 선택 버튼 + 엔진별 안내 + 후보·그림마다 엔진 표시
export function engineInfo(s,engine,scene=false){
  if(engine==='comfy'){const c=s.comfy||{};return !c.model?`ComfyUI 워크플로(${c.workflow||'Qwen'})의 모델 파일을 찾을 수 없습니다.`:`ComfyUI · ${c.model_name||'Qwen Image 2.1 Turbo'} · 이 PC의 GPU로 한 장에 30초 안팎. Claude가 ${scene?'설명을 영어 지시문으로 옮기고':'가사를 읽고 영어 지시문을 쓰고'}, ComfyUI가 그립니다. 참고 이미지는 화풍(색감·질감·빛)만 글로 옮겨 따르고, 그림 속 인물·구도는 따르지 않습니다.`;}
  return !s.codex?'Codex CLI를 찾을 수 없어 그릴 수 없습니다.':`Codex · ${s.codex_model||''} · 내장 이미지 생성. ${scene?'설명을 명세로 정리해':'가사를 읽고 명세를 써서'} 그립니다. 한 장에 1~3분, GPU는 쓰지 않으며 Codex 계정 사용량에서 차감됩니다.`;
}
// 그림 엔진은 ComfyUI 가동 여부로 정해진다: 가동 중 → ComfyUI만, 꺼짐 → Codex만, 켜는·끄는 중 → 잠시 둘 다 멈춤
export function activeEngine(c){return !c?'codex':c.state==='running'?'comfy':c.state==='stopped'?'codex':null;}
export function engineReady(s,engine){return engine==='comfy'?!!s.comfy?.model:engine==='codex'?!!s.codex:false;}
export function engineBar(c,drawing=false){
  if(!c)return '<div class="engine-bar codex" role="status"><span class="engine-dot"></span><div><b>✧ Codex로 그립니다</b><small>ComfyUI 생성은 꺼져 있습니다.</small></div></div>';
  const rows={
    running:['comfy','◎ ComfyUI 가동 중 · ComfyUI로 그립니다','Codex 생성은 꺼져 있습니다. Codex로 그리려면 ComfyUI를 종료하세요.','<button class="btn small" data-comfy="stop">■ ComfyUI 종료</button>'],
    stopped:['codex','✧ Codex로 그립니다 · ComfyUI 꺼짐','ComfyUI를 가동하면 이 PC의 GPU(Qwen Image 2.1)로 그리고, 그동안 Codex 생성은 꺼집니다.','<button class="btn small comfy-start" data-comfy="start">▶ ComfyUI 가동</button>'],
    starting:['busy','ComfyUI 시작 중…','백그라운드에서 켜고 있습니다(보통 10초~1분). 켜지면 ComfyUI로 그릴 수 있습니다.','<button class="btn small" disabled>시작 중…</button>'],
    stopping:['busy','ComfyUI 종료 중…','끝나면 Codex로 그릴 수 있습니다.','<button class="btn small" disabled>종료 중…</button>']};
  let [cls,title,sub,button]=rows[c.state]||rows.stopped;
  // 그림 작업 중에는 엔진이 바뀌지 않도록 가동·종료를 막는다(서버도 같은 규칙).
  if(drawing&&['running','stopped'].includes(c.state)){button=button.replace('<button ','<button disabled title="그림 작업이 끝난 뒤 누를 수 있습니다" ');sub+=' 지금은 그림 작업이 진행 중이라 끝난 뒤 바꿀 수 있습니다.';}
  return `<div class="engine-bar ${cls}" role="status"><span class="engine-dot"></span><div><b>${title}</b><small>${sub}${c.error?` · ⚠ ${esc(c.error)}`:''}</small></div>${button}</div>`;
}
const aiTargets={shorts:[['shorts_image','쇼츠 배경']],playlist:[['playlist_image','플레이리스트 배경']],lyric:[['album_cover','앨범 커버 · 1:1'],['lyric_background','고정 배경']],i2mv:[['i2mv_scene','i2MV 장면']]};
export function aiTargetOf(kind,target){const list=aiTargets[kind]||[];return list.some(([k])=>k===target)?target:list[0]?.[0];}
export function aiTargetLabel(kind,target){return (aiTargets[kind]||[]).find(([k])=>k===target)?.[1]||'';}
export function aiDefaults(kind){return {target:aiTargets[kind]?.[0]?.[0],style:'watercolor',focus:'scene',notes:'',description:'',slot:0,count:2,use_reference:true};}
export function aiCard(t,kind,ai){
  if(!aiTargets[kind])return '';
  const s=ai.status||{},f=ai.form,targets=aiTargets[kind],target=targets.some(([k])=>k===f.target)?f.target:targets[0][0];
  const list=(t.ai_images||[]).filter(c=>c.target===target);
  const scene=target==='i2mv_scene',slots=ai.slots||[],engine=activeEngine(ai.comfy),ready=engineReady(s,engine);
  if(!scene)return designCard(t,kind,ai,s,f,targets,target,list,engine,ready);
  const note=!s.loaded?'상태 확인 중…':engine?engineInfo(s,engine,scene):'ComfyUI를 켜거나 끄는 중입니다. 잠시 뒤 그릴 수 있습니다.';
  return `<section class="ai-card"><div class="section-title"><div><h2>AI 이미지 만들기 · ${kindNames[kind]}</h2><small>${scene?'원하는 장면을 한글로 적으면 화풍·참고 이미지를 반영해 그립니다. 가사는 쓰지 않습니다.':'가사를 읽고 곡에 어울리는 배경을 그립니다.'} 제목·글자는 넣지 않습니다. 창을 닫아도 작업은 계속되고, 완성되면 후보가 여기에 나타납니다.</small></div></div>
  ${scene?`<label class="select-field">원하는 이미지 · 한글로 자세히<textarea data-ai="description" rows="3" maxlength="500" placeholder="예: 비 오는 밤, 불 켜진 작은 카페 창가에 앉은 사람의 뒷모습. 유리창에 빗방울과 거리 불빛이 번진다.">${esc(f.description)}</textarea></label>`:''}
  <div class="video-fields">${targets.length>1?`<label class="select-field">적용할 곳<select data-ai="target">${targets.map(([k,l])=>`<option value="${k}" ${k===target?'selected':''}>${l}</option>`).join('')}</select></label>`:''}
  <label class="select-field">후보 수<select data-ai="count">${[1,2,3,4].map(n=>`<option value="${n}" ${n===Number(f.count)?'selected':''}>${n}장</option>`).join('')}</select></label></div>
  ${scene?`<label class="select-field spaced">넣을 가사 구간<select data-ai="slot">${slots.length?slots.map((x,i)=>`<option value="${i}" ${i===Number(f.slot)?'selected':''}>${String(i+1).padStart(2,'0')} · ${time(x.start)} · ${x.gap?`♪ 간주 ${Math.round(x.end-x.start)}초`:esc(x.text.replace(/\n/g,' ').slice(0,40))}</option>`).join(''):'<option value="0">가사 구간 정보를 불러오는 중…</option>'}</select></label>`:`<label class="select-field spaced">원하는 요소 · 피할 요소 (선택)<input type="text" data-ai="notes" maxlength="500" value="${esc(f.notes)}" placeholder="예: 바다와 노을, 사람 뒷모습만 / 도시 풍경은 피하기"></label>`}
  <div class="ai-reference spaced">${t.ai_reference?`<img src="${media(t,'ai_reference')}" alt="참고 이미지"><div><strong>참고 이미지${t.ai_reference_style?` <small class="hint">화풍 예시 · ${esc(styleLabel(s,t.ai_reference_style))}</small>`:''}</strong><label class="hint row"><input type="checkbox" data-ai="use_reference" ${f.use_reference?'checked':''}>화풍·색감 참고하기</label><div class="row"><button class="text-link" data-asset="ai_reference">변경</button><button class="text-link quiet-link" data-action="ai-reference-clear">지우기</button></div></div>`:`<button class="btn small" data-asset="ai_reference">＋ 참고 이미지 등록 (선택)</button><small>참고 이미지가 있으면 화풍 대신 참고 이미지의 화풍·색감을 따릅니다.</small>`}</div>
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
  const who=engine?engineNames[engine]:'엔진 전환 중',note=!s.loaded?'상태 확인 중…':engine?engineInfo(s,engine,false):'ComfyUI를 켜거나 끄는 중입니다. 잠시 뒤 그릴 수 있습니다.';
  const writing=!!ai.writing;
  return `<section class="ai-card design-card"><div class="section-title"><div><h2>AI 이미지 만들기 · ${kindNames[kind]}</h2><small>원하는 장면·무드를 적고, 참고 이미지(베이스·소품·사람)를 붙여 그립니다. 제목·글자는 넣지 않습니다. 창을 닫아도 작업은 계속되고, 완성되면 후보가 여기에 나타납니다.</small></div></div>
  <div class="video-fields">${targets.length>1?`<label class="select-field">적용할 곳<select data-ai="target">${targets.map(([k,l])=>`<option value="${k}" ${k===target?'selected':''}>${l}</option>`).join('')}</select></label>`:''}
  <label class="select-field">후보 수<select data-ai="count">${[1,2,3,4].map(n=>`<option value="${n}" ${n===Number(f.count)?'selected':''}>${n}장</option>`).join('')}</select></label></div>
  <div class="select-field spaced design-scene"><div class="mv-scene-head"><span>장면 설명 · 원하는 무드 (한글)</span>${d.spec_stale?'<b class="mv-stale">수정됨 · 다음 그리기 때 이 설명으로 프롬프트를 새로 씁니다</b>':''}</div><textarea data-design="scene_ko" data-design-target="${target}" rows="3" maxlength="500" aria-label="장면 설명" placeholder="예: 비 갠 저녁, 젖은 골목에 가로등 불빛이 번지고 우산을 든 사람이 멀리 걸어간다. 쓸쓸하지만 따뜻한 느낌.">${esc(scene)}</textarea></div>
  <div class="row design-write"><button class="btn small" data-action="design-prompt" data-design-target="${target}" ${busy||writing?'disabled':''}>${writing?'프롬프트 쓰는 중…':'✎ Claude로 프롬프트 쓰기'}</button><small class="hint">${scene.trim()?'적은 설명을 영어 프롬프트로 씁니다.':'비워 두면 가사를 읽고 장면을 제안한 뒤 프롬프트를 씁니다.'}</small></div>
  <details class="mv-spec spaced" ${spec?'open':''}><summary>프롬프트 · 영어 명세${spec?d.spec_edited?' · 직접 고침':'':' (없음 · 그릴 때 장면 설명으로 작성)'}</summary><textarea data-design="spec" data-design-target="${target}" class="mono" rows="10" maxlength="6000" aria-label="영어 프롬프트">${esc(spec)}</textarea><small>칸을 벗어나면 저장되고 다음 그리기부터 그대로 쓰입니다. 화풍을 바꾸면 직접 고치지 않은 프롬프트는 새 화풍으로 맞춰집니다.</small></details>
  <div class="mv-refs spaced ${baseUrl||chosen.length?'on':''}"><div class="mv-refs-head"><b>참고 이미지</b><button class="text-link" data-action="design-refs" data-design-target="${target}">＋ 참고 이미지</button></div>${baseUrl||chosen.length?`<div class="mv-refs-list">${baseUrl?`<span class="mv-chip on"><img src="${baseUrl}" alt=""><small>베이스</small><button class="mv-chip-x" data-action="design-base-clear" data-design-target="${target}" aria-label="베이스 빼기">×</button></span>`:''}${chosen.map(c=>`<span class="mv-chip on"><img src="${castUrl(c)}" alt=""><small>${REF_KO[c.kind||'person']}</small>${esc(c.name)}<button class="mv-chip-x" data-action="design-char-drop" data-design-target="${target}" data-char="${c.id}" aria-label="${esc(c.name)} 빼기">×</button></span>`).join('')}</div><small>그리면 이 참고 이미지로 그립니다.</small>`:'<small>없음 · 배경·구도(베이스), 소품, 사람 그림을 넣으면 그 모습대로 그립니다.</small>'}</div>
  <div class="ai-reference spaced">${t.ai_reference?`<img src="${media(t,'ai_reference')}" alt="화풍 참고 이미지"><div><strong>곡 전체 화풍 참고${t.ai_reference_style?` <small class="hint">화풍 예시 · ${esc(styleLabel(s,t.ai_reference_style))}</small>`:''}</strong><label class="hint row"><input type="checkbox" data-ai="use_reference" ${f.use_reference?'checked':''}>화풍·색감 참고하기</label><div class="row"><button class="text-link" data-asset="ai_reference">변경</button><button class="text-link quiet-link" data-action="ai-reference-clear">지우기</button></div></div>`:`<button class="btn small" data-asset="ai_reference">＋ 화풍 참고 이미지 (선택)</button><small>화풍(색감·질감·빛)만 따르고 그림 속 내용은 따르지 않습니다.</small>`}</div>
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
function coverFields(p){const spec=layoutOf(p.aspect,p.lyric_layout),at=v=>String(+(v*100).toFixed(1));return `${number('cover_x','커버 가로 위치 · %',0,100,.5,p,p.cover_x,at(spec.cover[0]))}${number('cover_y','커버 세로 위치 · %',0,100,.5,p,p.cover_y,at(spec.cover[1]))}`;}
// 기본값 칸: 공통(형식별 예전 기본값) + 플랫폼별(YouTube·Instagram·TikTok). 저장한 칸은 서버(작업 공간)에 남는다
export const PLATFORMS=[['common','공통'],['youtube','YouTube'],['instagram','Instagram'],['tiktok','TikTok']];
export const slots={common:{},presets:{}},slotPick={value:'instagram'};
export function syncSlots(state){slots.common=state.video_defaults||{};slots.presets=state.video_presets||{};}
export const slotName=platform=>PLATFORMS.find(([k])=>k===platform)?.[1]||platform;
export const slotValue=(kind,platform,sub)=>{const s=(platform==='common'?slots.common:slots.presets[platform])||{};return kind==='lyric'&&sub?.trim()&&s.lyric_subtitle||s[kind];};
function slotControls(kind){return `<label class="select-field inline-slot">기본값 칸<select id="defaultSlot">${PLATFORMS.map(([k,name])=>`<option value="${k}" ${slotPick.value===k?'selected':''}>${name} ${kindNames[kind]} · ${slotValue(kind,k)?'저장됨':'비어 있음'}</option>`).join('')}</select></label><button class="btn" data-action="video-default-set" title="지금 화면의 설정(제목·부제 글자와 쇼츠 구간 제외)을 고른 칸에 저장합니다">기본값 저장</button><button class="btn" data-action="video-default-apply" title="고른 칸에 저장해 둔 기본값을 이 곡 설정 화면에 채웁니다">기본값 불러오기</button>`;}
function reelsFields(p){const portrait=p.aspect==='9:16';return `<div class="video-fields spaced"><label class="select-field">화면 가림 피하기<select data-video="lyric_layout" ${portrait?'':'disabled'}><option value="default" ${p.lyric_layout!=='reels'?'selected':''}>사용 안 함 · 기본 배치</option><option value="reels" ${p.lyric_layout==='reels'&&portrait?'selected':''}>Instagram 릴스 · 버튼·설명 자리 비우기</option></select></label></div><p class="hint spaced">${portrait?'릴스 배치는 위쪽 메뉴, 아래쪽 계정·설명, 오른쪽 버튼 자리를 피한 추천 위치로 제목·커버·가사·시각화를 옮깁니다. 옮긴 뒤에도 위치는 자유롭게 바꿀 수 있고, 미리보기의 릴스 화면을 보면서 맞추면 됩니다.':'화면 가림 피하기는 9:16 세로 화면에서만 씁니다.'}</p>`;}
function previewCard(t,kind,ratio,cues,previewIndex,p){return `<section class="card"><div class="section-title"><h3>이미지 미리보기</h3><span class="pill">즉시 반영</span></div>${p?.aspect==='9:16'?overlayChecks():''}<div class="render-preview" style="aspect-ratio:${ratio}"><canvas id="imagePreview" role="img" aria-label="${kindNames[kind]} 이미지 배치 미리보기"></canvas></div><p id="imagePreviewStatus" class="hint spaced" role="status"></p><label class="select-field spaced">미리볼 가사<select id="previewLyric" ${!cues.length?'disabled':''}>${cues.length?cues.map((line,i)=>`<option value="${i}" ${i===previewIndex?'selected':''}>${i+1}. ${esc(line.replace(/\n/g,' ').slice(0,55))}</option>`).join(''):'<option>가사를 등록해 주세요</option>'}</select></label><p class="hint spaced preview-hint">${kind==='i2mv'?'고른 가사 시점의 장면 위에 가사·제목·시각화를 얹어 보여 줍니다. ':''}설정을 바꾸면 바로 반영되는 정지 화면입니다. 막대 시각화는 영상에서 재생 구간에 따라 움직입니다.</p>${aiTargets[kind]&&kind!=='i2mv'?`<button class="btn wide spaced" data-action="ai-open">✧ AI 이미지 만들기${(t.ai_images||[]).length?` <span class="hint">후보 ${(t.ai_images||[]).length}</span>`:''}</button>`:''}</section>`;}
// 영상 설정의 저장·다음(미리보기 열 맨 위, 씬 구성은 검토 막대 오른쪽 끝)
export function videoActions(t,small=false){return small?`<div class="video-actions in-dock"><button class="btn small primary" data-action="finish-flow" title="설정을 저장하고 파일 제작으로 갑니다"><span class="long">${isDone(t)?'파일 제작으로 ▶':'작업 완료 ✓'}</span><span class="short">완료 ▶</span></button></div>`:`<div class="video-actions card step-actions"><button class="btn wide" data-action="save-video">설정 저장</button><button class="btn primary wide" data-action="finish-flow">${isDone(t)?'저장 · 파일 제작으로':'저장 · 작업 완료 ✓'}</button></div>`;}
export function videoView(t,kind,p,previewIndex=0,ai={status:{},form:aiDefaults(kind)}){
  const cues=previewLyrics(t);
  const ratio=p.aspect==='9:16'?'9 / 16':'16 / 9';
  return `${videoTabs(kind)}
  <div class="studio-grid production-grid ${kind==='i2mv'?'single':''}"><div>${subTabs('video',[['screen',kind==='i2mv'?'씬 구성':'화면 · 배경'],['lyric','가사'],['title','제목'],['subtitle','부제목'],['viz','오디오 시각화']])}<div data-pane="video:screen"><section class="card">${kind==='i2mv'?'':`<div class="section-title"><div><h2>${kindNames[kind]} 설정</h2><small>음원별 · 형식별로 따로 저장됩니다.</small></div></div>`}
  ${kind==='i2mv'?'<section id="i2mvEditor">장면 구간 불러오는 중…</section><button class="text-link spaced" data-asset="album_cover">기본 이미지 · 앨범 커버 등록/변경</button>':kind==='lyric'?`<p class="hint spaced">세로형은 커버 아래에 큰 가사, 가로형은 왼쪽 커버와 넓은 가사 영역. 화면 비율에 맞춰 구성이 전환됩니다.</p><div class="video-fields">${option('background','배경 방식',[['mirror','미러 배경 · 커버를 확대하고 흐리게'],['fixed','고정 배경 · 별도 이미지']],p)}${option('cover_ratio','앨범 커버 형태',[['original','원래 비율 유지'],['1:1','1:1 · 정사각'],['16:9','16:9 · 가로'],['9:11','9:11 · 세로'],['4:3','4:3 · 가로'],['3:4','3:4 · 세로'],['9:16','9:16 · 세로'],['6:4','6:4 · 가로 사진'],['4:6','4:6 · 세로 사진']],p)}</div><div class="asset-grid spaced">${asset(t,'album_cover','앨범 커버','선택한 비율을 유지해 화면에 맞춥니다. 커버는 홈페이지에도 표시됩니다.')}${p.background==='fixed'?asset(t,'lyric_background','고정 배경','커버와 다른 이미지를 등록하세요.'):''}</div><div class="video-fields spaced">${number('blur','미러 배경 흐림',5,80,1,p)}${number('darkness','배경 어둡기 · 0~0.85',0,.85,.05,p)}${number('cover_scale','커버 크기 · 배치 대비 %',35,150,5,p)}${coverFields(p)}</div>`:`<div class="asset-grid">${asset(t,kind+'_image',kindNames[kind]+' 배경','다른 형식의 이미지와 독립적으로 저장됩니다.')}</div>`}
  <div class="divider"></div><div class="video-fields">${option('aspect','영상 형태',[['9:16','9:16 · 세로'],['16:9','16:9 · 가로']],p)}${option('resolution','출력 해상도',[['fhd','Full HD · 1080p'],['hd','HD · 720p']],p)}</div><p class="hint spaced">Full HD는 가로 1920×1080 / 세로 1080×1920입니다. 작은 이미지는 고품질 보간으로 확대합니다.</p>${kind==='shorts'?shortsGuide(t,p):`<div class="preset-row spaced"><span class="hint">배포 프리셋</span><button class="btn small" data-action="preset-youtube">YouTube 일반 · 16:9 Full HD</button>${kind==='lyric'?'<button class="btn small" data-action="preset-reels">Instagram 릴스 · 9:16 Full HD</button>':''}</div>${kind==='lyric'?reelsFields(p):''}`}</section></div>
  ${kind==='i2mv'?'<div class="i2mv-style-grid"><div>':''}<section class="card" data-pane="video:lyric"><div class="section-title"><h2>가사</h2>${check('captions','가사 표시',p)}</div>${styleFields(t,kind,p,'lyric')}<h3 class="style-sub">가사만</h3><div class="video-fields">${option('lines','한 구절 최대 줄 수',[['1','1줄'],['2','2줄'],['3','3줄']],p)}${option('neighbors','가사 전환',[['current','현재 구절만'],['next','현재 + 다음 구절'],['both','이전 · 현재 · 다음'],['stack','5구절 · 스크롤']],p)}</div><div class="row spaced">${check('lyric_fx_all','전체 가사에 음영 · 그림자',p)}${check('lyric_fx_current','표시 구절에 음영 · 그림자',p)}${kind==='lyric'?check('lyric_auto_layout','비율에 맞춰 가사 위치 자동',p):''}</div>${kind==='lyric'?'<button class="text-link spaced" data-action="lyric-preset">추천 배치 · 큰 가사 적용</button>':''}<p class="hint spaced">가사는 <button class="text-link" data-step="lyrics">가사·자막 단계</button>에서 편집합니다.</p></section>
  <div data-pane="video:title"><section class="card"><div class="section-title"><h2>제목</h2>${check('title_show','제목 표시',p)}</div><label class="select-field">제목 글자<input type="text" data-video="title" maxlength="160" value="${esc(p.title)}" placeholder="${esc(t.name)}"></label>${styleFields(t,kind,p,'title')}</section></div>
  <div data-pane="video:subtitle"><section class="card"><div class="section-title"><h2>부제목</h2>${check('subtitle_show','부제목 표시',p)}</div><label class="select-field">부제목 글자<input type="text" data-video="subtitle" maxlength="200" value="${esc(p.subtitle)}" placeholder="내맘플리 · hoon's music studio"></label>${styleFields(t,kind,p,'subtitle')}</section></div>
  <section class="card" data-pane="video:viz"><div class="section-title"><h2>오디오 시각화</h2></div><p class="hint">크기는 모두 화면 짧은 변(가로 영상은 높이, 세로 영상은 너비) 대비 %라서 해상도가 달라도 같은 비율로 나옵니다.</p><div class="video-fields spaced">${option('visualizer','시각화',[['bars','대칭 막대 · 위아래'],['columns','막대그래프 · 위로'],['wave','오디오 파형'],['none','사용 안 함']],p)}${color('visualizer_color','시각화 색상',p)}${number('visualizer_y','시각화 세로 위치 · %',5,97,1,p)}${number('visualizer_width','시각화 가로 넓이 · %',5,100,1,p)}${number('visualizer_height','막대 높이 최대 · 기본 대비 %',20,300,10,p)}</div><details class="advanced"><summary>시각화 스타일 · 모서리와 그림자</summary><div class="video-fields spaced">${number('visualizer_bars','막대 수 · 8~64개',8,64,2,p)+fillField(p)+number('visualizer_thickness','선 두께 · 화면 % (파형)',.05,3,.01,p)}${number('visualizer_roundness','막대 모서리 둥글기 · %',0,100,5,p)}${number('visualizer_shadow','시각화 그림자 · 화면 % · 0이면 끄기',0,1.5,.01,p)}${color('visualizer_shadow_color','시각화 그림자 색상',p)}</div></details><p class="hint spaced">막대는 낮은 음이 중앙, 높은 음이 양옆에 대칭으로 표시됩니다. 막대그래프는 기준선에서 위로 올라옵니다.</p></section>
  ${kind==='i2mv'?`</div><aside class="video-preview-column i2mv-preview" data-pane-hide="video:screen">${previewCard(t,kind,ratio,cues,previewIndex,p)}</aside></div>`:''}
  <div class="row spaced"><button class="text-link" data-action="video-defaults" title="제목 hoonsGotic SemiBold, 가사 hoonsGotic, 미러 흐림 10, 어둡기 0.05, 한 줄">추천 글꼴·배경 한 번에 적용</button></div><div class="bottom-actions">${kind==='i2mv'?'<button class="btn" data-action="save-video">설정 저장</button>':''}${slotControls(kind)}${kind==='i2mv'?`<button class="btn primary" data-action="finish-flow">${isDone(t)?'저장 · 파일 제작으로':'저장 · 작업 완료 ✓'}</button>`:''}</div></div>
  ${kind==='i2mv'?'':`<aside class="right-column video-preview-column">${videoActions(t)}${previewCard(t,kind,ratio,cues,previewIndex,p)}</aside>`}</div>`;
}
export function lyricsView(track, capabilities) {
  return `<section class="card timing-card" id="timingEditor">
    <div class="section-title timing-heading"><div><h2>자막 타이밍</h2><small>음악을 들으면서 구절의 시작과 끝을 맞추세요.</small></div><div class="timing-save"><p class="hint" role="status" data-timing-status></p><button class="btn" data-timing="upload-srt" title="Suno에서 받은 .srt 파일을 그대로 불러옵니다">⤒ SRT 파일 올리기</button><input type="file" accept=".srt,text/plain" data-timing-file hidden><button class="btn" data-action="save-text">가사 · 자막 저장</button><button class="btn primary" data-step="video" data-advance="1">다음 · 영상 설정</button></div></div>
    <div class="timing-transport">
      <button class="btn primary timing-play" data-timing="play" aria-label="재생">▶ 재생</button>
      <span data-timing-clock class="mono timing-clock">00:00.000</span><small data-timing-duration></small>
      <label>속도 <select data-timing-rate aria-label="재생 속도"><option value=".75">0.75×</option><option value="1" selected>1×</option><option value="1.25">1.25×</option></select></label>
      <label>파형 <select data-timing-zoom aria-label="파형 확대"><option value="1">전체</option><option value="2">2×</option><option value="4">4×</option><option value="8">8×</option><option value="16">16×</option></select></label>
    </div>
    <div class="timing-live" data-timing-live>재생하면 현재 가사가 여기에 표시됩니다.</div>
    <fieldset class="timing-tools" data-timing-tools>
      <div class="timing-scroll" data-timing-scroll>
        <div class="timing-rail" data-timing-rail>
          <div class="timing-ruler" data-timing-ruler aria-hidden="true"></div>
          <svg class="timing-wave" data-timing-wave viewBox="0 0 1200 100" preserveAspectRatio="none" aria-hidden="true"></svg>
          <div data-timing-blocks class="timing-blocks"></div><i data-timing-head class="timing-head"></i>
        </div>
      </div>
      <div class="timing-caption"><small>파형을 클릭해 재생 위치를 옮기고, 자막 블록이나 양 끝을 드래그해 조절하세요.</small><button type="button" class="text-link" data-timing="locate">재생 위치 보기</button></div>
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
            <div class="timing-actions timing-audition"><button class="btn" data-timing="audition">▶ 구절 듣기</button><label><input type="checkbox" data-timing-loop> 반복</label></div>
            <div class="timing-boundary"><label><input type="checkbox" data-timing-link checked> 맞닿은 구절의 경계 함께 조절</label><small>I 시작 · O 종료 · 스페이스 재생</small></div>
          </fieldset>
          <div class="timing-offset">
            <label>이동 간격 <select data-timing-delta aria-label="이동 간격"><option value="10">0.01초</option><option value="50">0.05초</option><option value="100" selected>0.1초</option><option value="250">0.25초</option><option value="1000">1초</option></select></label>
            <label><input type="checkbox" data-timing-all> 전체 자막</label>
            <div class="timing-actions"><button class="btn small" data-timing="earlier" data-needs-cue>← 당기기</button><button class="btn small" data-timing="later" data-needs-cue>밀기</button></div>
          </div>
        </div>
      </div>
      <details class="advanced timing-advanced"><summary>원본 가사 · 자동 배치</summary>
        <label class="select-field spaced">원본 가사<textarea id="lyrics" rows="6" placeholder="한 줄에 한 구절씩 입력하세요.">${esc(track.lyrics)}</textarea></label>
        <div class="timing-actions spaced"><label class="select-field">가사 언어<select id="language"><option value="auto">자동 선택</option><option value="ko">한국어</option><option value="ja">일본어</option><option value="en">영어</option></select></label><button class="btn" data-action="align" ${capabilities.alignment ? '' : 'disabled'}>✧ 가사 자동 배치</button></div>
      </details>
      <details class="advanced timing-advanced"><summary>SRT 붙여넣기 · 내보내기</summary>
        <label class="select-field spaced">SRT<textarea id="srt" class="mono" rows="7" placeholder="00:00:01,000 --> 00:00:04,000">${esc(track.srt)}</textarea></label>
        <div class="timing-actions spaced"><button class="btn small" data-timing="apply-srt">표에 적용</button><button class="text-link" data-timing="reset-srt">표의 내용으로 복원</button><button class="btn small" data-download="srt">↓ SRT 다운로드</button><button class="btn small" data-download="lrc">↓ LRC 다운로드</button></div>
      </details>
    </fieldset>
  </section>`;
}

// ---------- 업로드 준비: 썸네일 + 문구 초안 ----------
const CHANNEL_LINKS=['▶ YouTube https://www.youtube.com/@내맘Ply','▶ AI 뮤직타운 https://www.aimusictown.com/creators/hoons','▶ Suno https://suno.com/@hoons81'];
export const uploadLimits={title:100,description:5000,tags:500};
export const platformNames={youtube:'YouTube 일반',shorts:'YouTube Shorts',social:'릴스 · 틱톡'};
export function uploadTemplate(t,platform){
  const name=t.name,intro=(t.description||'').trim(),lyrics=(t.lyrics||'').trim();
  const firstLines=lyrics.split(/\n+/).map(s=>s.trim()).filter(Boolean).slice(0,2).join('\n');
  if(platform==='social')return {platform,title:'',tags:'',description:[`${name} 🎧 내맘플리`,intro,firstLines,'#내맘플리 #AI음악 #Suno #음악추천'].filter(Boolean).join('\n\n')};
  if(platform==='shorts')return {platform,title:`${name} #Shorts`.slice(0,100),tags:'내맘플리, AI음악, Suno, Shorts',description:[intro||`${name} · 내맘플리`,firstLines,'전체 곡은 채널에서 들어 보세요.',CHANNEL_LINKS.join('\n'),'#Shorts #내맘플리 #AI음악'].filter(Boolean).join('\n\n')};
  return {platform,title:`${name} | 내맘플리`.slice(0,100),tags:`내맘플리, AI음악, Suno, ${name}, 플레이리스트`.slice(0,500),
    description:[intro,`🎧 ${name}\nby 내맘플리 · hoon's music studio`,lyrics?`[가사]\n${lyrics}`:'','Made with Suno AI · Mastered in hoon\'s music studio',CHANNEL_LINKS.join('\n'),'#내맘플리 #AI음악 #Suno'].filter(Boolean).join('\n\n').slice(0,5000)};
}
const counter=(value,limit)=>`<small class="char-count ${value.length>limit?'over':''}" data-count-for>${value.length.toLocaleString()} / ${limit.toLocaleString()}자</small>`;
function uploadCard(t,draft){
  const saved=t.upload_text,text=draft||saved||uploadTemplate(t,'youtube'),platform=text.platform||'youtube';
  const thumb=t.thumbnail?`<img src="${media(t,'thumbnail')}" alt="${esc(t.name)} 썸네일">`:'<span>썸네일 없음</span>';
  return `<section class="card upload-card"><div class="section-title"><div><h2>업로드 준비</h2><small>썸네일과 제목·설명·태그 초안을 만들어 복사해 쓰세요. 템플릿 기반이며 자동 업로드는 하지 않습니다.</small></div><span class="pill">${draft?'저장 안 됨':saved?'저장됨':'초안'}</span></div>
  <div class="upload-grid"><div><div class="thumb-preview">${thumb}</div><div class="row spaced">${makeButton(t,'thumbnail','썸네일')}${t.thumbnail?'<button class="text-link" data-download="thumbnail">↓ JPG</button>':''}</div>${stateLine(t,'thumbnail')}<p class="hint spaced">1280×720 · 앨범 커버와 곡 제목으로 만듭니다. 리릭 비디오의 제목 폰트를 사용합니다.</p></div>
  <div><div class="target-options">${Object.entries(platformNames).map(([k,l])=>`<button data-upload-platform="${k}" class="${platform===k?'selected':''}">${l}</button>`).join('')}</div>
  ${platform==='social'?'':`<label class="select-field">제목 ${counter(text.title,uploadLimits.title)}<input type="text" data-upload="title" value="${esc(text.title)}"></label>`}
  <label class="select-field spaced">${platform==='social'?'캡션':'설명'} ${counter(text.description,uploadLimits.description)}<textarea data-upload="description" rows="9">${esc(text.description)}</textarea></label>
  ${platform==='social'?'':`<label class="select-field spaced">태그 · 쉼표로 구분 ${counter(text.tags,uploadLimits.tags)}<input type="text" data-upload="tags" value="${esc(text.tags)}"></label>`}
  <div class="row spaced upload-actions">${platform==='social'?'':'<button class="btn small" data-copy="title">제목 복사</button>'}<button class="btn small" data-copy="description">${platform==='social'?'캡션':'설명'} 복사</button>${platform==='social'?'':'<button class="btn small" data-copy="tags">태그 복사</button>'}<span class="spacer"></span><button class="text-link quiet-link" data-action="upload-reset">템플릿으로 다시 채우기</button><button class="btn small primary" data-action="upload-save">저장</button></div>
  <p class="hint spaced">글자 수 한도는 YouTube 공식 기준(제목 100자 · 설명 5,000자 · 태그 500자)입니다. 곡 소개 문구는 홈페이지 감상 목록과 같은 내용을 씁니다.</p></div></div></section>`;
}
// 플레이리스트 합치기: 곡마다 저장한 플레이리스트 설정의 해상도(서버 video_profiles.canvas와 같은 계산)
export function playlistSize(t){const p=getProfile(t,'playlist'),[w,h]=p.resolution==='hd'?[1280,720]:[1920,1080];return p.aspect==='9:16'?`${h}×${w}`:`${w}×${h}`;}
function playlistTable(tracks,everyTrack=tracks){
  const kinds=[['shorts','Shorts'],['playlist','Playlist'],['lyric','Lyric'],['i2mv','i2MV']];
  // 여러 곡 플레이리스트 영상에 들어간 곡도 Playlist 제작으로 본다(결과는 첫 곡에 저장됨)
  const inPlaylist=new Set(everyTrack.flatMap(x=>(x.outputs||[]).filter(o=>o.report?.combined_playlist).flatMap(o=>o.report.tracks||[])));
  const mark=(x,k)=>x['video_'+k]?'<span class="made" title="제작함">✓</span>':k==='playlist'&&inPlaylist.has(x.id)?'<span class="made" title="여러 곡 플레이리스트 영상에 포함">✓</span>':'<span class="not-made">—</span>';
  return `<div class="playlist-table spaced"><table class="table"><thead><tr><th><input type="checkbox" id="playlistAll" aria-label="전체 선택"></th><th>곡 이름</th><th>만든 날짜</th><th>길이</th><th>해상도</th>${kinds.map(([,l])=>`<th class="center">${l}</th>`).join('')}</tr></thead><tbody>${tracks.map(x=>{const ready=isDone(x);return `<tr class="${ready?'':'disabled-row'}"><td><input type="checkbox" data-playlist-track="${x.id}" data-size="${playlistSize(x)}" ${ready?'':'disabled'} aria-label="${esc(x.name)} 선택"></td><td><span class="title">${esc(x.name)}</span>${ready?'':'<small>영상 설정 완료 전</small>'}</td><td class="muted">${new Date(x.created).toLocaleDateString('ko-KR')}</td><td class="muted">${time(x.analysis?.duration)}</td><td class="mono">${playlistSize(x)}</td>${kinds.map(([k])=>`<td class="center">${mark(x,k)}</td>`).join('')}</tr>`;}).join('')}</tbody></table></div><p id="playlistCheck" class="hint spaced" role="status">Shorts·Playlist·Lyric·i2MV는 각 형식의 영상을 만든 적이 있는지 표시합니다. 해상도가 같은 곡끼리만 합칠 수 있습니다.</p>`;
}
// 영상 제작 전에 필요한 정보 (서버 video_composition / render_worker / i2mv 검사와 같은 조건)
export function videoMissing(t,kind){
  if(kind==='shorts'||kind==='playlist'){if(!t[kind+'_image']&&!t.image)return {step:'video',text:`${kindNames[kind]} 배경 이미지`};return null;}
  if(kind==='lyric'){
    const p=getProfile(t,'lyric');
    if(!t.album_cover&&!t.image)return {step:'video',text:'앨범 커버'};
    if(p.background==='fixed'&&!t.lyric_background)return {step:'video',text:'고정 배경 이미지'};
    if(p.captions&&!(t.srt||'').trim())return {step:'lyrics',text:'가사 타이밍(SRT)'};
    return null;
  }
  if(kind==='i2mv'){
    if(!(t.srt||'').trim())return {step:'lyrics',text:'가사 타이밍(SRT)'};
    const scenes=Object.keys(t.i2mv?.scenes||{}).length;
    if(!scenes&&!t.album_cover&&!t.image&&!t.playlist_image)return {step:'video',text:'장면 이미지 또는 앨범 커버'};
  }
  return null;
}
// ---------- 파일 제작: 목록에서 곡을 골라 만든다 ----------
// 상태: none(아직 없음) · current(만든 뒤 바뀐 것 없음) · changed(설정·소스가 바뀜) · imported(PC 버전에서 가져온 영상)
export const fileNames={mp3:'MP3 파일',thumbnail:'썸네일',shorts:'쇼츠 영상',playlist:'플레이리스트 영상',lyric:'리릭 비디오',i2mv:'i2MV 영상'};
const fileColumns=[['mp3','MP3'],['thumbnail','썸네일'],['shorts','Shorts'],['playlist','Playlist'],['lyric','Lyric'],['i2mv','i2MV']];
export function fileStatus(t,kind){
  if(kind==='mp3')return t.mp3?'current':'none';   // 다시 마스터링하면 MP3는 지워지므로 남아 있으면 최신
  if(kind==='thumbnail')return !t.thumbnail?'none':t.thumbnail_current?'current':'changed';
  if(!t['video_'+kind])return 'none';
  const s=t.video_status?.[kind]||{};
  return s.current?'current':s.imported?'imported':'changed';
}
const inCombined=tracks=>new Set(tracks.flatMap(x=>(x.outputs||[]).filter(o=>o.report?.combined_playlist).flatMap(o=>o.report.tracks||[])));
const marks={current:['made','✓','만든 파일이 최신입니다'],imported:['made','✓','PC 버전에서 가져온 영상'],changed:['changed','↻','만든 뒤 설정이 바뀜 · 다시 만들기 권장'],none:['not-made','—','아직 만들지 않음']};
const mark=(state,title)=>{const [c,icon,label]=marks[state];return `<span class="${c}" title="${esc(title||label)}">${icon}</span>`;};
// 표 칸을 눌러 그 곡의 파일을 바로 만든다(최신이면 다시 만들지 먼저 묻는다)
const CELL_HINT={none:'눌러서 만들기',changed:'설정이 바뀜 · 눌러서 다시 만들기(권장)',current:'최신 · 누르면 다시 만들지 묻습니다',imported:'PC 버전 영상 · 누르면 다시 만들지 묻습니다'};
const cellButton=(id,kind,state,title)=>{const [c,icon]=marks[state];return `<button class="cell-make ${c}" data-cell-make="${kind}" data-cell-track="${id}" title="${esc((title?title+' · ':'')+fileNames[kind]+' — '+CELL_HINT[state])}" aria-label="${esc(fileNames[kind]+' '+CELL_HINT[state])}">${icon}</button>`;};
function fileList(tracks,selectedId){
  const combined=inCombined(tracks);
  return `<section class="card"><div class="section-title"><div><h2>파일 제작</h2><small>칸을 누르면 그 파일을 바로 만듭니다. ✓ 최신 · ↻ 설정이 바뀌어 다시 만들기 권장 · — 아직 없음</small></div></div>
  <div class="playlist-table file-table"><table class="table"><thead><tr><th>곡 이름</th><th>길이</th>${fileColumns.map(([,l])=>`<th class="center">${l}</th>`).join('')}<th></th></tr></thead><tbody>${tracks.map(x=>{
    const ready=isDone(x),picked=x.id===selectedId&&ready;
    const cells=fileColumns.map(([k])=>{const st=fileStatus(x,k),inMix=k==='playlist'&&st==='none'&&combined.has(x.id);return `<td class="center">${ready?cellButton(x.id,k,inMix?'current':st,inMix?'여러 곡 플레이리스트 영상에 포함':''):inMix?mark('current','여러 곡 플레이리스트 영상에 포함'):mark(st)}</td>`;}).join('');
    return `<tr class="${ready?'':'disabled-row'} ${picked?'selected-row':''}"><td><span class="title">${esc(x.name)}</span>${ready?'':'<small>영상 설정 완료 전</small>'}</td><td class="muted">${time(x.analysis?.duration)}</td>${cells}<td class="right">${ready?`<button class="btn small ${picked?'primary':''}" data-file-track="${x.id}" ${picked?'aria-current="true"':''}>${picked?'선택됨':'선택'}</button>`:`<button class="text-link" data-track="${x.id}">이어서 작업</button>`}</td></tr>`;}).join('')||'<tr><td colspan="9" class="muted">등록한 곡이 없습니다.</td></tr>'}</tbody></table></div></section>`;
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
const stateLine=(t,kind)=>{const st=fileStatus(t,kind);return `<p class="file-state ${st}">${mark(st)} ${({none:'아직 만들지 않았습니다',current:'최신 · 바뀐 것이 없어 다시 만들 필요 없음',changed:'만든 뒤 설정이 바뀌었습니다',imported:'PC 버전에서 가져온 영상'})[st]}</p>`;};
export function filesView(allTracks,t,uploadDraft=null){
  const list=fileList(allTracks,t?.id);
  const combine=`<section class="card"><div class="section-title"><div><h2>플레이리스트 · 여러 곡 합치기</h2><small>목록의 순서대로 완성곡 전체를 이어 붙입니다. 곡마다 저장한 플레이리스트 설정을 사용합니다.</small></div></div><div class="playlist-fields"><label class="select-field">플레이리스트 이름<input id="playlistName" type="text" maxlength="100" value="내맘플리"></label><label class="select-field">반복 횟수<input id="playlistLoops" type="number" value="1" min="1" max="100"></label><label class="select-field">곡 사이 페이드 · 초<input id="playlistFade" type="number" value="1" min="0" max="10" step=".5"></label></div>${playlistTable(allTracks.filter(x=>x.master),allTracks)}<button class="btn primary spaced" data-action="playlist-order">선택곡 순서 확인 · 제작</button><p class="hint spaced">곡 사이 전환은 별도 시간을 추가하며 곡을 겹치거나 자르지 않습니다.</p></section>`;
  if(!t||!isDone(t))return `${subTabs('files',[['list','곡별 파일 상태'],['combine','여러 곡 합치기']])}${pane('files','list',`${list}<div class="notice files-pick">위 목록에서 파일을 만들 곡을 선택하세요. 영상 설정까지 마친 곡만 선택할 수 있습니다.</div>`)}${pane('files','combine',combine)}`;
  const after=t.master_report?.after;
  const tiles=`<div class="hero-downloads"><div class="download-tile"><div class="format">WAV</div><strong>고음질 완성 음원</strong><small>무손실 마스터 · 24-bit / 48 kHz</small><button class="btn primary small" data-download="master">↓ WAV 다운로드</button></div><div class="download-tile"><div class="format">MP3</div><strong>가볍게 듣는 음악</strong><small>320 kbps · 인코딩 후 음량·피크 검사</small>${stateLine(t,'mp3')}<div class="row">${t.mp3?'<button class="btn small primary" data-download="mp3">↓ MP3</button>':''}${makeButton(t,'mp3','MP3')}</div></div>${(k=>k?`<div class="download-tile"><div class="format">IMG</div><strong>앨범 커버 원본</strong><small>올린 그대로의 원본 이미지 · ${esc(String(t[k]).split('.').pop().toUpperCase())}</small><button class="btn small primary" data-download="${k}">↓ 커버 원본</button></div>`:'')(['album_cover','image','playlist_image','shorts_image'].find(k=>t[k]))}</div>`;
  return `${subTabs('files',[['list','곡별 파일 상태'],['track','선택한 곡 파일'],['upload','업로드 준비'],['combine','여러 곡 합치기'],['site','홈페이지 표시']])}${pane('files','list',list)}<div data-pane="files:track"><section class="result-hero with-downloads"><div><h2>${esc(t.name)}</h2><p class="hint">${t.master_report?.imported?'기존 완성본 · 재처리 없이 가져옴':'실제 출력 파일 검증 완료'} · <button class="text-link" data-track="${t.id}">스튜디오에서 설정 보기</button></p><div class="result-stats"><div><strong>${after?.lufs??'—'}</strong><small>LUFS</small></div><div><strong>${after?.true_peak_db??'—'}</strong><small>dBTP · 추정</small></div><div><strong>${time(t.analysis.duration)}</strong><small>재생 시간</small></div></div></div>${tiles}</section>
  <section class="card spaced"><div class="section-title"><h2>영상 파일</h2><small>저장한 영상 설정으로 만듭니다.</small></div><div class="make-grid">${Object.entries(kindNames).map(([kind,label])=>`<div class="make-card"><h3>${label}</h3>${stateLine(t,kind)}${kind==='i2mv'?reviewLine(t):''}${kind==='playlist'&&fileStatus(t,kind)==='none'&&inCombined(allTracks).has(t.id)?'<p class="hint">여러 곡 합본에는 포함되어 있습니다.</p>':''}${(m=>m?`<p class="make-missing">⚠ ${esc(m.text)} 필요</p><button class="btn small spaced" data-make="${kind}">${m.step==='lyrics'?'가사·자막으로 이동':'영상 설정으로 이동'}</button>`:`<div class="spaced">${makeButton(t,kind,label)}</div>`)(videoMissing(t,kind))}${t['video_'+kind]?`<a class="text-link spaced" href="${media(t,'video_'+kind,true)}">↓ 마지막 MP4</a>`:''}</div>`).join('')}</div></section></div>
  ${pane('files','upload',uploadCard(t,uploadDraft))}
  ${pane('files','combine',combine)}
  <section class="card" data-pane="files:site"><div class="row spread"><div><h3>홈페이지 음악 감상 목록</h3><p class="hint">커버와 완성 음원을 감상 페이지에 표시합니다.</p></div><button class="btn" data-action="toggle-visible">${t.visible===false?'감상 목록에 표시':'감상 목록에서 숨기기'}</button></div><div class="row spaced"><button class="text-link" data-asset="album_cover">앨범 커버 등록</button><a class="text-link" href="/">홈페이지 열기</a><button class="text-link" data-view="history">제작 이력 보기</button></div></section>`;
}
export function cleanupView(t,s){return `<section class="card cleanup-card"><div class="section-title"><div><h2>Deshimmer · AI 노이즈 정리</h2><small>금속성 잔향, 고역의 지글거림이 들릴 때 선택해 사용하세요.</small></div></div><div class="cleanup-modes">${[['gentle','약하게 · 권장'],['normal','보통'],['strong','강하게']].map(([key,label])=>`<button data-cleanup="${key}" class="${s.cleanup===key?'active':''}">${label}</button>`).join('')}</div><div class="row spread spaced"><p class="hint">강도를 고르고 정리본을 만드세요. 여러 번 만들 수 있고, 튜닝은 기본으로 마지막 정리본을 씁니다.<br>원본과 제거 성분을 듣고 악기 질감이 줄지 않는지 확인하세요.</p><button class="btn" data-action="cleanup" ${s.cleanup==='off'?'disabled':''}>Deshimmer 정리본 만들기</button></div><div class="listen-tabs spaced"><button data-listen="source" class="listen-tab">원본</button><button data-listen="cleaned" class="listen-tab" ${!t.cleaned?'disabled':''}>정리본</button><button data-listen="residual" class="listen-tab" ${!t.residual?'disabled':''}>제거 성분</button>${t.cleaned?`<span class="hint">마지막 정리: ${esc(({gentle:'약하게',normal:'보통',strong:'강하게'})[t.cleanup_rendered_mode]||'')}</span>`:''}</div></section>`;}
