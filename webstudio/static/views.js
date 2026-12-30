// 재생·정지 표시는 글자(▶Ⅱ■)가 아니라 그림: 글꼴이 없는 기기에서도 똑같이 보인다. 모양은 홈페이지 재생 버튼과 같다
const ICONS={play:'M8 5v14l11-7z',pause:'M7 5h4v14H7zM13 5h4v14h-4z',stop:'M6 6h12v12H6z',back:'M16 5v14L5 12z'};
export const icon=name=>`<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[name]}"/></svg>`;
// 상태가 바뀔 때만 다시 그린다(재생 중에는 1초에 여러 번 불린다)
export function playIcon(button,paused,labels=['','']){
  const name=paused?'play':'pause';
  if(button.dataset.icon!==name){button.dataset.icon=name;button.innerHTML=icon(name)+labels[paused?0:1];}
  button.setAttribute('aria-label',paused?'재생':'일시 정지');
}
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const time = s => `${Math.floor((s||0)/60)}:${String(Math.floor((s||0)%60)).padStart(2,'0')}`;
// bitwize 후보의 두 청취본은 곡 레코드의 bitwize_candidate 안에 있다
// 곡을 대표하는 그림(앨범 커버 우선)의 작은 WebP 주소. 없으면 null
export const thumb = t => {const k=['album_cover','image','shorts_image','playlist_image'].find(k=>t?.[k]);return k?`/api/tracks/${t.id}/media/${k}?thumb=true&v=${encodeURIComponent(t[k])}`:null;};
export const mediaFile = (t, kind) => kind==='bitwize_candidate'?t?.bitwize_candidate?.file:kind==='bitwize_original'?t?.bitwize_candidate?.listen_original:t?.[kind];
export const media = (t, kind, download=false) => `/api/tracks/${t.id}/media/${kind}?download=${download}&v=${encodeURIComponent((kind==='source'?t.audition_source:null)||mediaFile(t,kind)||'')}`;
export const defaults = {highpass:25,lowpass:20000,bass:0,mud:0,mid:0,presence:0,harsh:0,air:0,notch_hz:1000,notch_db:0,notch_q:4,compression:0,width:100,fade_in:0,fade_out:0,cleanup:'off',source:'auto',target:-14,style:'vocal',reference:'Universal'};
const format = (v, unit) => `${Number(v).toLocaleString('en-US',{maximumFractionDigits:1})}${unit}`;
function slider(key, title, description, min, max, step, unit, settings) {
  return `<div class="control"><div class="control-label"><label for="${key}" title="${esc(description)}">${title}</label><output id="out-${key}">${format(settings[key],unit)}</output></div><input id="${key}" data-setting="${key}" data-unit="${unit}" type="range" min="${min}" max="${max}" step="${step}" value="${settings[key]}"></div>`;
}
// 작업 단계 (서버 webstudio/flow.py와 같은 규칙). stage = 열린 마지막 단계 번호.
// stage 4는 단계가 아니라 '영상 설정까지 완료' 상태. 이후 파일은 '파일 제작' 화면에서 곡을 골라 만든다.
// 완성본을 만든 뒤 튜닝을 바꿨는지(다시 마스터링해야 반영됨)
// 등록·저장 직후의 응답에는 settings_signature가 없다: 모르는 동안은 바뀌었다고 하지 않는다
export const stale = t => Boolean(t.master && t.settings_signature && t.master_signature!==t.settings_signature);
// 한 화면에 한 기능: 위쪽 탭으로 고르고, 고른 칸(data-pane)만 보인다. 다 그려 두고 숨기므로 입력 중인 값은 그대로 남는다
export const subTabs=(group,tabs)=>`<div class="sub-tabs" role="tablist" data-sub-group="${group}">${tabs.map(([k,l,off])=>`<button role="tab" data-sub="${group}:${k}" ${off?`disabled title="${esc(off)}"`:''}>${l}</button>`).join('')}</div>`;
// 모든 화면 공통 머리: 왼쪽 이동(단계·탭), 오른쪽 그 화면의 동작·상태. sub는 두 번째 이동 줄
export const pageBar=(left,right='',sub=false)=>`<div class="page-bar${sub?' sub':''}"><div class="page-bar-main">${left}</div>${right?`<div class="page-bar-side">${right}</div>`:''}</div>`;
// 위쪽 막대의 곡 표시: 작은 커버 · 이름 · 이름 바꾸기 · Suno 링크
export function trackCrumb(t){const url=(t.suno?.song_url||'').startsWith('https://suno.com/')?t.suno.song_url:'';
  return `<span class="crumb-cover">${thumb(t)?`<img src="${thumb(t)}" alt="">`:'♪'}</span><strong class="crumb-name" title="${esc(t.name)}">${esc(t.name)}</strong><button data-action="rename" class="icon-button" aria-label="음원 이름 변경" title="이름 바꾸기"><svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/></svg></button>${url?`<a class="text-link crumb-suno" href="${esc(url)}" target="_blank" rel="noopener noreferrer" title="Suno 원곡 열기">Suno ↗</a><button data-action="suno-link" class="icon-button" aria-label="Suno 링크 바꾸기" title="Suno 링크 바꾸기"><svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/></svg></button>`:'<button data-action="suno-link" class="text-link crumb-suno">Suno 연결</button>'}`;}
export const pane=(group,key,html)=>`<div data-pane="${group}:${key}">${html}</div>`;
export const STEPS=['tune','master','lyrics','video'];
export const STEP_NAMES=['튜닝·마스터링','마스터링','가사·자막','영상 설정'];
export const DONE=4;
export const isDone=t=>flowStage(t)>=DONE;
// 단계가 열린 것과 별개로 실제로 채웠는지: 가사는 자막 타이밍(또는 '가사 없이'), 영상은 커버
export const filled=(t,i)=>i===2?!!((t.srt||'').trim()||(t.lyrics_skipped&&t.stage>=DONE&&!(t.lyrics||'').trim())):i===3?!!(t.album_cover||t.image):true;
// 영상 설정에 아직 들어간 적이 없는 곡(서버의 단계 번호 3 미만)은 가사·자막부터 연다
export const beforeVideo=t=>!!t.master&&t.stage!=null&&t.stage<3;
export const lastStep=t=>flowStage(t)>=2&&beforeVideo(t)?'lyrics':STEPS[Math.min(flowStage(t),STEPS.length-1)];
export function flowStage(t) {
  if(!t?.analysis)return 0;
  let s=t.stage!=null?Number(t.stage):(t.master?4:0);
  s=t.master?Math.max(s,3):Math.min(s,1);   // 완성본이 있으면 가사·자막과 영상 설정이 함께 열린다
  return Math.max(0,Math.min(4,s));
}
export function shell(t, step, side='') {
  const m=t.analysis,stage=flowStage(t);
  // 마스터링은 사운드 튜닝 칸의 마지막 탭(튜닝 → 마스터링 순서가 한 화면에 보이게). 단계 줄에는 튜닝·가사·영상만
  const shown=STEPS.map((key,i)=>[key,i]).filter(([key])=>key!=='master'&&!(key==='tune'&&t.premastered&&(!t.master||t.master_engine==='external')));   // 밖에서 마스터링한 곡에는 튜닝 단계가 없다
  return pageBar(`
<nav class="steps" aria-label="음악 완성 단계">${shown.map(([key,i],n)=>{const active=step===key||(key==='tune'&&step==='master'),locked=i>stage,done=!active&&(key==='tune'?stage>=2:i<stage&&filled(t,i));return `<button class="step ${active?'active':''} ${locked?'locked':''} ${done?'done':''}" data-step="${key}" ${locked?`aria-disabled="true" title="‘${STEP_NAMES[stage]}’ 단계를 마치면 열립니다"`:''}><b>${locked?'🔒':done?'✓':n+1}</b>${STEP_NAMES[i]}</button>`;}).join('')}${stage>=DONE?'<button class="step finish" data-view="files" data-pane-open="files:track"><b>'+(progressOf(t).files?'✓':shown.length+1)+'</b>파일 만들기</button>':''}</nav>`,side);
}
export function empty() {
  return `<div class="welcome"><div><h2>음원 한 곡으로 시작하세요</h2><p>소리 정리, 마스터링, 가사 자막, 영상까지 이 작업실에서 이어서 합니다.</p></div></div>
  <section class="empty-state" id="dropzone"><div class="empty-icon">≋</div><h2>음악을 이곳에 놓아주세요</h2><p>음원을 분석하고, 어울리는 튜닝을 제안합니다.<br>원본은 그대로 보관하고 완성본은 따로 저장합니다.</p><button class="btn primary" data-action="upload">＋ 첫 음원 가져오기</button><button class="btn ghost" data-action="legacy">기존 보관함 불러오기</button><div class="hint spaced">WAV, MP3, FLAC, M4A, OGG, AAC, AIFF 파일 · 최대 512 MB, 15분</div></section>
  <div class="empty-flow"><div class="card"><b>먼저</b><h3>소리를 더 깨끗하게</h3><p>주파수 분석과 쉬운 EQ로 탁함과 날카로움을 정돈하세요.</p></div><div class="card"><b>그다음</b><h3>한 번에 균형 있게</h3><p>원하는 느낌을 고르면 음량과 피크를 자동으로 맞춥니다.</p></div><div class="card"><b>마지막으로</b><h3>음악에서 영상까지</h3><p>고음질 음원, 가사 자막, 커버 영상을 한곳에서 완성하세요.</p></div></div>`;
}
export function listen(t, mode) {
  // 원본·튜닝본·완성본을 같은 자리에서 바꿔 듣고, 평균·최대 음량을 한 표로 본다
  const levels=[['source','원본',t.analysis],['preview','튜닝본',t.preview_metrics],['master','완성본',t.master_report?.after]];
  return `<section class="card listen-card"><div class="section-title"><h3>비교 듣기</h3><div class="listen-transport"><button class="btn small" data-listen-play aria-label="재생">${icon('play')}</button><button class="btn small" data-listen-stop aria-label="정지">${icon('stop')}</button></div></div><div class="listen-tabs">${levels.map(([k,label])=>`<button class="listen-tab ${mode===k?'active':''}" data-listen="${k}" ${!t[k]?'disabled':''}>${label}</button>`).join('')}</div><table class="listen-levels"><thead><tr><th></th><th>평균 LUFS</th><th>최대 dBTP</th></tr></thead><tbody>${levels.map(([k,label,m])=>`<tr class="${mode===k?'on':''}"><th>${label}</th><td>${m?.lufs??'—'}</td><td>${m?.true_peak_db??'—'}</td></tr>`).join('')}</tbody></table><canvas class="waveform" id="waveform" aria-label="파형. 클릭하여 재생 위치 변경"></canvas><div class="wave-ticks"><span>0:00</span><span>${time(t.analysis?.duration)}</span></div>${t.residual?'<button class="text-link spaced" data-listen="residual">제거된 노이즈 성분 듣기</button>':''}${t.analysis?.clipped_samples?'<p class="notice warning spaced">원본에 0 dBFS 이상 샘플이 있습니다.</p>':''}</section>`;
}
const MODE_KO={gentle:'약하게',normal:'보통',strong:'강하게'};
// 튜닝할 소리: 고른 값이 없으면(auto) 정리한 적이 있을 때 마지막 정리본, 없으면 원본
export const tuneSourceOf=(t,s)=>s.source==='original'||(s.source!=='cleaned'&&!t.cleaned)?'original':'cleaned';
function tuneSource(t,s){const use=tuneSourceOf(t,s),last=t.cleaned?MODE_KO[t.cleanup_rendered_mode]||'':'';
  return `<div class="tune-source"><div><b>튜닝할 소리</b></div><div class="cleanup-modes"><button data-tune-source="original" class="${use==='original'?'active':''}">원본</button><button data-tune-source="cleaned" class="${use==='cleaned'?'active':''}" ${t.cleaned?'':'disabled title="Deshimmer 정리본을 먼저 만들어 주세요"'}>정리본${last?` · ${last}`:''}</button></div></div>`;}
// 자동 튜닝 결과: EQ 바로 위에 이유만 짧게(버튼은 오른쪽 고정 패널)
const autoTuneNote=t=>(t.reasons||[]).length?`<button class="btn small" data-action="tune-reasons">자동 튜닝 이유 ${t.reasons.length}</button>`:'';
export const tuneReasons=t=>`<h2>자동 튜닝 이유</h2><ul class="recommendations">${(t.reasons||[]).slice(0,9).map(r=>`<li>${esc(r)}</li>`).join('')}</ul><div class="dialog-actions"><button class="btn" data-action="reset" data-close-dialog>EQ 초기화</button><button class="btn primary" data-action="close-dialog">닫기</button></div>`;
const ownMasterButton=on=>on?'<button class="btn wide" data-action="replace-master" title="밖에서 마스터링한 파일을 그대로 완성본으로 씁니다">마스터링한 파일 넣기</button>':'';
export function tuneView(t,s,mode,cleanup='',master=null,own=false) {
  return `<div class="studio-grid"><section class="card tune-card">${subTabs('tune',[['clean','AI 노이즈 정리'],['balance','사운드 밸런스'],['fine','세밀 조절'],['master','마스터링',master?'':'튜닝을 마치고 ‘다음 · 마스터링’을 누르면 열립니다']])}<div data-pane="tune:clean">${cleanup}</div><div data-pane="tune:master">${master?.main||''}</div><div data-pane-hide="tune:clean tune:master"><div class="tune-head">${tuneSource(t,s)}${autoTuneNote(t)}<div class="legend"><span><i class="spectrum"></i>${tuneSourceOf(t,s)==='cleaned'&&t.cleaned_analysis?.file===t.cleaned?'정리본':'원본'} 분포</span><span><i></i>EQ 응답</span></div></div><div class="graph-wrap"><canvas id="spectrum" aria-label="원본 주파수 분포와 필터 응답 그래프"></canvas></div><div class="frequency-labels"><span>20 Hz</span><span>100</span><span>500</span><span>1k</span><span>5k</span><span>20k Hz</span></div></div><div data-pane="tune:balance"><div class="tone-grid">
  ${slider('bass','저음의 무게','100 Hz · 베이스의 깊이',-6,6,.5,' dB',s)}${slider('mud','탁한 느낌','320 Hz · 뭉친 소리 정리',-6,6,.5,' dB',s)}${slider('mid','소리의 중심','1 kHz · 악기의 몸통',-6,6,.5,' dB',s)}${slider('presence','보컬 선명도','2.6 kHz · 가사 전달력',-6,6,.5,' dB',s)}${slider('harsh','날카로운 느낌','4.8 kHz · 자극적인 소리',-6,6,.5,' dB',s)}${slider('air','공기감','10 kHz · 고음의 반짝임',-6,6,.5,' dB',s)}</div></div>
  <div data-pane="tune:fine"><div class="advanced-grid">
  ${slider('highpass','저역 컷','아래쪽 주파수를 줄입니다. 0은 끄기.',0,300,5,' Hz',s)}${slider('lowpass','고역 컷','위쪽 주파수를 줄입니다. 22k는 끄기.',4000,22000,250,' Hz',s)}${slider('notch_hz','공진 컷 위치','유난히 튀는 한 대역의 중심',40,16000,10,' Hz',s)}${slider('notch_db','공진 컷 강도','0 dB면 끄기. 과도한 컷은 피하세요.',-12,0,.5,' dB',s)}${slider('notch_q','공진 컷 폭','숫자가 높을수록 좁은 대역만 처리',.5,12,.5,' Q',s)}${slider('compression','소리 밀도','큰 소리와 작은 소리의 차이를 정돈',0,100,5,'%',s)}${slider('width','스테레오 폭','0% 모노 · 100% 원래 공간감',0,130,5,'%',s)}${slider('fade_in','시작 페이드','음악이 부드럽게 시작되도록',0,10,.1,'초',s)}${slider('fade_out','끝 페이드','음악이 부드럽게 사라지도록',0,15,.1,'초',s)}</div></div></section>
  <aside class="right-column"><div class="step-dock">${master?.actions||''}<section class="card step-actions" data-pane-hide="tune:master"><div class="step-job" data-step-job></div><button class="btn wide" data-action="bitwize-open">bitwize로 한 번에 완성</button><button class="btn wide" data-view="tuner">사운드 튜너로 세밀하게</button>${ownMasterButton(own)}<button class="btn wide" data-action="recommend" title="튜닝할 소리를 기준곡(${esc(s.reference==='custom'?'내 기준 음원':s.reference||'Universal')})과 비교해 EQ를 추천합니다">✧ 자동 튜닝 적용</button><button class="btn wide" data-action="preview">튜닝본 만들기</button><button class="btn primary wide" data-step="master" data-advance="1">다음 · 마스터링</button></section>${listen(t,mode)}</div></aside></div>`;
}
// 마스터링 화면을 튜닝 칸의 '마스터링' 탭에 넣을 조각으로: 왼쪽 설정과 오른쪽 동작 버튼
export function masterParts(t,s,mode,refs,own){const h=masterView(t,s,mode,refs,own),head='<div class="studio-grid"><div>',dock='<aside class="right-column"><div class="step-dock">',a=h.indexOf(dock),l=h.indexOf('<section class="card listen-card">');
  return {main:h.slice(head.length,h.lastIndexOf('</div>',a)),actions:h.slice(a+dock.length,l).replace('<button class="text-link" data-step="tune">← 튜닝으로</button>','').replace('<section class="card step-actions">','<section class="card step-actions" data-pane="tune:master">')};}
// 내장 기준곡 카드의 아이콘과 설명(기존 Studio에서 쓰던 BandLab 마스터링 결과)
const REF_CARDS={Universal:['○','범용 장르'],Fire:['▲','강렬한 장르'],Clarity:['◇','보컬 중심'],Tape:['▭','따뜻한 감성']};
export function masterView(t,s,mode,refs,own=false) {
  const styles=[['vocal','◆','보컬 또렷하게 <span class="algo">(TDR 플러그인 체인)</span>','탁함·치찰음을 정리하고 보컬을 조금 앞으로. 원곡 음색과 숨결은 그대로'],['auto','◎','자동 <span class="algo">(phaselimiter)</span>','곡을 분석해 균형·압축·음량을 스스로 맞춤. 가장 자연스러운 소리']];
  // 기준곡처럼(Matchering): 기준곡마다 카드 하나. 내장 기준(기존 Studio의 BandLab 결과) + 내 기준 음원
  const refCards=[...refs.map(name=>[name,...(REF_CARDS[name]||['♪','등록된 기준곡'])]),['custom','＋',t.reference_file?'직접 등록':'눌러서 올리기']];
  const refOn=r=>s.style==='reference'&&(s.reference===r||(r!=='custom'&&s.reference!=='custom'&&!refs.includes(s.reference)&&r===refs[0]));
  return `<div class="studio-grid"><div>${t.master_engine==='bitwize'?`<p class="notice">bitwize(${esc(t.bitwize_settings?.genre||t.master_report?.genre||'')})로 완성됨 · 아래 방식으로 다시 완성하면 일반 완성본으로 바뀝니다.</p>`:''}${t.master_engine==='tuner'?`<p class="notice">사운드 튜너(${esc(t.tuner_settings?.genre||'')})로 완성됨 · 아래 방식으로 다시 완성하면 일반 완성본으로 바뀝니다.</p>`:''}${t.master_engine==='external'?`<p class="notice">오토튠·마스터링을 마친 음원을 그대로 완성본으로 쓰고 있습니다 · 아래 방식으로 다시 완성하면 그 결과로 바뀝니다.</p>`:''}<section class="card master-card"><div class="section-title"><div><h2>완성 방식</h2></div></div><div class="style-grid">${styles.map(([v,icon,label,desc])=>`<button data-style="${v}" class="style-card ${s.style===v?'selected':''}" title="${esc(desc)}"><div class="style-icon">${icon}</div><strong>${label}</strong></button>`).join('')}</div>
  <div class="ref-head"><strong>기준곡처럼 <span class="algo">(Matchering)</span></strong></div>
  <div class="ref-grid">${refCards.map(([r,icon,desc])=>r==='custom'&&!t.reference_file?`<button class="style-card ref-card" data-action="reference-upload"><div class="style-icon">${icon}</div><strong>내 기준 음원 <span class="algo">(${desc})</span></strong></button>`:`<button class="style-card ref-card ${refOn(r)?'selected':''}" data-ref-pick="${esc(r)}"><div class="style-icon">${icon}</div><strong>${r==='custom'?'내 기준 음원':esc(r)} <span class="algo">(${desc})</span></strong></button>`).join('')}</div>
  ${t.reference_file?'<button class="text-link spaced" data-action="reference-upload">내 기준 음원 바꾸기</button>':''}<div class="section-title master-target-title"><div><h2>목표 음량</h2></div></div><div class="target-options">${[[-14,'균형 · 기본'],[-16,'여유롭게'],[-12,'더 밀도 있게'],[-18,'다이내믹 보존']].map(([v,l])=>`<button data-target="${v}" class="${s.target===v?'selected':''}">${l} <b>${v}</b></button>`).join('')}</div>${slider('target','목표 평균 음량','LUFS가 높을수록 더 크게 들립니다. WAV 24-bit / 48 kHz · True Peak −1 dBTP 이하로 저장 후 재검사',-24,-9,.5,' LUFS',s)}</section>
  </div><aside class="right-column"><div class="step-dock"><section class="card step-actions"><div class="step-job" data-step-job></div><button class="btn wide ${!t.master||stale(t)?'primary':''}" data-action="master">${t.master?'이 설정으로 다시 완성':'이 설정으로 음악 완성'}</button>${ownMasterButton(own)}${t.master?`<button class="btn ${stale(t)?'':'primary '}wide" data-step="lyrics" data-advance="1">다음 · 가사·자막</button>`:''}<button class="text-link" data-step="tune">← 튜닝으로</button></section>${listen(t,mode)}</div></aside></div>`;
}
export const bytes = n => n==null ? '—' : n>=1e9 ? (n/1e9).toFixed(2)+' GB' : n>=1e6 ? Math.round(n/1e6)+' MB' : Math.max(0,Math.round(n/1e3))+' KB';
// 곡 기록(완성본 목록 제외)이 지금 가리키는 파일. 이 파일을 쓰는 결과물은 지울 수 없다.
export function filesInUse(t) {
  const found=new Set();
  const walk=v=>{if(Array.isArray(v))v.forEach(walk);else if(v&&typeof v==='object')Object.values(v).forEach(walk);else if(typeof v==='string'&&v.startsWith('tracks/'))found.add(v);};
  for(const [k,v] of Object.entries(t))if(k!=='outputs')walk(v);
  return found;
}
export function libraryView(tracks, archived=[], storage=null, mode='detail') {
  const size=id=>bytes(storage?.tracks?.[id]?.bytes);
  const spare=storage?.reclaimable_bytes||0;
  return `${pageBar(subTabs('library',[['tracks',`음원 목록 ${tracks.length}`],['storage','저장 공간'],...(archived.length?[['archived',`보관된 곡 ${archived.length}`]]:[])]),`<span class="view-toggle" role="group" aria-label="목록 보기">${[['detail','자세히'],['compact','간략']].map(([k,l])=>`<button data-list-mode="${k}" class="${mode===k?'active':''}" aria-pressed="${mode===k}">${l}</button>`).join('')}</span><button class="btn small primary" data-action="import-completed">완성곡 가져오기</button><button class="btn small" data-action="legacy">원본 가져오기</button>`)}
  <section class="card storage-card" data-pane="library:storage"><div class="section-title"><div><h2>저장 공간</h2><small>${storage?`전체 ${bytes(storage.total_bytes)} · 정리할 수 있는 용량 ${bytes(spare)}`:'계산 중…'}</small></div><button class="btn small" data-action="storage-cleanup" ${!spare?'disabled':''}>용량 정리</button></div></section>
  <div data-pane="library:tracks" class="pick-pane"><div class="combine-grid"><section class="card combine-pick"><table class="table track-table ${mode==='compact'?'compact':''}"><thead><tr><th><input id="selectAll" type="checkbox" aria-label="전체 선택"></th><th>트랙</th><th>길이</th><th>상태</th><th>크기</th><th></th></tr></thead><tbody>${tracks.map(t=>`<tr><td><input type="checkbox" data-select-track="${t.id}" aria-label="${esc(t.name)} 선택" ${!t.analysis?'disabled':''}></td><td class="c-name"><span class="crumb-cover">${thumb(t)?`<img src="${thumb(t)}" alt="" loading="lazy">`:'♪'}</span><span><button class="title" data-track="${t.id}">${esc(t.name)}</button><small>${new Date(t.created).toLocaleDateString('ko-KR')}</small></span></td><td>${time(t.analysis?.duration)}</td><td><span class="pill">${t.master?'마스터링 끝':t.analysis?'준비됨':t.status==='error'?'오류':'분석 중'}</span></td><td class="muted">${size(t.id)}</td><td><div class="row-actions"><button class="text-link" data-track="${t.id}">열기</button><button class="text-link quiet-link" data-action="archive" data-id="${t.id}" aria-label="${esc(t.name)} 보관">보관</button></div></td></tr>`).join('')}</tbody></table>${!tracks.length?'<p class="hint spaced">아직 등록한 음악이 없습니다. 음원 추가로 시작하세요.</p>':''}</section><aside class="combine-side"><div id="batchPicked" class="picked-list" aria-live="polite"></div><button class="btn primary wide" data-action="batch">선택 음원 자동 완성</button></aside></div></div>
  ${archived.length?`<section class="card" data-pane="library:archived"><div class="section-title"><div><h2>보관된 곡 <span class="hint">${archived.length}</span></h2></div></div><table class="table"><thead><tr><th>트랙</th><th>보관한 날짜</th><th>크기</th><th></th></tr></thead><tbody>${archived.map(t=>`<tr><td><span class="title">${esc(t.name)}</span></td><td>${new Date(t.archived).toLocaleDateString('ko-KR')}</td><td class="muted">${size(t.id)}</td><td><div class="row-actions"><button class="text-link" data-action="restore" data-id="${t.id}">복원</button><button class="text-link danger-link" data-action="purge" data-id="${t.id}">영구 삭제</button></div></td></tr>`).join('')}</tbody></table></section>`:''}
`;
}
// 긴 목록은 처음 몇 줄만, 나머지는 '더 보기'
const MORE=40;
export function historyView(tracks,jobs) {
  const outputs=tracks.flatMap(t=>{const used=filesInUse(t);return (t.outputs||[]).map(o=>({...o,track:t,inUse:used.has(o.file)}));}).sort((a,b)=>b.created.localeCompare(a.created));
  return `${pageBar(subTabs('history',[['outputs',`내보낸 파일 ${outputs.length}`],['jobs','최근 작업']]))}<section class="card" data-pane="history:outputs"><table class="table"><thead><tr><th>음원</th><th>형식</th><th>만든 날짜</th><th></th></tr></thead><tbody>${outputs.map((o,i)=>`<tr ${i>=MORE?'hidden data-more':''}><td><button class="title" data-track="${o.track.id}">${esc(o.report?.combined_playlist ? o.report.name+' · 여러 곡 플레이리스트' : o.track.name)}</button><small>${o.report?.profile ? (({shorts:'쇼츠',playlist:'플레이리스트',lyric:'세로형',lyric_wide:'가로형',lyric_short:'하이라이트',i2mv:'i2MV',thumbnail:'썸네일 1280×720'})[o.report.profile]||o.report.profile)+' · ' : ''}${o.report?.after?.lufs?o.report.after.lufs+' LUFS':''}</small></td><td><span class="pill">${o.kind.toUpperCase()}</span></td><td>${new Date(o.created).toLocaleString('ko-KR')}</td><td><div class="row-actions"><a class="text-link" href="/api/tracks/${o.track.id}/media/output?output=${o.id}&download=true">다운로드 ↓</a>${o.kind==='mp4'?`<button class="text-link" data-watch="/api/tracks/${o.track.id}/media/output?output=${o.id}">${icon('play')} 보기</button>`:''}${o.inUse?'<span class="hint" title="현재 작업실에서 쓰는 완성본입니다">사용 중</span>':`<button class="text-link danger-link" data-action="delete-output" data-id="${o.track.id}" data-output="${o.id}">삭제</button>`}</div></td></tr>`).join('')}</tbody></table>${outputs.length>MORE?`<button class="btn small spaced" data-show-more>나머지 ${outputs.length-MORE}개 더 보기</button>`:''}${!outputs.length?'<p class="hint spaced">완성한 파일이 여기에 기록됩니다.</p>':''}</section><section class="card" data-pane="history:jobs">${jobs.slice(-20).reverse().map(j=>`<div class="job spaced ${j.status==='failed'?'failed':''}"><div class="info"><strong>${esc(j.name)} <span class="muted">· ${esc(j.kind)}</span></strong><small>${esc(j.message)}</small></div><span class="hint">${esc(j.status)}</span></div>`).join('')||'<p class="hint spaced">아직 작업 이력이 없습니다.</p>'}</section>`;
}

// ---------- 진행률: 레벨 미터 (튜닝 · 마스터링 · 가사 · 영상 설정 · 파일) ----------
export const FILE_KINDS=[['mp3','MP3'],['thumbnail','썸네일'],['lyric_wide','가로형'],['lyric','세로형'],['lyric_short','하이라이트'],['i2mv','i2MV']];
const METER_NAMES=['사운드 튜닝','마스터링','가사·자막','영상 설정','파일 제작'];
// 다시 마스터링하면 MP3는 비워진다. 남아 있는데 완성본과 음량이 0.5 dB 넘게 다르면 잘못 만든 것
export const mp3Off=t=>{const made=(t.outputs||[]).findLast(o=>o.file===t.mp3)?.report?.after?.lufs,now=t.master_report?.after?.lufs;return made!=null&&now!=null&&Math.abs(made-now)>.5;};
// 만든 뒤 무엇이 바뀌었는지
export const changedWhy=(t,kind)=>kind==='mp3'?'완성본과 음량이 다름':t.video_status?.[kind]?.audio_changed?'음원 바뀜':'설정 바뀜';
export function fileState(t,kind){
  if(kind==='mp3')return !t.mp3?'none':mp3Off(t)?'changed':'made';
  if(kind==='thumbnail')return !t.thumbnail?'none':t.thumbnail_current===false?'changed':'made';
  if(!t['video_'+kind])return 'none';
  const s=t.video_status?.[kind];return s&&!s.current&&!s.imported?'changed':'made';
}
export function progressOf(t){
  const stage=flowStage(t),files=FILE_KINDS.filter(([k])=>fileState(t,k)!=='none').length,stale=!!(t.master&&t.settings_signature&&t.master_signature!==t.settings_signature);
  const cells=[0,1,2,3].map(i=>i<stage?(i===1&&stale?'stale':filled(t,i)?'on':'now'):i===stage?'now':'');
  cells.push(stage>=DONE?(files?'on':'now'):'');
  const next=stage<DONE?STEP_NAMES[stage===3&&beforeVideo(t)?2:stage]:[!filled(t,2)&&'가사 타이밍',!filled(t,3)&&'앨범 커버'].filter(Boolean).join(' · ')||(files?'':'파일 제작');
  const redo=FILE_KINDS.filter(([k])=>fileState(t,k)==='changed').length;
  // 할 일이 없으면 '완성' 대신 만든 파일을 적는다(MP3 하나뿐인 곡도 완성으로 보이지 않게)
  const label=next?`다음: ${next}`:redo?`다시 만들기 ${redo}`:FILE_KINDS.filter(([k])=>fileState(t,k)!=='none').map(([,l])=>l).join(' · ');
  return {stage,files,stale,cells,next,label,done:!next&&!redo,made:stage>=DONE&&files>0};
}
export function meter(t,big=false){
  const p=progressOf(t);
  return `<span class="meter ${big?'big':''}" role="img" aria-label="진행: ${p.label}">${p.cells.map((c,i)=>`<i class="${c}" title="${METER_NAMES[i]}${c==='on'?' 완료':c==='now'?' 차례':c==='stale'?' · 설정이 바뀜':''}"></i>`).join('')}</span>`;
}

// ---------- 대시보드: 모든 곡의 진행과 지금 돌아가는 작업 ----------
export const JOB_NAMES={tuner:'사운드 튜너',analyze:'음원 분석',master:'마스터링',preview:'미리 듣기',cleanup:'노이즈 정리',align:'가사 자동 배치',mp3:'MP3 저장',video:'영상 제작',video_export:'영상 제작',video_preview:'영상 미리보기',playlist_video:'플레이리스트 영상',ai_image:'AI 이미지',ai_prompt:'AI 프롬프트',i2mv_plan:'씬 구성 추천',i2mv_cut:'컷 그리기',i2mv_auto:'컷 자동 그리기',i2mv_draft:'돌려보기 인코딩',aimv_gen:'AI 영상 생성',aimv_sr:'AI 영상 SR',aimv_prompt:'AI 영상 프롬프트',aimv_prepare:'AI 영상 준비',bitwize:'bitwize 완성',bitwize_analyze:'bitwize 분석',suno_timing:'Suno 가사 타이밍 맞추기'};
export function dashboardView(tracks,jobs){
  const live=jobs.filter(j=>['running','queued'].includes(j.status)).sort((a,b)=>(a.created||'').localeCompare(b.created||''));
  const done=tracks.filter(t=>progressOf(t).made).length,video=tracks.filter(t=>flowStage(t)>=DONE).length;
  const cover=t=>thumb(t)?`<img src="${thumb(t)}" alt="" loading="lazy" decoding="async">`:'♪';
  const rows=tracks.map(t=>{const p=progressOf(t);
    return `<tr><td><button class="cell" data-track="${t.id}"><span class="dash-name"><span class="cover">${cover(t)}</span><span><strong>${esc(t.name)}</strong><small>${t.analysis?time(t.analysis.duration):'분석 중'}</small></span></span></button></td>
    <td><button class="cell" data-track="${t.id}" tabindex="-1">${meter(t)}</button></td>
    ${FILE_KINDS.map(([k,l])=>{const s=fileState(t,k);return `<td class="c hide-m"><span class="cell"><i class="file-dot ${s==='none'?'':s}" title="${l} ${s==='made'?'만듦':s==='changed'?changedWhy(t,k)+' · 다시 만들기 권장':'아직 없음'}"></i></span></td>`;}).join('')}
    <td><button class="cell" data-track="${t.id}" tabindex="-1"><span class="dash-next ${p.done?'done':''}">${p.label}</span></button></td></tr>`;}).join('');
  return `${pageBar(`<p class="page-summary" title="곡을 누르면 그 곡의 다음 단계로 갑니다">${tracks.length?`${tracks.length}곡 · 영상 설정 ${video} · 파일 ${done}`:'곡 없음'}</p>`,tracks.length?'<p class="legend"><span><span class="meter"><i class="on"></i></span>끝난 단계</span><span><span class="meter"><i class="now"></i></span>지금 할 단계</span><span><span class="meter"><i class="stale"></i></span>설정이 바뀜</span><span><i class="file-dot made"></i>파일 만듦</span><span><i class="file-dot changed"></i>다시 만들기 권장</span><span><i class="file-dot"></i>아직 없음</span></p>':'')}
  <section class="dash-live" aria-label="돌아가는 작업">${live.map(j=>`<button class="dash-job" data-track="${j.track_id}"><span><strong>${esc(JOB_NAMES[j.kind]||'작업')} · ${esc(j.name||'')}</strong><small>${esc(j.message||'')}</small></span><span class="bar"><span style="width:${Math.round((j.progress||0)*100)}%"></span></span><span class="dash-num">${j.status==='queued'?'대기':Math.round((j.progress||0)*100)+'%'}</span></button>`).join('')}</section>
  ${tracks.length?`<section class="card dash-table-wrap"><table class="dash-table"><thead><tr><th>곡</th><th>진행</th>${FILE_KINDS.map(([,l])=>`<th class="c hide-m">${l}</th>`).join('')}<th>다음 할 일</th></tr></thead><tbody>${rows}</tbody></table></section>
  `
  :`<section class="card dash-empty"><p>음원을 추가하면 여기에서 곡마다 어디까지 했는지 한눈에 볼 수 있습니다.</p></section>`}`;
}
